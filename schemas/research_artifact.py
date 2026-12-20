"""Shared provenance for derived research outputs."""
from pydantic import Field
from schemas.research import Contract


class ResearchArtifactRef(Contract):
    run_id: str = Field(min_length=1)
    task_id: str = Field(min_length=1)
    snapshot_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    artifact_id: str = Field(min_length=1)
    upstream_ids: list[str] = Field(default_factory=list)
