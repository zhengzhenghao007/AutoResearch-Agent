import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.api import research_tasks
from memory import lessons
from schemas.research_tasks import ResearchTaskCreate
from test_research_decision import plan


def reviewed():
    return lessons.Review(advice="Check population", conditions="Sparse samples",
                          failure="Missing subgroup", reviewer="R", days=7, approved=True)


def finished(tmp_path):
    ex, task = plan(tmp_path)
    for _ in task.steps:
        task = ex.next(task.run_id, task.id)
    assert task.status == "incomplete"
    return ex, task


def test_project_and_question_scope(tmp_path):
    ex, task = finished(tmp_path)
    rid = task.run_id
    a = lessons.save(ex.store, rid, task.id, reviewed())
    assert lessons.save(ex.store, rid, task.id, reviewed()) == a
    same = ex.create(rid, ResearchTaskCreate(question="Coverage   LIMITS"))
    assert same.id != task.id
    assert lessons.recall(ex.store, rid, same.id) == [a]
    other = ex.create(rid, ResearchTaskCreate(question="Coverage error"))
    assert not lessons.recall(ex.store, rid, other.id)
    _, separate = plan(tmp_path)
    assert not lessons.recall(ex.store, separate.run_id, separate.id)
    with pytest.raises(ValueError):
        lessons.withdraw(ex.store, separate.run_id, separate.id, a.id)
    assert lessons.withdraw(ex.store, rid, task.id, a.id)["withdrawn"]
    assert not lessons.recall(ex.store, rid, same.id)


def test_review_and_expiry(tmp_path):
    ex, task = plan(tmp_path)
    with pytest.raises(ValueError, match="finished"):
        lessons.save(ex.store, task.run_id, task.id, reviewed())
    for invalid in ({"approved":False}, {"approved":1}, {"days":0}, {"conditions":"  "}):
        with pytest.raises(ValidationError):
            lessons.Review(**(reviewed().model_dump() | invalid))
    ex, task = finished(tmp_path)
    with pytest.raises(ValueError, match="Describe"):
        lessons.save(ex.store, task.run_id, task.id, reviewed().model_copy(update={"failure":""}))
    lessons.save(ex.store, task.run_id, task.id, reviewed())
    with lessons.database(ex.store) as db:
        db.execute("UPDATE lessons SET expires=0")
    assert not lessons.recall(ex.store, task.run_id, task.id)


def test_api_review_and_stale_sources(tmp_path, monkeypatch):
    ex, task = finished(tmp_path)
    app = FastAPI()
    app.include_router(research_tasks.router)
    app.dependency_overrides[research_tasks.get_workflow] = lambda: ex
    url = f"/api/research/runs/{task.run_id}/tasks/{task.id}/lessons"
    with TestClient(app) as c:
        assert c.post(url, json={}).status_code == 422
        saved = c.post(url, json=reviewed().model_dump()).json()
        assert c.get(url).json() == [saved]
        assert c.get(url).headers["cache-control"] == "no-store"
        monkeypatch.setattr(lessons, "task_source_hash", lambda *a: "changed")
        assert c.get(url).status_code == 400
        assert c.post(url, json=reviewed().model_dump()).status_code == 400
        assert c.post(url + "/" + saved["id"] + "/withdraw").status_code == 200
