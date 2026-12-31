"""Controlled comparison of frozen-corpus trace evaluation artifacts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from services.evidence_review import normalized
from services.pipeline_trace import load_json_artifact


CONTROL_KEYS = ('partition_seed', 'model_parameters', 'prompt_config_sha256',
                'evaluation_rule_version')


def _digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(data).hexdigest()


def _record_metrics(records):
    reviewed = [record for record in records if record.get('status') == 'human_reviewed']
    if not reviewed:
        return None, {}
    tp = Counter()
    predicted = Counter()
    gold = Counter()
    hallucinated = total_predictions = 0
    slices = {}
    for record in reviewed:
        annotations = record.get('annotations', [])
        predictions = record.get('predictions', [])
        local_tp = Counter()
        local_predicted = Counter()
        local_gold = Counter()
        support = {(item['page'], normalized(item['quote'])) for item in annotations
                   if item.get('supported') is True}
        hallucinated += sum((item['page'], normalized(item['quote'])) not in support
                            for item in predictions)
        total_predictions += len(predictions)
        expected = {(item['page'], normalized(item['quote']), item['category'])
                    for item in annotations}
        record_matched = set()
        for item in annotations:
            gold[item['category']] += 1
            local_gold[item['category']] += 1
        for item in predictions:
            category = item['category']
            predicted[category] += 1
            local_predicted[category] += 1
            key = (item['page'], normalized(item['quote']), category)
            if key in expected and key not in record_matched:
                tp[category] += 1
                local_tp[category] += 1
                record_matched.add(key)
        categories = set(item['category'] for item in annotations) | set(
            item['category'] for item in predictions)
        slices[record['id']] = {
            category: {
                'precision': local_tp[category] / local_predicted[category] if local_predicted[category] else None,
                'recall': local_tp[category] / local_gold[category] if local_gold[category] else None,
            }
            for category in sorted(categories)
        }
    true_positive = sum(tp.values())
    predicted_count = sum(predicted.values())
    gold_count = sum(gold.values())
    metrics = {
        'precision': true_positive / predicted_count if predicted_count else None,
        'recall': true_positive / gold_count if gold_count else None,
        'hallucination_rate': hallucinated / total_predictions if total_predictions else None,
        'true_positive': true_positive, 'predicted': predicted_count,
        'gold': gold_count, 'reviewed_records': len(reviewed),
        'categories': {
            category: {
                'true_positive': tp[category], 'predicted': predicted[category], 'gold': gold[category],
                'precision': tp[category] / predicted[category] if predicted[category] else None,
                'recall': tp[category] / gold[category] if gold[category] else None,
            }
            for category in sorted(set(tp) | set(predicted) | set(gold))
        },
    }
    return metrics, slices


def prepare_downstream_replay(baseline, stage):
    """Freeze every snapshot before `stage` for replay by a downstream module."""
    replay_records = []
    for record in baseline.get('records', []):
        stages = record.get('stages', [])
        target = next((item for item in stages if item.get('stage') == stage), None)
        if target is None:
            failed_read = any(item.get('stage') == 'read_parse' and item.get('status') == 'failed'
                              for item in stages)
            if not failed_read:
                raise ValueError(f"Replay stage {stage!r} missing for record {record.get('id')}")
            replay_records.append({'id': record['id'], 'upstream_stages': stages, 'skipped': True})
            continue
        upstream = [item for item in stages if item.get('sequence', 0) < target.get('sequence', 0)]
        replay_records.append({'id': record['id'], 'upstream_stages': upstream, 'skipped': False})
    frozen = sorted(replay_records, key=lambda item: item['id'])
    return {
        'schema_version': 1, 'kind': 'downstream_replay', 'run_label': 'experiment',
        'replay_stage': stage, 'corpus_sha256': baseline.get('corpus_sha256'),
        'config': baseline.get('config', {}), 'records': replay_records,
        'upstream_snapshot_sha256': _digest(frozen),
    }


def compare_runs(baseline, experiment):
    if baseline.get('schema_version') != 1 or experiment.get('schema_version') != 1:
        raise ValueError('Unsupported evaluation artifact schema')
    if baseline.get('corpus_sha256') != experiment.get('corpus_sha256'):
        raise ValueError('Baseline and experiment corpus hashes differ')
    for key in CONTROL_KEYS:
        if baseline.get('config', {}).get(key) != experiment.get('config', {}).get(key):
            raise ValueError(f'Controlled evaluation setting differs: {key}')
    if experiment.get('replay_stage'):
        replay = prepare_downstream_replay(baseline, experiment['replay_stage'])
        if experiment.get('upstream_snapshot_sha256') != replay['upstream_snapshot_sha256']:
            raise ValueError('Downstream replay upstream snapshot hash differs from baseline')
        actual_records = {row.get('id'): row for row in experiment.get('records', [])}
        expected_records = {row['id']: row for row in replay['records']}
        if len(actual_records) != len(experiment.get('records', [])):
            raise ValueError('Replay artifact contains duplicate record IDs')
        if len(expected_records) != len(replay['records']):
            raise ValueError('Baseline contains duplicate record IDs')
        if set(actual_records) != set(expected_records):
            raise ValueError('Replay record IDs differ from baseline')
        for record_id, expected in expected_records.items():
            if actual_records[record_id].get('upstream_stages') != expected['upstream_stages']:
                raise ValueError(f'Upstream snapshot differs for record {record_id}')

    runs = {}
    per_record = {}
    for name, artifact in (('baseline', baseline), ('experiment', experiment)):
        metrics, slices = _record_metrics(artifact.get('records', []))
        labels = Counter(label for record in artifact.get('records', [])
                         for label in set(record.get('error_labels', [])))
        labels_by_stage = Counter(
            (annotation.get('stage_id', 'unspecified'), annotation.get('label'))
            for record in artifact.get('records', [])
            for annotation in record.get('error_annotations', [])
            if isinstance(annotation, dict) and annotation.get('label'))
        runs[name] = {'metrics': metrics, 'error_label_counts': dict(sorted(labels.items())),
                      'error_labels_by_stage': {
                          f'{stage_id}:{label}': count
                          for (stage_id, label), count in sorted(labels_by_stage.items())},
                      'error_label_rates': {
                          label: count / len(artifact.get('records', []))
                          for label, count in sorted(labels.items())
                      } if artifact.get('records') else {},
                      'implementation_sha256': artifact.get('implementation_sha256')}
        per_record[name] = slices

    regressions = []
    baseline_ids = set(per_record['baseline'])
    experiment_ids = set(per_record['experiment'])
    for record_id in sorted(baseline_ids | experiment_ids):
        for category in sorted(set(per_record['baseline'].get(record_id, {})) |
                               set(per_record['experiment'].get(record_id, {}))):
            before = per_record['baseline'].get(record_id, {}).get(category, {})
            after = per_record['experiment'].get(record_id, {}).get(category, {})
            for metric in ('precision', 'recall'):
                old, new = before.get(metric), after.get(metric)
                if old is not None and new is not None and new < old:
                    regressions.append({'record_id': record_id, 'category': category,
                                        'metric': metric, 'baseline': old,
                                        'experiment': new})
    return {'schema_version': 1, 'corpus_sha256': baseline['corpus_sha256'],
            'runs': runs, 'regressions': regressions}


def _read(path):
    artifact = load_json_artifact(path)
    if artifact.get('schema_version') != 1 or not isinstance(artifact.get('records'), list):
        raise ValueError('Malformed evaluation artifact')
    if any(not isinstance(row, dict) or not isinstance(row.get('id'), str)
           for row in artifact['records']):
        raise ValueError('Malformed evaluation artifact records')
    ids = [row['id'] for row in artifact['records']]
    if len(ids) != len(set(ids)):
        raise ValueError('Evaluation artifact contains duplicate record IDs')
    return artifact


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--experiment')
    parser.add_argument('--prepare-replay-stage')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    baseline = _read(args.baseline)
    if args.prepare_replay_stage:
        report = prepare_downstream_replay(baseline, args.prepare_replay_stage)
    elif args.experiment:
        report = compare_runs(baseline, _read(args.experiment))
    else:
        parser.error('provide --experiment or --prepare-replay-stage')
    Path(args.output).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
