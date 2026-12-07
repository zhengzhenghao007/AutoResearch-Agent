"""Versioned snapshots for tracing multi-stage research pipelines."""
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field, model_validator

from schemas.research import Contract

ErrorLabel = Literal[
    'read_failure', 'extraction_miss', 'hallucination', 'merge_conflict',
    'evaluation_misclassification', 'correction_deletion',
]


class TraceStage(Contract):
    schema_version: Literal[1] = 1
    trace_id: str = Field(min_length=1)
    stage_id: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    sequence: int = Field(ge=1)
    attempt: int | None = Field(default=None, ge=1)
    status: Literal['succeeded', 'failed'] = 'succeeded'
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    inputs: dict[str, Any] = Field(default_factory=dict)
    system_prompt: str | None = None
    user_prompt: str | None = None
    raw_response: Any = None
    structured_output: Any = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    error: dict[str, Any] | None = None

    @model_validator(mode='after')
    def failed_stage_has_no_output(self):
        if self.status == 'failed' and (self.error is None or self.structured_output is not None):
            raise ValueError('Failed stages require an error and cannot have structured output')
        return self


class ErrorAnnotation(Contract):
    trace_id: str = Field(min_length=1)
    stage_id: str = Field(min_length=1)
    label: ErrorLabel
    record_id: str | None = None
    note: str | None = None

