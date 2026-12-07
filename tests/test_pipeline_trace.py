import json
import pytest
from pydantic import ValidationError

from services.pipeline_trace import TraceCollector, load_trace, structured_diff


def test_trace_collector_keeps_one_id_and_orders_success_and_failure_stages(tmp_path):
    trace = TraceCollector(trace_id='run-123')
    first = trace.record('read', inputs={'source_id': 'paper-1'}, output={'pages': 2})
    failed = trace.record('extract', status='failed', error={'type': 'ValueError', 'message': 'bad page'})

    assert first.trace_id == failed.trace_id == 'run-123'
    assert [stage.sequence for stage in trace.stages] == [1, 2]
    assert trace.stages[1].error['type'] == 'ValueError'

    path = trace.write(tmp_path / 'trace.json')
    loaded = load_trace(path)
    assert [stage.stage for stage in loaded.stages] == ['read', 'extract']


def test_trace_serialization_redacts_secrets_without_losing_usage_metadata(tmp_path):
    trace = TraceCollector(trace_id='safe-id')
    trace.record(
        'llm',
        metadata={'api_key': 'private', 'input_tokens': 11},
        raw_response='raw text',
    )

    document = json.loads(trace.write(tmp_path / 'trace.json').read_text())
    metadata = document['stages'][0]['metadata']
    assert 'api_key' not in metadata
    assert metadata['input_tokens'] == 11
    assert document['stages'][0]['raw_response'] == 'raw text'


def test_trace_redacts_credential_values_inside_error_and_raw_text(tmp_path):
    trace = TraceCollector(trace_id='secret-value-run')
    trace.record('llm', error={'message': 'request failed: Authorization: Bearer sk-or-v1-secretvalue12345'},
                 raw_response='echoed sk-or-v1-secretvalue12345')

    document = json.loads(trace.write(tmp_path / 'trace.json').read_text())
    stage = document['stages'][0]
    assert 'secretvalue12345' not in json.dumps(stage)
    assert '[REDACTED]' in stage['error']['message']


def test_trace_redacts_credentials_in_prompts_too(tmp_path):
    trace = TraceCollector('prompt-secret')
    trace.record('llm', system_prompt='Authorization: Bearer abc123token',
                 user_prompt='Use sk-or-v1-secretvalue12345')
    payload = json.loads(trace.write(tmp_path / 'trace.json').read_text())
    assert 'abc123token' not in json.dumps(payload)
    assert 'secretvalue12345' not in json.dumps(payload)


def test_failed_stage_requires_error_and_forbids_structured_output():
    with pytest.raises(ValidationError):
        TraceCollector().record('extract', status='failed', output={'claims': []})


def test_trace_loader_rejects_invalid_root_and_empty_trace_id(tmp_path):
    invalid = tmp_path / 'invalid.json'
    invalid.write_text('[]')
    with pytest.raises(ValueError, match='object'):
        load_trace(invalid)
    invalid.write_text('{"schema_version": 1, "trace_id": "", "stages": []}')
    with pytest.raises(ValueError, match='Trace ID'):
        load_trace(invalid)


def test_structured_diff_reports_nested_additions_removals_and_changes():
    diff = structured_diff(
        {'claims': [{'id': 'c1', 'text': 'old'}], 'status': 'draft'},
        {'claims': [{'id': 'c1', 'text': 'new'}, {'id': 'c2', 'text': 'added'}]},
    )

    assert diff == [
        {'path': '$.claims', 'kind': 'changed',
         'before': [{'id': 'c1', 'text': 'old'}],
         'after': [{'id': 'c1', 'text': 'new'}, {'id': 'c2', 'text': 'added'}]},
        {'path': '$.status', 'kind': 'removed', 'before': 'draft', 'after': None},
    ]
