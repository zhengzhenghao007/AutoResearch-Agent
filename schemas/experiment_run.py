"""Allowed experiment configuration. No command or script inputs."""
from typing import Literal
from pydantic import Field
from schemas.research import Contract


class ExperimentSpec(Contract):
    template: Literal["retrieval-pair-v1"] = "retrieval-pair-v1"
    repeats: int = Field(default=1, ge=1, le=5, strict=True)
    seconds: int = Field(default=120, ge=1, le=600, strict=True)
    evidence_limit: Literal[6] = 6
