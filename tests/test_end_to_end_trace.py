import copy

from evaluation.compare_traces import compare_runs
from pipelines.reader_pipeline import ReaderPipeline
from services.pipeline_trace import TraceCollector, load_trace
from services.research_store import ResearchStore
from test_evidence_pdf import pdf_bytes
from workflow.evidence_workflow import EvidenceWorkflow


class Reader:
    @staticmethod
    def _build_system_prompt():
        return 'reader prompt'

    @staticmethod
    def _prepare_paper_text(abstract, extracted_text):
        return f'{abstract} {extracted_text}'

    @staticmethod
    def _build_user_prompt(title, paper_text, reflection_instructions):
        return f'{title}: {paper_text}'

    def analyze(self, **kwargs):
        return {'research_problem': 'A supported problem statement.',
                'metadata': {'raw_response': 'raw reader response',
                             'structured_analysis': {'research_problem': 'A supported problem statement.'}}}


class Reviewer:
    def review(self, analysis):
        return {'approved': True, 'issues': []}


class Reflection:
    def reflect(self, **kwargs):
        raise AssertionError('approved analyses do not need reflection')


def test_reader_and_evidence_workflows_share_exportable_trace_and_compare(tmp_path):
    trace = TraceCollector('end-to-end-run')
    result = ReaderPipeline(Reader(), Reviewer(), Reflection(), max_retries=0).run(
        'Paper', 'An abstract.', 'Source body.', trace=trace)
    workflow = EvidenceWorkflow(store=ResearchStore(tmp_path))
    run = workflow.import_pdf(pdf_bytes(['We propose a navigation method.']), 'Paper', trace=trace)

    trace_path = trace.write(tmp_path / 'trace.json')
    loaded = load_trace(trace_path)
    names = [stage.stage for stage in loaded.stages]
    assert names == ['reader_analysis', 'review', 'read_parse', 'evidence_extraction',
                     'evidence_review', 'paper_review', 'run_review', 'synthesis']
    assert result['trace_id'] == loaded.trace_id == 'end-to-end-run'
    assert [stage.sequence for stage in loaded.stages] == list(range(1, 9))

    claim = run.papers[0].claims[0]
    evidence = run.papers[0].evidence[0]
    artifact = {
        'schema_version': 1, 'kind': 'trace_evaluation', 'run_label': 'baseline',
        'corpus_sha256': 'fixture-corpus', 'implementation_sha256': 'base-code',
        'config': {'partition_seed': 7, 'model_parameters': {'extractor_mode': 'rule'},
                   'prompt_config_sha256': 'prompt', 'evaluation_rule_version': 'v1'},
        'records': [{'id': 'paper', 'status': 'human_reviewed',
            'annotations': [{'page': evidence.page, 'quote': evidence.quote,
                             'category': claim.category, 'supported': True}],
            'predictions': [{'page': evidence.page, 'quote': evidence.quote,
                             'category': claim.category}],
            'error_labels': [], 'stages': [stage.model_dump(mode='json') for stage in loaded.stages]}],
    }
    experiment = copy.deepcopy(artifact)
    experiment.update(run_label='experiment', implementation_sha256='changed-code')
    report = compare_runs(artifact, experiment)
    assert report['runs']['experiment']['metrics']['precision'] == 1.0
    assert report['runs']['experiment']['metrics']['recall'] == 1.0
    assert report['regressions'] == []
