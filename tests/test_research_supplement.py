import pytest
from pydantic import ValidationError
from schemas.multi_source_search import SearchHit
from schemas.research_tasks import ResearchTaskCreate
from services.multi_source_search import multi_search
from services.research_supplement import SupplementRequest, supplement
from services.search_history import search_history
from test_research_decision import plan


def ready(tmp_path):
    ex, task = plan(tmp_path, subquestions=["coverage"])
    for _ in task.steps:
        task = ex.next(task.run_id, task.id)
    return ex, task


def request(task, **changes):
    return SupplementRequest(**(dict(approved=True, source_sha256=task.source_sha256,
        query="coverage", sources=["crossref", "openalex"]) | changes))


def test_consent_current_gap_and_replay(tmp_path):
    ex, task = ready(tmp_path)
    calls = []
    def adapter(source, query, limit):
        calls.append(source)
        return [SearchHit(source=source, source_id="1", title="Paper", rank=1, doi="10.1234/example")]
    def send(req):
        return supplement(ex.store, task.run_id, task.id, req,
                          search=lambda r, q: multi_search(r, q, adapter))
    with pytest.raises(ValidationError):
        request(task, approved=False)
    for change in [dict(query="other"), dict(source_sha256="0"*64)]:
        with pytest.raises(ValueError):
            send(request(task, **change))
    assert not calls
    a = send(request(task))
    b = send(request(task, sources=["openalex", "crossref"]))
    assert a.id == b.id and len(a.groups) == 1
    assert sorted(calls) == ["crossref", "openalex"]
    assert len(search_history(ex.store, task.run_id)) == 1
    assert not ex.store.load(task.run_id).papers


def test_unknown_outcome_never_reissued(tmp_path):
    ex, task = ready(tmp_path)
    def crash(*args):
        raise RuntimeError("interrupted")
    with pytest.raises(RuntimeError):
        supplement(ex.store, task.run_id, task.id, request(task), search=crash)
    with pytest.raises(ValueError, match="unknown"):
        supplement(ex.store, task.run_id, task.id, request(task), search=crash)


def test_family_cap_and_unready_task(tmp_path):
    ex, task = ready(tmp_path)
    def send(t, sources):
        return supplement(ex.store, t.run_id, t.id, request(t, sources=sources),
                          search=lambda r, q: multi_search(r, q, lambda *args: []))
    send(task, ["crossref","openalex","arxiv","semantic_scholar"])
    child = ex.create(task.run_id, ResearchTaskCreate(question="coverage", parent_task_id=task.id))
    with pytest.raises(ValueError, match="suggested"):
        send(child, ["crossref"])
    with pytest.raises(ValueError, match="limit"):
        send(task, ["crossref"])


def test_sibling_reuses_result_and_cannot_reset_cap(tmp_path):
    ex, root = plan(tmp_path, subquestions=["coverage"])
    def child():
        t = ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id))
        for _ in t.steps:
            t = ex.next(t.run_id, t.id)
        return t
    a, b = child(), child()
    def send(t, providers):
        return supplement(ex.store, t.run_id, t.id, request(t, sources=providers),
                          search=lambda r, q: multi_search(r, q, lambda *args: []))
    all_sources = ["arxiv", "openalex", "crossref", "semantic_scholar"]
    assert send(a, all_sources).id == send(b, all_sources).id
    with pytest.raises(ValueError, match="limit"):
        send(b, ["arxiv"])


def test_cooldown_does_not_charge(tmp_path):
    from services.search_history import search_and_save
    from schemas.multi_source_search import SearchRequest
    ex, task = ready(tmp_path)
    def fake(r, q):
        return multi_search(r, q, lambda *args: [])
    search_and_save(ex.store, task.run_id, SearchRequest(query="manual", sources=["arxiv"]), fake)
    with pytest.raises(ValueError, match="cooldown"):
        supplement(ex.store, task.run_id, task.id, request(task, sources=["arxiv", "crossref"]), search=fake)
    result = supplement(ex.store, task.run_id, task.id,
                        request(task, sources=["openalex", "crossref", "semantic_scholar"]), search=fake)
    assert len(result.sources) == 3


def test_supplement_api(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.api import research_tasks
    ex, task = ready(tmp_path)
    app = FastAPI()
    app.include_router(research_tasks.router)
    app.dependency_overrides[research_tasks.get_workflow] = lambda: SimpleNamespace(store=ex.store)
    def offline(*args):
        return supplement(*args, search=lambda r,q: multi_search(r, q, lambda *a: []))
    monkeypatch.setattr(research_tasks, "supplement", offline)
    client = TestClient(app)
    url = f"/api/research/runs/{task.run_id}/tasks/{task.id}/supplement"
    body = request(task).model_dump()
    assert client.post(url, json={**body, "approved": False}).status_code == 422
    assert client.post(url, json={**body, "query": "arbitrary"}).status_code == 400
    result = client.post(url, json=body)
    assert result.status_code == 200 and len(result.json()["sources"]) == 2


def test_concurrent_submission_reserves_before_provider_call(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    ex, task = ready(tmp_path)
    entered, release = Event(), Event()
    calls = []

    def search(run_id, query):
        calls.append(query.query)
        entered.set()
        assert release.wait(10)
        return multi_search(run_id, query, lambda *args: [])

    def send():
        return supplement(ex.store, task.run_id, task.id, request(task), search=search)

    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(send)
        try:
            assert entered.wait(5)
            with pytest.raises(ValueError, match="unknown"):
                send()
        finally:
            release.set()
        assert send().id == first.result().id
    assert calls == ["coverage"]
