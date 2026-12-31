import pytest

from pipelines.reader_pipeline import ReaderPipeline
from services.pipeline_trace import TraceCollector
from workflow.research_workflow import ResearchWorkflow


class FakeReader:
    def __init__(self, failure=False):
        self.calls = 0
        self.failure = failure

    @staticmethod
    def _build_system_prompt():
        return 'reader system prompt'

    @staticmethod
    def _build_user_prompt(title, paper_text, reflection_instructions):
        return f'{title}:{paper_text}:{reflection_instructions}'

    def _prepare_paper_text(self, abstract, extracted_text):
        return f'{abstract}\n{extracted_text}'

    def analyze(self, **kwargs):
        self.calls += 1
        if self.failure:
            raise RuntimeError('reader failed')
        return {'research_problem': f'problem {self.calls}', 'metadata': {
            'raw_response': f'raw {self.calls}', 'structured_analysis': {'turn': self.calls}}}


class FakeReviewer:
    def review(self, analysis):
        return {'approved': analysis['research_problem'] == 'problem 2', 'issues': ['retry']}


class FakeReflection:
    @staticmethod
    def _build_system_prompt():
        return 'reflection system prompt'

    @staticmethod
    def _build_user_prompt(paper_analysis, review_result):
        return f'{paper_analysis}:{review_result}'

    def reflect(self, **kwargs):
        return {'should_retry': True, 'critique': ['read again'],
                'improvement_instructions': ['focus'], 'focus_fields': ['research_problem'],
                'metadata': {'raw_response': 'reflection raw'}}


def test_reader_pipeline_traces_one_id_across_analysis_review_reflection_and_retry():
    trace = TraceCollector(trace_id='reader-run')
    result = ReaderPipeline(FakeReader(), FakeReviewer(), FakeReflection(), max_retries=1).run(
        'paper', 'abstract', 'body', trace=trace)

    assert result['trace_id'] == 'reader-run'
    assert [stage.stage for stage in trace.stages] == [
        'reader_analysis', 'review', 'reflection', 'reader_analysis', 'review']
    assert all(stage.trace_id == result['trace_id'] for stage in trace.stages)
    assert trace.stages[0].system_prompt == 'reader system prompt'
    assert trace.stages[0].raw_response == 'raw 1'
    assert trace.stages[0].structured_output == {'turn': 1}
    assert trace.stages[2].user_prompt.startswith('{')
    assert result['trace'][-1]['stage'] == 'review'


def test_reader_pipeline_records_failed_analysis_then_reraises():
    trace = TraceCollector(trace_id='failed-reader-run')
    pipeline = ReaderPipeline(FakeReader(failure=True), FakeReviewer(), FakeReflection())

    with pytest.raises(RuntimeError, match='reader failed'):
        pipeline.run('paper', 'abstract', 'body', trace=trace)

    assert len(trace.stages) == 1
    assert trace.stages[0].status == 'failed'
    assert trace.stages[0].error['type'] == 'RuntimeError'


def test_reader_pipeline_traces_prompt_build_failure():
    class BrokenPromptReader(FakeReader):
        @staticmethod
        def _build_system_prompt():
            raise RuntimeError('prompt construction failed')

    trace = TraceCollector('broken-prompt-run')
    pipeline = ReaderPipeline(BrokenPromptReader(), FakeReviewer(), FakeReflection())

    with pytest.raises(RuntimeError, match='prompt construction failed'):
        pipeline.run('paper', 'abstract', 'body', trace=trace)

    assert len(trace.stages) == 1
    assert trace.stages[0].status == 'failed'
    assert trace.stages[0].error['message'] == 'prompt construction failed'


def test_rule_reader_workflow_shares_trace_between_analysis_and_review():
    trace = TraceCollector('rule-reader-run')
    workflow = ResearchWorkflow(reader_mode='rule')

    result = workflow.analyze_paper('paper', 'abstract', 'We propose a navigation method.', trace=trace)

    assert result['analysis']
    assert [stage.stage for stage in trace.stages] == ['rule_analysis', 'rule_review']
    assert all(stage.trace_id == 'rule-reader-run' for stage in trace.stages)


def test_full_reader_workflow_keeps_download_parse_analysis_and_review_in_one_trace(monkeypatch):
    import workflow.research_workflow as module
    monkeypatch.setattr(module, 'download_pdf', lambda **kwargs: 'paper.pdf')
    monkeypatch.setattr(module, 'extract_text_from_pdf', lambda **kwargs: 'We propose a navigation method.')
    trace = TraceCollector('full-reader-run')
    workflow = ResearchWorkflow(reader_mode='rule')

    result = workflow.analyze_selected_paper(
        'navigation', ['plan'], [{'title': 'Paper', 'summary': 'Abstract',
        'pdf_url': 'https://example.test/paper.pdf'}], 0, trace=trace,
    )

    assert result['trace_id'] == 'full-reader-run'
    assert [stage.stage for stage in trace.stages] == [
        'paper_download', 'read_parse', 'rule_analysis', 'rule_review']
    assert all(stage.trace_id == result['trace_id'] for stage in trace.stages)
