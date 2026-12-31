import pytest
from pydantic import ValidationError
from services.research_store import ResearchStore
from services.research_tasks import source_hash
from services.multi_source_search import multi_search
from services.novelty_search import ExternalQuery, search_external, saved_external
from schemas.multi_source_search import SearchHit
from test_research_investigation import corpus


def test_consent_snapshot_and_partial_failure(tmp_path):
    run = corpus()
    store = ResearchStore(tmp_path)
    store.save(run)
    body = dict(query="conformal prediction", sources=["openalex","crossref","arxiv"],
                snapshot=source_hash(run), approved=True)
    for invalid in [dict(approved=False),dict(approved=1),dict(sources=[])]:
        with pytest.raises(ValidationError):
            ExternalQuery(**(body | invalid))
    calls = []
    def adapter(source, query, limit):
        calls.append((source,query,limit))
        if source == "arxiv":
            raise ValueError("private error")
        if source == "openalex":
            return []
        return [SearchHit(source=source, source_id="p", title="Prior paper", rank=1)]
    def send(data):
        return search_external(store,run.id,ExternalQuery(**data),search=lambda r,q:multi_search(r,q,adapter))
    with pytest.raises(ValueError):
        send(body | dict(snapshot="0"*64))
    assert not calls
    result = send(body)
    assert len(calls) == 3 and all(c[1:] == (body["query"],5) for c in calls)
    assert result["outcomes"] == {"openalex":"empty","crossref":"metadata_only","arxiv":"failed"}
    assert result["novelty"] == "unverified" and "private error" not in str(result)
    assert saved_external(store,run.id) == [result]
    run.papers[0].document.source.sha256 = "c"*64
    store.save(run)
    assert saved_external(store,run.id)[0]["stale"]


def test_interrupted_batch_not_empty(tmp_path):
    run = corpus()
    store = ResearchStore(tmp_path)
    store.save(run)
    def crash(*args):
        raise RuntimeError()
    with pytest.raises(RuntimeError):
        search_external(store,run.id,ExternalQuery(query="coverage",sources=["arxiv"],
                        snapshot=source_hash(run),approved=True),search=crash)
    assert saved_external(store,run.id)[0]["outcomes"] == {"arxiv":"unknown"}


def test_http_consent_and_history(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api import research
    from types import SimpleNamespace
    run = corpus()
    store = ResearchStore(tmp_path)
    store.save(run)
    app.dependency_overrides[research.get_workflow] = lambda: SimpleNamespace(store=store)
    def offline(*args):
        return search_external(*args, search=lambda r,q: multi_search(r,q,lambda *a: []))
    monkeypatch.setattr(research, "search_external", offline)
    try:
        client = TestClient(app)
        url = f"/api/research/runs/{run.id}/novelty-search"
        body = dict(query="coverage", sources=["crossref"], snapshot=source_hash(run))
        assert client.post(url, json=body).status_code == 422
        assert client.get(url).json()["items"] == []
        result = client.post(url, json={**body,"approved":True})
        assert result.status_code == 200
        assert result.json()["outcomes"] == {"crossref":"empty"}
        assert client.get(url).json()["items"] == [result.json()]
    finally:
        app.dependency_overrides.pop(research.get_workflow)
