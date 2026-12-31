import time
import pytest
from services.experiment_jobs import ExperimentJobs, Submission
from services.research_store import ResearchStore
from schemas.research import ResearchRun


def setup(tmp_path):
    store = ResearchStore(tmp_path)
    for name in ("a","b"):
        store.save(ResearchRun(id=name*32, topic="test", plan=[]))
    return store


def wait(jobs):
    for _ in range(600):
        row = jobs.list()[0]
        if row["status"] not in ("running", "cancelling"):
            return row
        time.sleep(.1)
    pytest.fail("worker did not finish")


def test_background_replay_and_isolation(tmp_path):
    store = setup(tmp_path)
    jobs = ExperimentJobs(store, "a"*32)
    other = ExperimentJobs(store, "b"*32)
    first = jobs.start(Submission())
    assert other.list() == []
    with pytest.raises(ValueError):
        other.start(Submission(parent=first))
    result = wait(jobs)
    assert result["status"] == "completed" and len(result["pairs"]) == 5
    assert "packages" not in str(result)
    jobs.start(Submission(parent=first))
    replay = wait(jobs)
    assert replay["status"] == "reproduced" and replay["parent"] == first
    assert len(jobs.list()) == 2


def test_cancel_and_duplicate_start(tmp_path):
    jobs = ExperimentJobs(setup(tmp_path), "a"*32)
    identity = jobs.start(Submission(repeats=5))
    with pytest.raises(ValueError):
        jobs.start(Submission())
    jobs.cancel(identity)
    assert wait(jobs)["status"] == "cancelled"
    with pytest.raises(ValueError):
        jobs.start(Submission(parent=identity))

def test_retrieval_routes(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.research import get_workflow
    from types import SimpleNamespace

    store = setup(tmp_path)
    monkeypatch.setitem(app.dependency_overrides, get_workflow, lambda: SimpleNamespace(store=store))
    monkeypatch.setattr(ExperimentJobs, "_run", lambda *args: None)
    url = "/api/research/runs/" + "a"*32 + "/retrieval-experiments"
    client = TestClient(app)
    assert client.post(url, json={"repeats":6}).status_code == 422
    identity = client.post(url, json={"repeats":2}).json()["id"]
    assert client.post(f"{url}/{identity}/cancel").is_success
    assert client.get(url).json()["items"][0]["status"] == "cancelling"
