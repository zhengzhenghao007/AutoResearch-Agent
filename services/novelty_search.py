"""Explicit external prior-work checks; search results are metadata only."""
from pydantic import Field, StrictBool, model_validator
from schemas.multi_source_search import Provider, SearchRequest
from schemas.research import Contract
from services.multi_source_search import multi_search
from services.research_tasks import source_hash
from services.search_history import search_and_save, search_history


class ExternalQuery(Contract):
    query: str = Field(min_length=2, max_length=500)
    sources: list[Provider] = Field(min_length=1, max_length=4)
    approved: StrictBool
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def check_selection(self):
        if not self.approved or len(self.sources) != len(set(self.sources)):
            raise ValueError("Approve one query and select distinct databases.")
        return self


def describe(batch, current):
    outcomes = dict.fromkeys(batch.request.sources, "unknown")
    for source in batch.sources:
        if source.status == "failed":
            outcomes[source.source] = "failed"
        else:
            outcomes[source.source] = "metadata_only" if source.hits else "empty"
    return dict(batch=batch, outcomes=outcomes, novelty="unverified",
                stale=batch.novelty_snapshot != current)


def search_external(store, run_id, request, *, search=multi_search):
    if source_hash(store.load(run_id)) != request.snapshot:
        raise ValueError("Sources changed. Repeat the local comparison before searching.")
    query = SearchRequest(query=request.query, sources=request.sources, limit=5)
    batch = search_and_save(store, run_id, query, search, novelty_snapshot=request.snapshot)
    return describe(batch, source_hash(store.load(run_id)))


def saved_external(store, run_id):
    current = source_hash(store.load(run_id))
    return [describe(batch, current) for batch in search_history(store, run_id) if batch.novelty_snapshot]
