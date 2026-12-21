"""Explicit, single-query authorization for an unresolved task gap."""
from pydantic import Field, StrictBool, model_validator
from schemas.multi_source_search import SearchRequest
from services.research_decision import decide
from services.research_tasks import ResearchTaskExecutor, task_source_hash
from services.search_history import search_and_save
from services.multi_source_search import multi_search


class SupplementRequest(SearchRequest):
    approved: StrictBool
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    limit: int = Field(default=5, ge=1, le=5, strict=True)

    @model_validator(mode="after")
    def require_permission(self):
        if not self.approved or "sources" not in self.model_fields_set:
            raise ValueError("Explicit approval and database selection required")
        return self


def supplement(store, run_id, task_id, request: SupplementRequest, *, search=multi_search):
    executor = ResearchTaskExecutor(store)
    task = executor.snapshot(run_id, task_id)
    if task.source_sha256 != request.source_sha256 or task_source_hash(store.load(run_id), task.mode) != task.source_sha256:
        raise ValueError("Source snapshot changed. Refresh the plan.")
    advice = decide(task)
    if advice.action != "suggest_search" or request.query not in advice.queries:
        raise ValueError("Only a currently suggested search may be submitted.")
    root = task
    while root.parent_task_id:
        root = executor.snapshot(run_id, root.parent_task_id)
    query = SearchRequest(query=request.query, sources=sorted(request.sources), limit=request.limit)
    return search_and_save(store, run_id, query, search=search,
                           authorization=(root.id, task.id, task.source_sha256))
