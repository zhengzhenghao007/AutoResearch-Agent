"""Collect, persist, load, and compare pipeline stage snapshots."""
import json
import re
from pathlib import Path
from typing import Any
from uuid import uuid4

from schemas.pipeline_trace import TraceStage


MAX_TRACE_BYTES = 25 * 1024 * 1024
_SECRET_KEY = re.compile(r'(?:api[_-]?key|authorization|access[_-]?token|secret|password)', re.I)
_SECRET_VALUE = re.compile(r'(?i)(bearer\s+)[A-Za-z0-9._~+/-]+=*|\b(?:sk-or-v1|sk)-[A-Za-z0-9_-]{12,}')


def load_json_artifact(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    if source.stat().st_size > MAX_TRACE_BYTES:
        raise ValueError(f'Artifact exceeds {MAX_TRACE_BYTES} byte limit')
    try:
        payload = json.loads(source.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'Invalid JSON artifact: {source}') from exc
    if not isinstance(payload, dict):
        raise ValueError('Artifact root must be a JSON object')
    return payload


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _redact(item) for key, item in value.items()
                if not _SECRET_KEY.search(str(key))}
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, str):
        return _SECRET_VALUE.sub(lambda match: (match.group(1) if match.lastindex else '') + '[REDACTED]', value)
    if hasattr(value, 'model_dump'):
        return _redact(value.model_dump(mode='json'))
    return value


class TraceCollector:
    def __init__(self, trace_id: str | None = None):
        self.trace_id = trace_id or uuid4().hex
        self._stages: list[TraceStage] = []

    @property
    def stages(self) -> list[TraceStage]:
        return list(self._stages)

    def record(self, stage: str, *, attempt: int | None = None,
                status: str = 'succeeded', inputs: dict | None = None,
                system_prompt: str | None = None, user_prompt: str | None = None,
                raw_response: Any = None, output: Any = None,
                metadata: dict | None = None, error: Any = None) -> TraceStage:
        sequence = len(self._stages) + 1
        if error is not None and not isinstance(error, dict):
            error = {'type': type(error).__name__, 'message': str(error)}
        snapshot = TraceStage(
            trace_id=self.trace_id, stage_id=f'{self.trace_id}:{sequence}',
            stage=stage, sequence=sequence, attempt=attempt, status=status,
            inputs=_redact(inputs or {}), system_prompt=_redact(system_prompt),
            user_prompt=_redact(user_prompt), raw_response=_redact(raw_response),
            structured_output=_redact(output), metadata=_redact(metadata or {}),
            error=_redact(error),
        )
        self._stages.append(snapshot)
        return snapshot

    def write(self, path: str | Path) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = {'schema_version': 1, 'trace_id': self.trace_id,
                   'stages': [stage.model_dump(mode='json') for stage in self._stages]}
        data = json.dumps(payload, ensure_ascii=False, indent=2).encode('utf-8')
        if len(data) > MAX_TRACE_BYTES:
            raise ValueError(f'Trace exceeds {MAX_TRACE_BYTES} byte limit')
        target.write_bytes(data)
        return target


def load_trace(path: str | Path) -> TraceCollector:
    payload = load_json_artifact(path)
    if payload.get('schema_version') != 1:
        raise ValueError('Unsupported trace schema version')
    trace_id = payload.get('trace_id')
    if not isinstance(trace_id, str) or not trace_id.strip():
        raise ValueError('Trace ID must be a non-empty string')
    if not isinstance(payload.get('stages'), list):
        raise ValueError('Trace stages must be a JSON array')
    stages = [TraceStage.model_validate(item) for item in payload.get('stages', [])]
    if any(stage.trace_id != trace_id for stage in stages):
        raise ValueError('Trace contains inconsistent trace IDs')
    if [stage.sequence for stage in stages] != list(range(1, len(stages) + 1)):
        raise ValueError('Trace stage sequence is not contiguous')
    collector = TraceCollector(trace_id=trace_id)
    collector._stages = stages
    return collector


def structured_diff(before: Any, after: Any) -> list[dict[str, Any]]:
    """Return deterministic, path-addressed diffs for JSON-like values."""
    changes: list[dict[str, Any]] = []

    def walk(left: Any, right: Any, path: str) -> None:
        if isinstance(left, dict) and isinstance(right, dict):
            keys = sorted(set(left) | set(right), key=str)
            for key in keys:
                child = f'{path}.{key}'
                if key not in right:
                    changes.append({'path': child, 'kind': 'removed', 'before': left[key], 'after': None})
                elif key not in left:
                    changes.append({'path': child, 'kind': 'added', 'before': None, 'after': right[key]})
                else:
                    walk(left[key], right[key], child)
        elif left != right:
            changes.append({'path': path, 'kind': 'changed', 'before': left, 'after': right})

    walk(before, after, '$')
    return changes

