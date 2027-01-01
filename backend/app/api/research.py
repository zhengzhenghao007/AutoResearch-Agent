from schemas.review_protocol import ReviewProtocolRequest
from schemas.multi_source_search import SearchRequest as MetadataSearchRequest
from services.search_history import search_and_save, search_history
from schemas.research_investigation import InvestigationRequest
from services.research_investigation import build_investigation
from services.experiment_jobs import ComparisonRequest, ExperimentJobs, Submission as ExperimentSubmission
from memory import feedback, hypotheses, paired
from services.novelty_search import ExternalQuery, search_external, saved_external
from services.novelty_review import Annotation as NoveltyAnnotation, Proposal, gap_report, save_annotation, history as novelty_history
"""Local evidence workspace API. Existing /api/papers contracts stay intact."""
from typing import Annotated
import requests
from fastapi import APIRouter, Depends, File, UploadFile, Form, HTTPException, Query, Request
from pydantic import Field
from schemas.research import CandidateDecisionRequest, ProjectUpdateRequest, Contract, ResearchRun, ResearchHistory
from workflow.evidence_workflow import EvidenceWorkflow
from schemas.citation_registry import CitationRegistry
from services.citation_registry import build_citation_registry
from schemas.bibtex_export import BibtexExport
from services.bibtex_export import build_bibtex_export
from schemas.source_identity import SourceIdentityRequest, SourceIdentities
from services.source_identity import build_source_identities
from schemas.source_duplicates import SourceDuplicateReport
from services.source_duplicates import build_source_duplicates
from schemas.screening_report import ScreeningReport
from services.screening_report import build_screening_report
from schemas.claim_review import ClaimReviewReport
from services.claim_review import build_claim_review
from schemas.research import CategoryRevisionRequest
from schemas.semantic_review import SemanticReviewRequest, SemanticReviewReport
from services.semantic_review import review_semantics
from schemas.experiments import MAX_EXPERIMENT_BYTES, MAX_EXPERIMENT_ENVELOPE_BYTES, ExperimentReport
from services.experiments import import_experiment, build_experiment_report, import_csv_experiment, parse_csv_metadata
from schemas.experiment_statistics import ExperimentStatisticsReport
from services.experiment_statistics import build_experiment_statistics
from schemas.manuscript_draft import ManuscriptDraft
from services.manuscript_draft import build_manuscript_draft
from schemas.manuscript import ManuscriptState, RevisionRequest, ReviewRequest, ApprovalRequest, ManuscriptExport
from services.manuscript import get_manuscript, save_revision, review_manuscript, approve_manuscript, export_manuscript
from services.manuscript import export_manuscript_bundle
from schemas.workspace import WorkspaceItemRequest, WorkspacePreview
from services.workspace import preview_workspace, save_workspace_item, get_workspace_item
from fastapi.responses import Response

router = APIRouter(prefix='/api/research', tags=['research evidence'])


def get_workflow(request: Request):
    from backend.app.security import workflow_for_request
    return workflow_for_request(request)


@router.get('/session')
def session(request: Request):
    from backend.app.security import session_info
    return session_info(request)


def get_manuscript_reviewer():
    return review_manuscript


@router.post('/runs/{run_id}/workspace/items', response_model=ResearchRun)
def workspace_save(run_id: str, request: WorkspaceItemRequest,
                   flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: save_workspace_item(flow.store, run_id, request))


@router.post('/runs/{run_id}/workspace/preview', response_model=WorkspacePreview)
def workspace_preview(run_id: str, request: WorkspaceItemRequest,
                      flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: preview_workspace(flow.store.load(run_id), request))


@router.get('/runs/{run_id}/workspace/items/{item_id}', response_model=WorkspacePreview)
def workspace_item(run_id: str, item_id: str,
                   flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: get_workspace_item(flow.store, run_id, item_id))


@router.get('/runs/{run_id}/manuscript/bundle')
def manuscript_bundle(run_id: str, revision_id: str,
                      flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    filename, content = invoke(lambda: export_manuscript_bundle(flow.store, run_id, revision_id))
    return Response(content, media_type='application/zip', headers={'Content-Disposition':f'attachment; filename="{filename}"'})


@router.get('/runs/{run_id}/manuscript', response_model=ManuscriptState)
def manuscript_state(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: get_manuscript(flow.store, run_id))


@router.post('/runs/{run_id}/manuscript/revisions', response_model=ManuscriptState)
def manuscript_revision(run_id: str, request: RevisionRequest,
                        flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: save_revision(flow.store, run_id, **request.model_dump()))


@router.post('/runs/{run_id}/manuscript/review', response_model=ManuscriptState)
def manuscript_review(run_id: str, request: ReviewRequest,
                       flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                       reviewer=Depends(get_manuscript_reviewer)):
    try:
        return invoke(lambda: reviewer(flow.store, run_id, **request.model_dump()))
    except RuntimeError as exc:
        raise HTTPException(502, 'Manuscript review provider failed. No record was changed.') from exc


@router.post('/runs/{run_id}/manuscript/approval', response_model=ManuscriptState)
def manuscript_approval(run_id: str, request: ApprovalRequest,
                         flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: approve_manuscript(flow.store, run_id, **request.model_dump()))


@router.get('/runs/{run_id}/manuscript/export', response_model=ManuscriptExport)
def manuscript_export(run_id: str, revision_id: str,
                      flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: export_manuscript(flow.store, run_id, revision_id))


class SearchRequest(Contract):
    run_id: str | None = Field(default=None, pattern=r'^[a-f0-9]{32}$')
    topic: str = Field(min_length=1, max_length=2000)
    max_results: int = Field(default=5, ge=1, le=20)


class SelectionRequest(Contract):
    selected_ids: list[str] = Field(min_length=1, max_length=20)


class CreateRequest(Contract):
    topic: str | None = Field(default=None, max_length=2000)
    project_name: str | None = Field(default=None, min_length=1, max_length=200)
    research_goal: str | None = Field(default='', max_length=2000)


def invoke(operation):
    try:
        return operation()
    except FileNotFoundError as exc:
        raise HTTPException(404, 'Research run not found') from exc
    except ValueError as exc:
        from services.sqlite_store import ConflictError
        if isinstance(exc, ConflictError):
            raise HTTPException(409, str(exc)) from exc
        raise HTTPException(400, str(exc)) from exc
    except requests.RequestException as exc:
        raise HTTPException(502, 'Paper source unavailable; retry later') from exc


@router.post('/runs/{run_id}/experiments', response_model=ResearchRun)
def upload_experiment(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                      file: UploadFile = File(...)):
    try:
        data = file.file.read(MAX_EXPERIMENT_ENVELOPE_BYTES + 1)
        if len(data) > MAX_EXPERIMENT_ENVELOPE_BYTES:
            raise HTTPException(413, 'Experiment envelope exceeds 2 MiB')
        return invoke(lambda: import_experiment(flow.store, run_id, data))
    finally:
        file.file.close()


@router.post('/runs', response_model=ResearchRun)
def create_run(request: CreateRequest, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.create(**request.model_dump()))


@router.post('/runs/{run_id}/project', response_model=ResearchRun)
def update_project(run_id: str, request: ProjectUpdateRequest,
                   flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.update_project(run_id, **request.model_dump()))


@router.post('/runs/{run_id}/experiments/csv', response_model=ResearchRun)
def upload_experiment_csv(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                          file: UploadFile = File(...), metadata: str = Form(...)):
    try:
        data = file.file.read(MAX_EXPERIMENT_BYTES + 1)
        if len(data) > MAX_EXPERIMENT_BYTES:
            raise HTTPException(413, 'Experiment CSV exceeds 1 MiB')
        return invoke(lambda: import_csv_experiment(flow.store, run_id, data,
                      parse_csv_metadata(metadata.encode('utf-8'))))
    finally:
        file.file.close()


@router.get('/runs/{run_id}/experiment-statistics', response_model=ExperimentStatisticsReport)
def experiment_statistics(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_experiment_statistics(flow.store.load(run_id)))


@router.get('/runs/{run_id}/experiments', response_model=ExperimentReport)
def experiments(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_experiment_report(flow.store.load(run_id)))


@router.post('/search', response_model=ResearchRun)
def search(request: SearchRequest, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.search(request.topic, request.max_results, request.run_id))


@router.get('/runs/{run_id}/manuscript-draft', response_model=ManuscriptDraft)
def manuscript_draft(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_manuscript_draft(flow.store.load(run_id)))


@router.get('/runs', response_model=ResearchHistory)
def history(flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
            page: int = Query(default=1, ge=1),
            page_size: int = Query(default=10, ge=1, le=50)):
    return invoke(lambda: flow.store.history(page, page_size))


@router.get('/runs/{run_id}', response_model=ResearchRun)
def get_run(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.store.load(run_id))


@router.post('/runs/{run_id}/analyze', response_model=ResearchRun)
def analyze(run_id: str, request: SelectionRequest, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.analyze(run_id, request.selected_ids))


@router.post('/runs/{run_id}/candidate-decisions', response_model=ResearchRun)
def candidate_decision(run_id: str, request: CandidateDecisionRequest,
                       flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.record_candidate_decision(
        run_id, request.candidate_id, request.decision, request.reason))


@router.get('/runs/{run_id}/papers/{source_id}/original')
def original_pdf(run_id: str, source_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    from services.original_pdf import read_original
    data = invoke(lambda: read_original(flow.store, flow.store.load(run_id), source_id))
    return Response(data, media_type='application/pdf', headers={'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff'})


@router.post('/runs/{run_id}/papers/{source_id}/original')
def attach_original(run_id: str, source_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)], file: UploadFile = File(...)):
    from services.original_pdf import MAX_BYTES, save_original
    try:
        data = file.file.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise HTTPException(413, 'PDF exceeds size limit')
        invoke(lambda: save_original(flow.store, flow.store.load(run_id), source_id, data))
        return {'saved': True}
    finally:
        file.file.close()


@router.post('/upload', response_model=ResearchRun)
def upload(flow: Annotated[EvidenceWorkflow, Depends(get_workflow)], file: UploadFile = File(...), run_id: str | None = Form(None)):
    try:
        data = file.file.read(flow.processor.max_bytes + 1)
        if len(data) > flow.processor.max_bytes:
            raise HTTPException(413, 'PDF exceeds size limit')
        # Never persist client-provided paths, even when a client sends one as filename.
        title = (file.filename or 'Uploaded paper').replace('\\', '/').split('/')[-1][:200]
        return invoke(lambda: flow.import_pdf(data, title or 'Uploaded paper', run_id))
    finally:
        file.file.close()


@router.get('/runs/{run_id}/citations', response_model=CitationRegistry)
def citations(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_citation_registry(flow.store.load(run_id)))


@router.get('/runs/{run_id}/bibtex', response_model=BibtexExport)
def bibtex(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_bibtex_export(flow.store.load(run_id)))


@router.get('/runs/{run_id}/source-identities', response_model=SourceIdentities)
def source_identities(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_source_identities(flow.store.load(run_id)))


@router.post('/runs/{run_id}/source-identities', response_model=ResearchRun)
def record_source_identity(run_id: str, request: SourceIdentityRequest,
                           flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.record_source_identity(run_id, **request.model_dump()))


@router.get('/runs/{run_id}/source-duplicates', response_model=SourceDuplicateReport)
def source_duplicates(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_source_duplicates(flow.store.load(run_id)))


@router.get('/runs/{run_id}/screening-report', response_model=ScreeningReport)
def screening_report(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_screening_report(flow.store.load(run_id)))


@router.get('/runs/{run_id}/claim-review', response_model=ClaimReviewReport)
def claim_review(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_claim_review(flow.store.load(run_id)))


@router.post('/runs/{run_id}/category-revisions', response_model=ResearchRun)
def revise_category(run_id: str, request: CategoryRevisionRequest,
                    flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: flow.revise_claim_category(run_id, **request.model_dump()))


def get_semantic_reviewer():
    return review_semantics


@router.post('/runs/{run_id}/semantic-review', response_model=SemanticReviewReport)
def semantic_review(run_id: str, request: SemanticReviewRequest,
                    flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                    reviewer=Depends(get_semantic_reviewer)):
    run=invoke(lambda:flow.store.load(run_id))
    try:
        return reviewer(run,request.claim_ids,request.allow_model)
    except ValueError as exc:
        raise HTTPException(400,'Semantic review rejected; check selected claims, input size, configuration or model output.') from exc
    except RuntimeError as exc:
        raise HTTPException(502,'Semantic review provider failed. No record was changed.') from exc

@router.post('/runs/{run_id}/investigation')
def investigate_papers(run_id: str, request: InvestigationRequest,
                       flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: build_investigation(flow.store.load(run_id), request.source_ids))

@router.post('/runs/{run_id}/metadata-search')
def metadata_search(run_id: str, request: MetadataSearchRequest,
                    flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: search_and_save(flow.store, run_id, request))


@router.get('/runs/{run_id}/metadata-search')
def metadata_search_history(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'items': search_history(flow.store, run_id)})

@router.post('/runs/{run_id}/literature-packet')
def literature_packet(run_id: str, request: InvestigationRequest,
                      flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    from services.literature_review import build_literature_packet, render_literature_packet
    def build():
        report = build_literature_packet(flow.store, run_id, request.source_ids)
        return {'report': report, 'markdown': render_literature_packet(report)}
    return invoke(build)

@router.get('/runs/{run_id}/review-protocol')
def read_review_protocol(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    from services.review_protocol import get_protocol
    return invoke(lambda: get_protocol(flow.store, run_id))


@router.post('/runs/{run_id}/review-protocol')
def write_review_protocol(run_id: str, request: ReviewProtocolRequest,
                          flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    from services.review_protocol import save_protocol
    return invoke(lambda: save_protocol(flow.store, run_id, request))

@router.post('/runs/{run_id}/novelty-review')
def novelty_review(run_id: str, request: Proposal, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: gap_report(flow.store, run_id, request))

@router.post('/runs/{run_id}/novelty-notes')
def save_novelty_note(run_id: str, request: NoveltyAnnotation, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: save_annotation(flow.store, run_id, request))


@router.get('/runs/{run_id}/novelty-notes')
def novelty_notes(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {"items": novelty_history(flow.store, run_id)})

@router.post('/runs/{run_id}/novelty-search')
def search_prior_work(run_id: str, request: ExternalQuery, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: search_external(flow.store, run_id, request))


@router.get('/runs/{run_id}/novelty-search')
def prior_work_history(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {"items": saved_external(flow.store, run_id)})


@router.get('/runs/{run_id}/retrieval-experiments')
def retrieval_history(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                      before: Annotated[int | None, Query(gt=0, le=2**63-1)] = None,
                      status: str | None = None, baseline: str | None = None, candidate: str | None = None):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).history(before, status, baseline, candidate))


@router.post('/runs/{run_id}/retrieval-experiments')
def submit_retrieval(run_id: str, request: ExperimentSubmission,
                     flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'id': ExperimentJobs(flow.store, run_id).start(request)})


@router.post('/runs/{run_id}/retrieval-experiments/{attempt_id}/cancel')
def cancel_retrieval(run_id: str, attempt_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    invoke(lambda: ExperimentJobs(flow.store, run_id).cancel(attempt_id))
    return {'requested': True}


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/blind-review')
def retrieval_review(run_id: str, attempt_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).review(attempt_id))


@router.post('/runs/{run_id}/retrieval-experiments/{attempt_id}/reviews')
def import_experiment_review(run_id: str, attempt_id: str, packet: dict,
                             flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'id': ExperimentJobs(flow.store, run_id).import_review(attempt_id, packet)})


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/reviews')
def experiment_reviews(run_id: str, attempt_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'items': ExperimentJobs(flow.store, run_id).reviews(attempt_id)})


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/reviews/{revision}')
def saved_experiment_review(run_id: str, attempt_id: str, revision: str,
                            flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).saved_review(attempt_id, revision))


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/review-pairs/{first}/{second}')
def compare_experiment_reviews(run_id: str, attempt_id: str, first: str, second: str,
                               flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).compare_reviews(attempt_id, first, second))


@router.post('/runs/{run_id}/retrieval-experiments/{attempt_id}/review-pairs/{first}/{second}')
def merge_experiment_reviews(run_id: str, attempt_id: str, first: str, second: str,
                             flow: Annotated[EvidenceWorkflow, Depends(get_workflow)], decision: dict | None = None):
    return invoke(lambda: {'id': ExperimentJobs(flow.store, run_id).merge_reviews(
        attempt_id, first, second, decision)})


@router.get('/runs/{run_id}/retrieval-experiments/{baseline}/compare/{candidate}')
def comparison_pool(run_id: str, baseline: str, candidate: str,
                    flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).comparison_pool(baseline, candidate))


@router.post('/runs/{run_id}/retrieval-experiments/{baseline}/compare/{candidate}')
def compare_attempts(run_id: str, baseline: str, candidate: str, request: ComparisonRequest,
                     flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).compare_attempts(
        baseline, candidate, request.packet, request.allowed_drop))


@router.get('/runs/{run_id}/retrieval-experiments/{baseline}/compare/{candidate}/history')
def comparison_history(run_id: str, baseline: str, candidate: str,
                       flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'items': ExperimentJobs(flow.store, run_id).comparisons(baseline, candidate)})


@router.post('/runs/{run_id}/retrieval-experiments/{baseline}/compare/{candidate}/history/{revision}')
def save_comparison(run_id: str, baseline: str, candidate: str, revision: str,
                    flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                    allowed_drop: Annotated[float, Query(ge=0, le=1)] = 0):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).save_comparison(
        baseline, candidate, revision, allowed_drop))


@router.get('/runs/{run_id}/retrieval-experiments/reports')
def project_comparison_reports(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)],
                               before: Annotated[int | None, Query(gt=0, le=2**63-1)] = None):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).report_index(before))


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/reviews/{revision}/decisions')
def review_decisions(run_id: str, attempt_id: str, revision: str,
                     flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {'items': ExperimentJobs(flow.store, run_id).review_decisions(attempt_id, revision)})


@router.get('/runs/{run_id}/retrieval-experiments/{attempt_id}/evidence-diff')
def experiment_evidence_diff(run_id: str, attempt_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: ExperimentJobs(flow.store, run_id).evidence_diff(attempt_id))


@router.post('/runs/{run_id}/hypotheses')
def save_hypothesis(run_id: str, request: hypotheses.Plan, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: hypotheses.save(flow.store, run_id, request))


@router.get('/runs/{run_id}/hypotheses')
def hypothesis_history(run_id: str, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {"items": hypotheses.history(flow.store, run_id)})

@router.post('/runs/{run_id}/hypotheses/{revision}/paired')
def paired_check(run_id: str, revision: int, request: paired.Pairing,
                 flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: paired.execute(flow.store, run_id, revision, request))


@router.get('/runs/{run_id}/hypotheses/{revision}/paired')
def paired_history(run_id: str, revision: int, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: {"items": paired.history(flow.store, run_id, revision)})

@router.post('/runs/{run_id}/hypotheses/{revision}/paired/{attempt}/replay')
def replay_paired_check(run_id: str, revision: int, attempt: str,
                        flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: paired.replay(flow.store, run_id, revision, attempt))


@router.get('/runs/{run_id}/hypotheses/{revision}/feedback')
def hypothesis_feedback(run_id: str, revision: int, flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: feedback.feedback(flow.store, run_id, revision))


@router.post('/runs/{run_id}/hypotheses/{revision}/feedback/task')
def feedback_task(run_id: str, revision: int, request: feedback.Confirmation,
                  flow: Annotated[EvidenceWorkflow, Depends(get_workflow)]):
    return invoke(lambda: feedback.follow_up(flow.store, run_id, revision, request))
