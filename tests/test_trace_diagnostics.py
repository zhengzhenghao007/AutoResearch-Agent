import pytest
from pydantic import ValidationError

from evaluation.trace_diagnostics import aggregate_diagnostics, diagnose_trace
from schemas.pipeline_trace import ErrorAnnotation, ErrorLabel
from services.pipeline_trace import TraceCollector


def sample_trace():
    trace = TraceCollector('diagnosis-run')
    trace.record('read_parse', output={'pages': [1, 2]})
    trace.record('extract', output={'claims': ['c1', 'c2']})
    trace.record('merge', output={'claims': ['c1']})
    return trace.stages


def test_error_labels_accept_exact_supported_values_and_reject_unknown_values():
    labels: list[ErrorLabel] = ['read_failure', 'extraction_miss', 'hallucination',
        'merge_conflict', 'evaluation_misclassification', 'correction_deletion']
    for index, label in enumerate(labels):
        ErrorAnnotation(trace_id='trace', stage_id=f'stage-{index}', label=label)
    with pytest.raises(ValidationError):
        ErrorAnnotation(trace_id='trace', stage_id='stage-x', label='bad_label')


def test_diagnosis_finds_first_stage_that_diverges_from_expected_snapshots():
    stages = sample_trace()
    diagnosis = diagnose_trace(sample_trace(), expected={
        'read_parse': {'pages': [1, 2]},
        'extract': {'claims': ['c1', 'c2', 'c3']},
        'merge': {'claims': ['c1']},
    })

    assert diagnosis['earliest_stage'] == 'extract'
    assert diagnosis['diffs'] == [{'path': '$.claims', 'kind': 'changed',
                                   'before': ['c1', 'c2', 'c3'],
                                   'after': ['c1', 'c2']}]
    assert diagnosis['confidence'] == 'snapshot_comparison'
    annotation = ErrorAnnotation(trace_id=stages[1].trace_id,
                                 stage_id=stages[1].stage_id, label='extraction_miss')
    assert diagnose_trace(stages, expected={'extract': {'claims': []}},
                          annotations=[annotation])['labels'] == ['extraction_miss']


def test_diagnosis_without_expected_labels_does_not_infer_successful_output_is_wrong():
    assert diagnose_trace(sample_trace()) == {
        'earliest_stage': None, 'diffs': [], 'labels': [], 'confidence': 'undetermined'}


def test_batch_aggregation_reports_label_and_stage_counts_and_null_rates_without_denominator():
    rows = [
        {'stage': 'extract', 'labels': ['extraction_miss']},
        {'stage': 'extract', 'labels': ['hallucination', 'extraction_miss']},
        {'stage': 'review', 'labels': []},
    ]
    result = aggregate_diagnostics(rows)
    assert result['label_counts'] == {'extraction_miss': 2, 'hallucination': 1}
    assert result['stage_counts'] == {'extract': 2, 'review': 1}
    assert result['labels_by_stage']['extract:extraction_miss'] == 2
    assert result['label_rates']['extraction_miss'] == pytest.approx(2 / 3)
    assert aggregate_diagnostics([])['label_rates'] == {}
