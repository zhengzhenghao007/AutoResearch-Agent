"""Deterministic trace localization and aggregate error-label reports."""
from collections import Counter

from services.pipeline_trace import structured_diff


def diagnose_trace(stages, expected=None, annotations=()):
    """Find the earliest failed stage or output that diverges from a reference.

    Without an expected snapshot, successful outputs are deliberately not
    judged; only an explicit failed-stage status can be localized.
    """
    expected = expected or {}
    annotations = list(annotations)
    for stage in sorted(stages, key=lambda item: item.sequence):
        if stage.status == 'failed':
            labels = sorted({item.label for item in annotations if item.stage_id == stage.stage_id})
            return {'earliest_stage': stage.stage, 'diffs': [], 'labels': labels,
                    'confidence': 'stage_failure'}
        reference = expected.get(stage.stage_id, expected.get(stage.stage))
        if reference is None:
            continue
        differences = structured_diff(reference, stage.structured_output)
        if differences:
            labels = sorted({item.label for item in annotations if item.stage_id == stage.stage_id})
            return {'earliest_stage': stage.stage, 'diffs': differences,
                    'labels': labels, 'confidence': 'snapshot_comparison'}
    return {'earliest_stage': None, 'diffs': [], 'labels': [],
            'confidence': 'undetermined' if not expected else 'no_divergence'}


def aggregate_diagnostics(rows, total_samples=None):
    """Count stage and label frequencies; undefined denominators stay null."""
    rows = list(rows)
    labels = Counter(label for row in rows for label in set(row.get('labels', [])))
    stages = Counter(row.get('stage', 'unknown') for row in rows)
    labels_by_stage = Counter((row.get('stage', 'unknown'), label)
                              for row in rows for label in set(row.get('labels', [])))
    denominator = len(rows) if total_samples is None else total_samples
    rates = ({label: count / denominator for label, count in sorted(labels.items())}
             if denominator else {label: None for label in sorted(labels)})
    return {'sample_count': len(rows), 'label_counts': dict(sorted(labels.items())),
            'label_rates': rates, 'stage_counts': dict(sorted(stages.items())),
            'labels_by_stage': {f'{stage}:{label}': count
                                for (stage, label), count in sorted(labels_by_stage.items())}}
