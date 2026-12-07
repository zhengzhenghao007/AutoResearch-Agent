"""Additive research loop, independent of the legacy ReaderPipeline."""
import hashlib
import inspect
from uuid import uuid4
from schemas.research import Candidate, CandidateDecision, ResearchRun, Review
from schemas.source_identity import SourceIdentityRequest, SourceIdentityAnnotation, IdentitySourceSnapshot
from services.academic_humanizer import humanize
from services.paper_processing import PaperProcessor
from services.arxiv_identity import canonical_arxiv_pdf_url
from services.evidence_extraction import EvidenceExtractor
from services.evidence_review import review_paper
from services.literature_synthesis import build_suggestions, synthesize
from services.research_store import ResearchStore
from schemas.research import CategoryRevisionRequest, CategoryRevision
from services.category_revisions import set_category, replay_revisions
from services.pipeline_trace import TraceCollector


class EvidenceWorkflow:
    def __init__(self, store=None, processor=None, extractor=None, search=None):
        self.store = store or ResearchStore()
        self.processor = processor or PaperProcessor()
        self.extractor = extractor or EvidenceExtractor()
        if search is None:
            from tools.arxiv_search import search_arxiv
            search = search_arxiv
        self.search_source = search

    def _new(self, topic):
        return ResearchRun(id=uuid4().hex, topic=topic, plan=[
            humanize('Define scope and search literature for: {topic}').format(topic=topic),
            humanize('Review candidates and explicitly choose relevant papers.'),
            humanize('Extract page-level quotations and mark missing evidence.'),
            humanize('Compare supported reports; label suggestions and coverage gaps.'),
            humanize('Review sources; researcher evaluates relevance and scientific validity.'),
        ])

    def _mutation(self):
        from services.workspace import _LOCK
        return self.store.transaction() if hasattr(self.store, 'transaction') else _LOCK

    def _default_project_name(self):
        history = self.store.history(page_size=50)
        names = {item.project_name for item in history.items}
        for page in range(2, (history.total + 49) // 50 + 1):
            names.update(item.project_name for item in self.store.history(page, 50).items)
        index = 1
        while ('Research' if index == 1 else f'Research {index}') in names:
            index += 1
        return 'Research' if index == 1 else f'Research {index}'

    def create(self, topic=None, *, project_name=None, research_goal=''):
        """Create a collection; its display name never supplies a research prompt."""
        with self._mutation():
            run = self._new(topic or 'Research')
            run.project_name = project_name if project_name else (None if topic else self._default_project_name())
            run.research_goal = research_goal
            self.store.save(run)
            return run

    def update_project(self, run_id, project_name, research_goal, expected_project_name, expected_research_goal):
        from schemas.research import ProjectUpdateRequest
        from services.sqlite_store import ConflictError
        request = ProjectUpdateRequest(project_name=project_name, research_goal=research_goal,
            expected_project_name=expected_project_name, expected_research_goal=expected_research_goal)
        with self._mutation():
            run = self.store.load(run_id)
            if run.project_name != request.expected_project_name or run.research_goal != request.expected_research_goal:
                raise ConflictError('Project changed; reload before saving')
            run.project_name, run.research_goal = request.project_name, request.research_goal
            self.store.save(run)
            return run

    def search(self, topic, max_results=5, run_id=None):
        if not 1 <= max_results <= 20:
            raise ValueError('max_results must be 1..20')
        if run_id:
            self.store.load(run_id)
        # Remote I/O happens before acquiring the write transaction.
        candidates = []
        for item in self.search_source(topic, max_results=max_results):
            url = canonical_arxiv_pdf_url(item['pdf_url'])
            identity = hashlib.sha256(url.encode()).hexdigest()[:16]
            candidates.append(Candidate(id=identity, title=item['title'], pdf_url=url,
                summary=item.get('summary', ''), authors=item.get('authors', [])))
        with self._mutation():
            run = self.store.load(run_id) if run_id else self._new(topic)
            if not run_id:
                run.project_name = self._default_project_name()
            seen = {candidate.id for candidate in run.candidates}
            for candidate in candidates:
                if candidate.id not in seen:
                    run.candidates.append(candidate)
                    seen.add(candidate.id)
            self.store.save(run)
            return run

    def record_candidate_decision(self, run_id, candidate_id, decision, reason):
        """Append user-supplied screening rationale without changing analysis selection."""
        run = self.store.load(run_id)
        event = CandidateDecision(candidate_id=candidate_id, decision=decision, reason=reason)
        if event.candidate_id not in {candidate.id for candidate in run.candidates}:
            raise ValueError('Candidate is not in this research run')
        run.candidate_decisions.append(event)
        self.store.save(run)
        return run

    def _finish(self, run, trace=None):
        reviews = []
        for paper in run.papers:
            review = review_paper(paper)
            reviews.append(review)
            if trace is not None:
                trace.record('paper_review', inputs={'source_id': paper.document.source.id,
                             'paper': paper.model_dump(mode='json')},
                             output=review.model_dump(mode='json'))
        issues = [f'{p.document.source.title}: {issue}' for p, review in zip(run.papers, reviews) for issue in review.issues]
        run.review = Review(scope=humanize(Review.model_fields['scope'].default), approved=bool(run.papers) and not issues, issues=issues or ([] if run.papers else ['No papers processed']))
        if trace is not None:
            trace.record('run_review', inputs={'source_count': len(run.papers)},
                         output=run.review.model_dump(mode='json'))
        run.artifacts = synthesize(run.papers)
        if trace is not None:
            trace.record('synthesis', inputs={'papers': [p.model_dump(mode='json') for p in run.papers]},
                         output=[item.model_dump(mode='json') for item in run.artifacts])
        run.generated_claims = build_suggestions(run.papers)
        self.store.save(run)
        return run

    def revise_claim_category(self, run_id, expected_claim, category, reason, trace=None):
        request = CategoryRevisionRequest(expected_claim=expected_claim, category=category, reason=reason)
        run = self.store.load(run_id)
        if len(run.category_revisions) >= 20:
            raise ValueError('Category revision budget exhausted (20 per research run)')
        for i, paper in enumerate(run.papers):
            claim = next((c for c in paper.claims if c.id == request.expected_claim.id), None)
            if claim is None:
                continue
            if claim != request.expected_claim:
                raise ValueError('Category revision is stale; reload the current claim')
            if claim.category == request.category:
                raise ValueError('Category is unchanged')
            updated = set_category(paper, claim.id, request.category)
            event = CategoryRevision(claim_id=claim.id,
                before=paper.model_copy(deep=True), after=updated.model_copy(deep=True), reason=request.reason)
            run.category_revisions.append(event)
            run.papers[i] = updated
            if trace is not None:
                trace.record('category_revision', inputs={'claim_id': claim.id, 'reason': request.reason},
                             output={'before': event.before.model_dump(mode='json'),
                                     'after': event.after.model_dump(mode='json')})
            return self._finish(run, trace=trace)
        raise ValueError('Claim is not currently processed in this research run')

    def record_source_identity(self, run_id, source_id, action, doi, reason, trace=None):
        run = self.store.load(run_id)
        request = SourceIdentityRequest(source_id=source_id, action=action, doi=doi, reason=reason)
        source = next((p.document.source for p in run.papers if p.document.source.id == request.source_id), None)
        if source is None:
            raise ValueError('Source is not currently processed in this research run')
        snapshot = IdentitySourceSnapshot(id=source.id, sha256=source.sha256, uri=source.uri, title=source.title)
        run.source_identity_annotations.append(SourceIdentityAnnotation(**request.model_dump(), source=snapshot))
        if trace is not None:
            trace.record('source_identity_resolution', inputs={'source': snapshot.model_dump(mode='json')},
                         output=run.source_identity_annotations[-1].model_dump(mode='json'))
        self.store.save(run)
        return run

    def analyze(self, run_id, selected_ids, trace=None):
        run = self.store.load(run_id)
        baseline = run.model_dump(mode='json')
        choices = {c.id: c for c in run.candidates}
        if not selected_ids or len(set(selected_ids)) != len(selected_ids) or any(i not in choices for i in selected_ids):
            raise ValueError('Select distinct candidate IDs from this research run')
        # Build a complete new snapshot; failures leave the previous snapshot intact.
        papers = [p for p in run.papers if p.document.source.uri.startswith('upload:')]
        seen = {p.document.source.id for p in papers}
        for identity in selected_ids:
            item = choices[identity]
            try:
                document = self.processor.download(item.pdf_url, item.title)
            except Exception as error:
                if trace is not None:
                    trace.record('read_parse', status='failed',
                                 inputs={'source_uri': item.pdf_url, 'title': item.title}, error=error)
                raise
            if trace is not None:
                trace.record('read_parse', inputs={'source_uri': item.pdf_url, 'title': item.title},
                             output=document.model_dump(mode='json'))
            if document.source.id not in seen:
                papers.append(self._extract(document, trace))
                seen.add(document.source.id)
        before_replay = papers
        papers = replay_revisions(papers, run.category_revisions)
        if trace is not None:
            trace.record('revision_replay', inputs={'papers': [p.model_dump(mode='json') for p in before_replay]},
                         output={'papers': [p.model_dump(mode='json') for p in papers]},
                         metadata={'revision_count': len(run.category_revisions)})
        run.papers, run.selected_ids = papers, list(selected_ids)
        with self._mutation():
            if self.store.load(run_id).model_dump(mode='json') != baseline:
                from services.sqlite_store import ConflictError
                raise ConflictError('Project changed during analysis; reload before trying again')
            return self._finish(run, trace=trace)

    def import_pdf(self, data, title, run_id=None, trace=None):
        try:
            document = self.processor.parse_bytes(data, title, f'upload:{title}')
        except Exception as error:
            if trace is not None:
                trace.record('read_parse', status='failed', inputs={'title': title}, error=error)
            raise
        if trace is not None:
            trace.record('read_parse', inputs={'title': title, 'input_bytes': len(data)},
                         output=document.model_dump(mode='json'))
        paper = self._extract(document, trace)
        with self._mutation():
            run = self.store.load(run_id) if run_id else self._new('Research')
            if not run_id:
                run.project_name = self._default_project_name()
            if any(p.document.source.id == document.source.id for p in run.papers):
                raise ValueError('This PDF is already in the research run')
            run.papers.append(paper)
            from services.original_pdf import original_path, save_original
            path = original_path(self.store, run, document.source.id)
            already_saved = path.exists()
            save_original(self.store, run, document.source.id, data)
            try:
                return self._finish(run, trace=trace)
            except Exception:
                if not already_saved:
                    path.unlink(missing_ok=True)
                raise

    def _extract(self, document, trace):
        method = self.extractor.extract
        if trace is None:
            return method(document)
        if 'trace' in inspect.signature(method).parameters:
            return method(document, trace=trace)
        paper = method(document)
        trace.record('evidence_extraction', inputs={'source_id': document.source.id},
                     output=paper.model_dump(mode='json'),
                     metadata={'extractor': paper.extractor, 'trace_unavailable': True})
        return paper
