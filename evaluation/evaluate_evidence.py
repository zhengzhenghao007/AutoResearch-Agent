"""Offline evaluation; pending annotations are never accuracy ground truth."""
import argparse
from collections import Counter
from datetime import date
import hashlib
import json
import os
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator
from schemas.research import Contract, Category, CATEGORIES, Document, PaperEvidence
from schemas.pipeline_trace import ErrorAnnotation, ErrorLabel
from services.evidence_extraction import EvidenceExtractor
from services.evidence_review import normalized, review_paper
from services.paper_processing import PaperProcessor
from services.pipeline_trace import MAX_TRACE_BYTES, TraceCollector, load_json_artifact
from services.pipeline_trace import TraceStage
from evaluation.compare_traces import prepare_downstream_replay


class Annotation(Contract):
    page: int = Field(ge=1)
    quote: str = Field(min_length=12)
    category: Category
    supported: bool = Field(strict=True)


class Record(Contract):
    id: str = Field(min_length=1)
    file: str = Field(min_length=1)
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    source: str = Field(min_length=1)
    license: str = Field(min_length=1)
    provenance: str = Field(min_length=1)
    status: Literal['pending_human_review', 'human_reviewed']
    reviewer: str | None = None
    reviewed_at: date | None = None
    max_pages: int = Field(ge=1, le=500)
    annotations: list[Annotation]
    expected_categories: list[Category]
    expected_truncated: bool
    expected_error: bool
    reject_quote: str | None = None
    error_labels: list[ErrorLabel] = Field(default_factory=list)
    error_annotations: list[ErrorAnnotation] = Field(default_factory=list)

    @model_validator(mode='after')
    def provenance_complete(self):
        if self.status == 'human_reviewed':
            if not self.reviewer or not self.reviewed_at or self.reviewed_at > date.today():
                raise ValueError('Human review requires reviewer and valid review date')
        elif self.reviewer is not None or self.reviewed_at is not None:
            raise ValueError('Pending records cannot claim review provenance')
        keys = [(a.page, normalized(a.quote), a.category) for a in self.annotations]
        if len(set(keys)) != len(keys):
            raise ValueError('Duplicate annotations')
        return self


class Manifest(Contract):
    schema_version: Literal[1]
    records: list[Record] = Field(min_length=1)


def load_manifest(path):
    path = Path(path).resolve()
    manifest = Manifest.model_validate_json(path.read_text(encoding='utf-8'))
    ids = set()
    files = set()
    for record in manifest.records:
        file = (path.parent / record.file).resolve()
        if not file.is_relative_to(path.parent) or file == path.parent:
            raise ValueError('Fixture path escapes corpus')
        if record.id in ids or file in files:
            raise ValueError('Duplicate fixture identity')
        ids.add(record.id)
        files.add(file)
        if hashlib.sha256(file.read_bytes()).hexdigest() != record.sha256:
            raise ValueError('Fixture integrity mismatch')
    return manifest


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def _file_hash(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _trace_artifact(path, manifest, records, split_seed, run_label, model_parameters, replay=None):
    root = Path(__file__).resolve().parents[1]
    implementation_files = ('evaluation/evaluate_evidence.py',
                            'services/evidence_extraction.py',
                            'services/evidence_review.py',
                            'schemas/research.py')
    prompt_path = root / 'prompts/evidence_extraction.txt'
    implementation = {name: _file_hash(root / name) for name in implementation_files}
    result = {
        'schema_version': 1, 'kind': 'trace_evaluation', 'run_label': run_label,
        'corpus_sha256': _file_hash(path),
        'implementation_sha256': hashlib.sha256(json.dumps(implementation, sort_keys=True).encode()).hexdigest(),
        'config': {'partition_seed': split_seed, 'model_parameters': model_parameters,
                   'prompt_config_sha256': _file_hash(prompt_path),
                   'evaluation_rule_version': 'literal-evidence-v1'},
        'records': records,
    }
    if replay is not None:
        result['replay_stage'] = replay['replay_stage']
        result['upstream_snapshot_sha256'] = replay['upstream_snapshot_sha256']
    return result


def evaluate(path, *, trace_output=None, run_label='experiment', split_seed=None,
             replay_from=None, replay_stage=None, extractor_mode=None,
             model_name=None, temperature=None, max_tokens=None):
    path = Path(path).resolve()
    manifest = load_manifest(path)
    replay_artifact = None
    replay_records = {}
    replay_bundle = None
    replay_prefixes = {}
    if bool(replay_from) != bool(replay_stage):
        raise ValueError('replay_from and replay_stage must be supplied together')
    if replay_from is not None and trace_output is None:
        raise ValueError('replay requires trace_output so the experiment artifact is retained')
    if replay_from:
        replay_artifact = load_json_artifact(replay_from)
        if replay_artifact.get('schema_version') != 1 or not isinstance(replay_artifact.get('records'), list):
            raise ValueError('Malformed replay evaluation artifact')
        if any(not isinstance(row, dict) or not isinstance(row.get('id'), str)
               for row in replay_artifact['records']):
            raise ValueError('Malformed replay evaluation records')
        replay_ids = [row['id'] for row in replay_artifact['records']]
        if len(replay_ids) != len(set(replay_ids)):
            raise ValueError('Replay artifact contains duplicate record IDs')
        if replay_artifact.get('corpus_sha256') != _file_hash(path):
            raise ValueError('Replay artifact corpus hash differs from manifest')
        replay_bundle = prepare_downstream_replay(replay_artifact, replay_stage)
        replay_records = {row['id']: row for row in replay_artifact.get('records', [])}
        replay_prefixes = {row['id']: row for row in replay_bundle['records']}
        if split_seed is not None and split_seed != replay_artifact.get('config', {}).get('partition_seed'):
            raise ValueError('Replay split_seed differs from baseline')
        split_seed = replay_artifact.get('config', {}).get('partition_seed', 0)
    if split_seed is None:
        split_seed = 0
    if replay_artifact is not None:
        baseline_parameters = replay_artifact.get('config', {}).get('model_parameters', {})
        requested = {'extractor_mode': extractor_mode, 'model_name': model_name,
                     'temperature': temperature, 'max_tokens': max_tokens}
        for key, value in requested.items():
            if value is not None and baseline_parameters.get(key) != value:
                raise ValueError(f'Replay model setting differs from baseline: {key}')
        model_parameters = baseline_parameters
    else:
        extractor_mode = extractor_mode or 'rule'
        if extractor_mode not in ('rule', 'llm'):
            raise ValueError('extractor_mode must be rule or llm')
        temperature = 0.1 if temperature is None else temperature
        max_tokens = 2000 if max_tokens is None else max_tokens
        model_name = model_name or os.getenv('OPENROUTER_MODEL') or 'openrouter/free'
        model_parameters = {'extractor_mode': extractor_mode, 'model_name': model_name,
                            'temperature': temperature, 'max_tokens': max_tokens,
                            'max_retries': 2}
    extractor = None
    if replay_artifact is None:
        if extractor_mode == 'llm':
            from services.llm_client import LLMClient
            client = LLMClient(model_name=model_name, temperature=temperature,
                               max_tokens=max_tokens, max_retries=2)
            model_parameters['model_name'] = client.model_name
            extractor = EvidenceExtractor(mode='llm', llm_client=client)
        else:
            extractor = EvidenceExtractor(mode='rule')
    if replay_stage not in (None, 'evidence_review', 'evaluation'):
        raise ValueError('Supported replay stages are evidence_review and evaluation')
    tp, predicted, gold_count = Counter(), Counter(), Counter()
    reviewed_count = located = supported = claim_count = 0
    failed = []
    trace_records = []
    for record in manifest.records:
        data = (path.parent / record.file).read_bytes()
        trace = TraceCollector() if trace_output is not None or replay_from is not None else None
        replay_row = replay_records.get(record.id)
        replay_prefix = None
        if replay_from is not None:
            if replay_row is None:
                raise ValueError(f'Replay artifact is missing record {record.id}')
            source_record = replay_row
            stage_list = source_record.get('stages', [])
            target = next((item for item in stage_list if item.get('stage') == replay_stage), None)
            if target is None and record.expected_error:
                read_failure = next((item for item in stage_list if item.get('stage') == 'read_parse'), None)
                if read_failure is None or read_failure.get('status') != 'failed':
                    raise ValueError(f'Replay artifact has no failed read snapshot for {record.id}')
                trace = TraceCollector(trace_id=source_record.get('trace_id'))
                trace._stages = [TraceStage.model_validate(item) for item in replay_row['stages']]
                trace_records.append({'id': record.id, 'status': record.status,
                    'partition': hashlib.sha256(f'{split_seed}:{record.id}'.encode()).hexdigest()[:12],
                    'annotations': [item.model_dump(mode='json') for item in record.annotations],
                    'predictions': [], 'error_labels': record.error_labels,
                    'error_annotations': [item.model_dump(mode='json') for item in record.error_annotations],
                    'trace_id': trace.trace_id,
                    'stages': [stage.model_dump(mode='json') for stage in trace.stages],
                    'upstream_stages': replay_prefixes[record.id]['upstream_stages']})
                continue
            if target is None:
                raise ValueError(f'Replay stage {replay_stage!r} missing for record {record.id}')
            replay_prefix = [item for item in stage_list if item.get('sequence', 0) < target.get('sequence', 0)]
            trace = TraceCollector(trace_id=source_record.get('trace_id'))
            trace._stages = [TraceStage.model_validate(item) for item in replay_prefix]
            read_snapshot = next((item for item in trace.stages if item.stage == 'read_parse'), None)
            review_snapshot = next((item for item in stage_list if item.get('stage') == 'evidence_review'), None)
            if read_snapshot is None or review_snapshot is None:
                raise ValueError(f'Replay artifact lacks required paper snapshots for {record.id}')
            doc = Document.model_validate(read_snapshot.structured_output)
            paper = PaperEvidence.model_validate(review_snapshot['inputs']['paper'])
            if replay_stage == 'evidence_review':
                review = review_paper(paper)
                trace.record('evidence_review', inputs={'paper': paper.model_dump(mode='json')},
                             output=review.model_dump(mode='json'))
        else:
            try:
                doc = PaperProcessor(max_pages=record.max_pages).parse_bytes(data, record.id, record.source)
            except ValueError as exc:
                if not record.expected_error or 'No readable text' not in str(exc):
                    raise
                if record.annotations:
                    raise ValueError('Unreadable fixture cannot carry annotation quotes')
                if trace is not None:
                    trace.record('read_parse', status='failed', inputs={'record_id': record.id}, error=exc)
                if record.status == 'human_reviewed':
                    reviewed_count += 1
                if trace is not None:
                    trace_records.append({'id': record.id, 'status': record.status,
                        'partition': hashlib.sha256(f'{split_seed}:{record.id}'.encode()).hexdigest()[:12],
                        'annotations': [item.model_dump(mode='json') for item in record.annotations],
                        'predictions': [], 'error_labels': record.error_labels,
                        'error_annotations': [item.model_dump(mode='json') for item in record.error_annotations],
                        'trace_id': trace.trace_id,
                        'stages': [stage.model_dump(mode='json') for stage in trace.stages]})
                continue
        if trace is not None and replay_from is None:
            trace.record('read_parse', inputs={'record_id': record.id, 'source': record.source,
                         'input_sha256': record.sha256}, output=doc.model_dump(mode='json'))
        pages = {p.number: normalized(p.text) for p in doc.pages}
        for annotation in record.annotations:
            if normalized(annotation.quote) not in pages.get(annotation.page, ''):
                raise ValueError(f'{record.id}: annotation quote not found on cited page')
        if replay_from is None:
            paper = extractor.extract(doc, trace=trace)
        regression_ok = (not record.expected_error and doc.truncated == record.expected_truncated
                         and sorted(c.category for c in paper.claims) == sorted(record.expected_categories))
        if record.reject_quote:
            corrupted = paper.model_copy(deep=True)
            if not corrupted.evidence:
                regression_ok = False
            else:
                corrupted.evidence[0].quote = record.reject_quote
                corrupted.claims[0].text = record.reject_quote
                regression_ok &= not review_paper(corrupted).approved
        if not regression_ok:
            failed.append(record.id)
        predictions = []
        evidence_by_id = {item.id: item for item in paper.evidence}
        for claim in paper.claims:
            for evidence_id in claim.evidence_ids:
                evidence_item = evidence_by_id.get(evidence_id)
                if evidence_item is not None:
                    predictions.append({'page': evidence_item.page, 'quote': evidence_item.quote,
                                        'category': claim.category})
        if trace is not None:
            trace.record('evaluation', inputs={'record_id': record.id,
                         'expected_categories': record.expected_categories,
                         'expected_truncated': record.expected_truncated},
                         output={'actual_categories': sorted(c.category for c in paper.claims),
                                 'regression_ok': regression_ok,
                                 'human_reviewed': record.status == 'human_reviewed'})
            trace_records.append({'id': record.id, 'status': record.status,
                'partition': hashlib.sha256(f'{split_seed}:{record.id}'.encode()).hexdigest()[:12],
                'annotations': [item.model_dump(mode='json') for item in record.annotations],
                'predictions': predictions, 'error_labels': record.error_labels,
                'error_annotations': [item.model_dump(mode='json') for item in record.error_annotations],
                'trace_id': trace.trace_id,
                'stages': [stage.model_dump(mode='json') for stage in trace.stages],
                **({'upstream_stages': replay_prefixes[record.id]['upstream_stages']}
                   if replay_from is not None else {})})
        if record.status != 'human_reviewed':
            continue
        reviewed_count += 1
        gold = {(a.page, normalized(a.quote), a.category) for a in record.annotations}
        support = {(a.page, normalized(a.quote)) for a in record.annotations if a.supported}
        gold_count.update(a.category for a in record.annotations)
        evidence = {e.id: e for e in paper.evidence}
        matched = set()
        for claim in paper.claims:
            predicted[claim.category] += 1
            claim_count += 1
            refs = [evidence[e] for e in claim.evidence_ids if e in evidence]
            located += bool(refs) and all(e.source_id == doc.source.id and normalized(e.quote) in pages.get(e.page, '') for e in refs)
            supported += any((e.page, normalized(e.quote)) in support for e in refs)
            for e in refs:
                key = (e.page, normalized(e.quote), claim.category)
                if key in gold and key not in matched:
                    tp[claim.category] += 1
                    matched.add(key)
                    break
    metrics = None
    if reviewed_count:
        metrics = {'categories': {c: {'true_positive': tp[c], 'predicted': predicted[c], 'gold': gold_count[c],
                    'precision': ratio(tp[c], predicted[c]), 'recall': ratio(tp[c], gold_count[c]),
                    'missingness': ratio(gold_count[c] - tp[c], gold_count[c])} for c in CATEGORIES},
                   'quote_location_rate': ratio(located, claim_count), 'support_rate': ratio(supported, claim_count),
                   'hallucination_rate': ratio(claim_count - supported, claim_count),
                   'predicted_claims': claim_count}
    result = {'reviewed_count': reviewed_count, 'pending_count': len(manifest.records) - reviewed_count,
              'metrics': metrics, 'regressions': {'passed': len(manifest.records) - len(failed), 'failed': failed}}
    if trace_output is not None:
        artifact = _trace_artifact(path, manifest, trace_records, split_seed, run_label,
                                   model_parameters=model_parameters, replay=replay_bundle)
        output_path = Path(trace_output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(artifact, ensure_ascii=False, indent=2).encode('utf-8')
        if len(serialized) > MAX_TRACE_BYTES:
            raise ValueError(f'Evaluation artifact exceeds {MAX_TRACE_BYTES} byte limit')
        output_path.write_bytes(serialized)
        result['trace_output'] = str(output_path)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', nargs='?', default='tests/fixtures/evidence/manifest.json')
    parser.add_argument('--trace-output', help='Write full stage snapshots and frozen-corpus comparison inputs to this JSON file')
    parser.add_argument('--run-label', choices=('baseline', 'experiment'), default='experiment')
    parser.add_argument('--split-seed', type=int)
    parser.add_argument('--extractor-mode', choices=('rule', 'llm'))
    parser.add_argument('--model-name')
    parser.add_argument('--temperature', type=float)
    parser.add_argument('--max-tokens', type=int)
    parser.add_argument('--replay-from', help='Reuse upstream snapshots from a baseline trace artifact')
    parser.add_argument('--replay-stage', choices=('evidence_review', 'evaluation'),
                        help='First stage to execute after loading baseline snapshots')
    args = parser.parse_args()
    result = evaluate(args.manifest, trace_output=args.trace_output,
                      run_label=args.run_label, split_seed=args.split_seed,
                      replay_from=args.replay_from, replay_stage=args.replay_stage,
                      extractor_mode=args.extractor_mode, model_name=args.model_name,
                      temperature=args.temperature, max_tokens=args.max_tokens)
    print(json.dumps(result, indent=2))
    return bool(result['regressions']['failed'])


if __name__ == '__main__':
    raise SystemExit(main())
