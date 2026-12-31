import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from evaluation.compare_traces import compare_runs, prepare_downstream_replay


def artifact(label, *, implementation='impl-a', claims=None, errors=None):
    claims = claims or [{'page': 1, 'quote': 'Supported method quote.', 'category': 'method'}]
    stages = [
        {'stage_id': 'run:1', 'stage': 'read_parse', 'sequence': 1,
         'status': 'succeeded', 'structured_output': {'pages': 1}},
        {'stage_id': 'run:2', 'stage': 'evidence_extraction', 'sequence': 2,
         'status': 'succeeded', 'structured_output': {'predictions': claims}},
    ]
    return {
        'schema_version': 1, 'kind': 'trace_evaluation', 'run_label': label,
        'corpus_sha256': 'corpus-hash', 'implementation_sha256': implementation,
        'config': {'partition_seed': 17, 'model_parameters': {'temperature': 0},
                   'prompt_config_sha256': 'prompt-hash', 'evaluation_rule_version': 'evidence-v1'},
        'records': [{'id': 'paper-1', 'status': 'human_reviewed',
                     'annotations': [{'page': 1, 'quote': 'Supported method quote.',
                                      'category': 'method', 'supported': True},
                                     {'page': 1, 'quote': 'Unsupported result quote.',
                                      'category': 'result', 'supported': False}],
                     'predictions': claims, 'error_labels': errors or [], 'stages': stages}],
    }


def test_compare_reports_reviewed_precision_recall_hallucination_and_slice_regressions():
    baseline = artifact('baseline')
    experiment = artifact('experiment', implementation='impl-b', claims=[
        {'page': 1, 'quote': 'Unsupported result quote.', 'category': 'result'},
    ], errors=['hallucination'])

    report = compare_runs(baseline, experiment)

    assert report['runs']['baseline']['metrics']['precision'] == 1.0
    assert report['runs']['baseline']['metrics']['recall'] == 0.5
    assert report['runs']['baseline']['metrics']['hallucination_rate'] == 0.0
    assert report['runs']['experiment']['metrics']['hallucination_rate'] == 1.0
    assert any(row['record_id'] == 'paper-1' and row['category'] == 'method'
               for row in report['regressions'])
    assert report['runs']['experiment']['error_label_counts'] == {'hallucination': 1}
    assert report['runs']['experiment']['error_label_rates'] == {'hallucination': 1.0}


def test_compare_reports_error_annotations_by_stage_id():
    baseline = artifact('baseline')
    experiment = artifact('experiment')
    experiment['records'][0]['error_annotations'] = [
        {'trace_id': 'run', 'stage_id': 'run:2', 'label': 'extraction_miss'}]
    report = compare_runs(baseline, experiment)
    assert report['runs']['experiment']['error_labels_by_stage'] == {
        'run:2:extraction_miss': 1}


def test_comparison_rejects_corpus_or_control_setting_mismatch():
    baseline = artifact('baseline')
    experiment = artifact('experiment')
    experiment['config']['partition_seed'] = 18
    with pytest.raises(ValueError, match='partition_seed'):
        compare_runs(baseline, experiment)
    experiment = artifact('experiment')
    experiment['config']['model_parameters']['temperature'] = 0.5
    with pytest.raises(ValueError, match='model_parameters'):
        compare_runs(baseline, experiment)
    experiment = artifact('experiment')
    experiment['corpus_sha256'] = 'other-corpus'
    with pytest.raises(ValueError, match='corpus'):
        compare_runs(baseline, experiment)


def test_downstream_replay_contains_identical_upstream_snapshots_and_hash():
    baseline = artifact('baseline')

    replay = prepare_downstream_replay(baseline, stage='evidence_extraction')

    assert replay['replay_stage'] == 'evidence_extraction'
    assert replay['records'][0]['upstream_stages'] == baseline['records'][0]['stages'][:1]
    assert replay['upstream_snapshot_sha256']


def test_pending_records_and_zero_denominators_keep_accuracy_metrics_null():
    baseline = artifact('baseline')
    baseline['records'][0]['status'] = 'pending_human_review'
    experiment = copy.deepcopy(baseline)
    experiment['run_label'] = 'experiment'

    report = compare_runs(baseline, experiment)

    assert report['runs']['baseline']['metrics'] is None
    assert report['runs']['experiment']['metrics'] is None


def test_regression_slices_are_per_record_not_cumulative_across_corpus():
    baseline = artifact('baseline')
    second = copy.deepcopy(baseline['records'][0])
    second['id'] = 'paper-2'
    baseline['records'].append(second)
    experiment = copy.deepcopy(baseline)
    experiment['run_label'] = 'experiment'
    experiment['implementation_sha256'] = 'impl-b'
    experiment['records'][1]['predictions'] = []

    report = compare_runs(baseline, experiment)

    assert {(row['record_id'], row['category'], row['metric'])
            for row in report['regressions']} == {('paper-2', 'method', 'recall')}


def test_downstream_comparison_rejects_changed_upstream_snapshot():
    baseline = artifact('baseline')
    replay = prepare_downstream_replay(baseline, stage='evidence_extraction')
    replay['records'][0]['upstream_stages'][0]['structured_output']['pages'] = 99

    with pytest.raises(ValueError, match='upstream snapshot hash'):
        compare_runs(baseline, replay)


def test_downstream_comparison_requires_exact_record_set():
    baseline = artifact('baseline')
    replay = prepare_downstream_replay(baseline, stage='evidence_extraction')
    replay['records'].clear()
    with pytest.raises(ValueError, match='record IDs'):
        compare_runs(baseline, replay)


def test_downstream_comparison_rejects_duplicate_record_ids():
    baseline = artifact('baseline')
    replay = prepare_downstream_replay(baseline, stage='evidence_extraction')
    replay['records'].append(copy.deepcopy(replay['records'][0]))
    with pytest.raises(ValueError, match='duplicate record IDs'):
        compare_runs(baseline, replay)


def test_artifact_reader_rejects_non_object_and_oversized_payload(tmp_path):
    from evaluation.compare_traces import _read

    malformed = tmp_path / 'malformed.json'
    malformed.write_text('[]')
    with pytest.raises(ValueError, match='object'):
        _read(malformed)
    oversized = tmp_path / 'oversized.json'
    oversized.write_bytes(b' ' * (25 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match='byte limit'):
        _read(oversized)


def test_compare_cli_writes_machine_readable_report(tmp_path):
    baseline = artifact('baseline')
    experiment = artifact('experiment', implementation='impl-b')
    baseline_path, experiment_path, output_path = (tmp_path / 'baseline.json',
        tmp_path / 'experiment.json', tmp_path / 'report.json')
    baseline_path.write_text(json.dumps(baseline))
    experiment_path.write_text(json.dumps(experiment))
    result = subprocess.run([sys.executable, '-m', 'evaluation.compare_traces',
        '--baseline', str(baseline_path), '--experiment', str(experiment_path),
        '--output', str(output_path)], capture_output=True, text=True,
        cwd=Path(__file__).resolve().parents[1])

    assert result.returncode == 0, result.stderr
    assert json.loads(output_path.read_text())['corpus_sha256'] == 'corpus-hash'
