from schemas.research import Document, Page, Source
from services.evidence_extraction import EvidenceExtractor
from services.paper_processing import PaperProcessor
from services.pipeline_trace import TraceCollector
from services.research_store import ResearchStore
from test_evidence_pdf import pdf_bytes
from workflow.evidence_workflow import EvidenceWorkflow


def test_extractor_trace_binds_claims_to_exact_source_page_offsets():
    text = 'Preface sentence. We propose a navigation method.'
    document = Document(
        source=Source(id='a' * 64, title='Paper', uri='upload:paper.pdf', sha256='a' * 64),
        pages=[Page(number=1, text=text)], total_pages=1,
    )
    trace = TraceCollector('evidence-run')

    paper = EvidenceExtractor().extract(document, trace=trace)

    extraction = next(stage for stage in trace.stages if stage.stage == 'evidence_extraction')
    pointer = extraction.structured_output['evidence_pointers'][0]
    quote = 'We propose a navigation method.'
    assert pointer == {'source_id': document.source.id, 'page': 1, 'quote': quote,
                       'start_offset': text.index(quote),
                       'end_offset': text.index(quote) + len(quote)}
    assert any(stage.stage == 'evidence_review' for stage in trace.stages)
    assert paper.evidence[0].quote == pointer['quote']


def test_workflow_trace_covers_parse_extraction_review_and_synthesis(tmp_path):
    trace = TraceCollector('workflow-run')
    flow = EvidenceWorkflow(store=ResearchStore(tmp_path))

    run = flow.import_pdf(pdf_bytes(['We propose a navigation method.']), 'Paper', trace=trace)

    names = [stage.stage for stage in trace.stages]
    assert names == ['read_parse', 'evidence_extraction', 'evidence_review',
                     'paper_review', 'run_review', 'synthesis']
    assert all(stage.trace_id == 'workflow-run' for stage in trace.stages)
    assert run.review.approved


def test_category_revision_trace_preserves_before_after_and_replay_diff(tmp_path):
    trace = TraceCollector('revision-run')
    flow = EvidenceWorkflow(store=ResearchStore(tmp_path))
    run = flow.import_pdf(pdf_bytes(['We propose a navigation method.']), 'Paper')
    claim = run.papers[0].claims[0]

    revised = flow.revise_claim_category(
        run.id, claim, 'future_work' if claim.category != 'future_work' else 'method',
        'Reviewer correction', trace=trace,
    )

    revision = next(stage for stage in trace.stages if stage.stage == 'category_revision')
    assert revision.structured_output['before']['claims'][0]['category'] == claim.category
    assert revision.structured_output['after']['claims'][0]['category'] != claim.category
    assert any(stage.stage == 'run_review' for stage in trace.stages)
    assert revised.category_revisions[-1].reason == 'Reviewer correction'


def test_reanalysis_traces_identity_annotation_and_revision_replay(tmp_path):
    class Processor:
        def __init__(self):
            self.document = None
            self.parser = PaperProcessor()

        def parse_bytes(self, *args):
            return self.parser.parse_bytes(*args)

        def download(self, url, title):
            return self.document

    processor = Processor()
    flow = EvidenceWorkflow(
        store=ResearchStore(tmp_path), processor=processor,
        search=lambda topic, max_results: [{'title': 'Paper',
            'pdf_url': 'https://arxiv.org/pdf/2401.12345'}],
    )
    run = flow.search('navigation')
    run = flow.import_pdf(pdf_bytes(['We propose a navigation method.']), 'Paper', run.id)
    processor.document = run.papers[0].document
    claim = run.papers[0].claims[0]
    category = 'future_work' if claim.category != 'future_work' else 'method'
    run = flow.revise_claim_category(run.id, claim, category, 'Reviewer correction')
    source_id = run.papers[0].document.source.id
    trace = TraceCollector('reanalysis-run')

    flow.record_source_identity(run.id, source_id, 'set', '10.1234/example',
                                'Publisher metadata', trace=trace)
    run = flow.analyze(run.id, [run.candidates[0].id], trace=trace)

    stages = [stage.stage for stage in trace.stages]
    assert stages[0] == 'source_identity_resolution'
    assert 'read_parse' in stages
    replay = next(stage for stage in trace.stages if stage.stage == 'revision_replay')
    assert replay.metadata['revision_count'] == 1
    assert replay.structured_output['papers'][0]['claims'][0]['category'] == category
    assert run.papers[0].claims[0].category == category
