import json
import subprocess

import pytest
from memory import feedback, hypotheses, paired
from memory.paired_worker import compare
from services.experiments import import_experiment
from services.novelty_review import Annotation, Proposal, review, save_annotation
from services.research_store import ResearchStore
from test_research_investigation import corpus


def test_direction_and_missing():
    assert compare([[0.3, 0.1]], "higher", 0.2)["status"] == "met"
    assert compare([[0.3, 0.1]], "lower", 0.2)["status"] == "not_met"
    assert compare([[1, 2], [None, 3]], "lower", 1)["status"] == "unresolved"


def test_pairing(tmp_path, monkeypatch):
    store = ResearchStore(tmp_path)
    run = corpus()
    store.save(run)
    rid = run.id
    proposal = Proposal(method="conformal prediction")
    report = review(run, proposal)
    paper = report["papers"][0]
    binding = dict(proposal=proposal, snapshot=report["snapshot"], source_id=paper["source_id"],
                   evidence_id=paper["fields"]["method"]["id"])
    note = Annotation(**binding, field="method", verdict="difference", note="Different loss")
    save_annotation(store, rid, note)
    plan = hypotheses.Plan(**binding, comparator="standard", dataset="trial", conditions="same split",
                           metric="time in ms", direction="lower", margin=2, reason="initial")
    hypotheses.save(store, rid, plan)
    data = dict(title="trial", columns=[dict(name=k, unit=u) for k,u in
                [("new","ms"), ("old","ms"), ("other","s")]],
                rows=[dict(sample_id=str(n), values=dict(new=n, old=5, other=1)) for n in (2,4)])
    ds = import_experiment(store, rid, json.dumps(data).encode()).experiments[-1]
    mapping = paired.Pairing(dataset_id=ds.id, proposed="new", baseline="old", confirmed=True)
    for changes in (dict(confirmed=False),dict(baseline="new"),dict(baseline="other"),dict(dataset_id="a"*64)):
        with pytest.raises(ValueError):
            paired.execute(store, rid, 1, mapping.model_copy(update=changes))
    result = paired.execute(store, rid, 1, mapping)
    assert result["status"] == "met" and result["gain"] == "2" and result["reproduced"]

    median_mapping = paired.Pairing(**(mapping.model_dump() | {"template": "paired-median-v1"}))
    assert result["registered_template"] == "paired-mean-v1"
    with pytest.raises(ValueError, match="Statistic differs"):
        paired.execute(store, rid, 1, median_mapping)
    second = hypotheses.save(store, rid, plan.model_copy(update={"template": "paired-median-v1"}))
    assert second["revision"] == 2
    with pytest.raises(ValueError, match="Statistic differs"):
        paired.execute(store, rid, 2, mapping)
    median_result = paired.execute(store, rid, 2, median_mapping)
    assert median_result["gain"] == "2" and "baseline_mean" not in median_result
    replayed = paired.replay(store, rid, 2, median_result["id"])
    assert replayed["reproduced"] and replayed["registered_template"] == "paired-median-v1"
    assert replayed["plan_saved_at"] == second["saved_at"]

    from contextlib import closing
    second["plan"].pop("template")
    second["revision"] = 3
    with closing(hypotheses.database(store)) as db, db:
        db.execute("INSERT INTO versions VALUES(?,?,?)", (rid, 3, json.dumps(second)))
    legacy = paired.execute(store, rid, 3, median_mapping)
    assert legacy["registered_template"] is None
    assert paired.replay(store, rid, 3, legacy["id"])["registered_template"] is None
    with pytest.raises(ValueError):
        paired.Pairing(**(mapping.model_dump() | {"template": "arbitrary"}))

    binding = hypotheses.ObservationBinding(dataset_id=ds.id, proposed="new", baseline="old")
    bound = plan.model_copy(update={"binding": binding})
    version = hypotheses.save(store, rid, bound)
    assert version["revision"] == 4
    for changes in (dict(baseline="new"),dict(baseline="other"),dict(dataset_id="b"*64)):
        invalid = binding.model_copy(update=changes)
        with pytest.raises(ValueError):
            hypotheses.save(store, rid, plan.model_copy(update={"binding":invalid}))
    other_data = dict(data, protocol="same title, different dataset")
    other = import_experiment(store, rid, json.dumps(other_data).encode()).experiments[-1]
    for changes in (dict(baseline="new",proposed="old"),dict(dataset_id=other.id)):
        with pytest.raises(ValueError, match="mapping differs"):
            paired.execute(store, rid, 4, mapping.model_copy(update=changes))
    assert not paired.history(store, rid, 4)
    assert feedback.feedback(store, rid, 4)["action"] == "run"
    assert feedback.feedback(store, rid, 3)["action"] == "bind"
    check = paired.execute(store, rid, 4, mapping)
    for status, expected in [("unresolved","collect"), ("failed","inspect"), ("mismatch","inspect")]:
        assert feedback.assess(bound, [dict(check, status=status)])[0] == expected
    assert feedback.assess(bound, [dict(check, status="not_met", gain="1/2")])[0] == "revise"
    assert feedback.assess(bound, [dict(check, gain="1/2")])[0] == "inspect"
    assert feedback.assess(bound, [dict(check, gain="3"), check])[0] == "inspect"
    assert feedback.assess(bound, [dict(replay_of=check["id"], status="failed"), check])[0] == "inspect"
    assert feedback.assess(bound, [dict(check, registered_template=None)])[0] == "inspect"
    assert check["registered_binding"] == binding.model_dump()
    assert paired.replay(store, rid, 4, check["id"])["registered_binding"] == binding.model_dump()
    assert legacy["registered_binding"] is None

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.app.api import research
    from workflow.evidence_workflow import EvidenceWorkflow
    app = FastAPI()
    app.include_router(research.router)
    app.dependency_overrides[research.get_workflow] = lambda: EvidenceWorkflow(store=store)
    with TestClient(app) as client:
        url = f"/api/research/runs/{rid}/hypotheses/4/feedback"
        advice = client.get(url).json()
        assert advice["action"] == "replicate" and advice["check_id"] == check["id"]
        assert client.get(url).json() == advice
        endpoint = url + "/task"
        submission = dict(token=advice["followup"]["token"], approved=True, max_steps=1)
        assert client.post(endpoint, json=dict(submission, approved=False)).status_code == 400
        assert client.post(endpoint, json=dict(submission, approved=1)).status_code == 422
        assert client.post(endpoint, json=dict(submission, max_steps=5)).status_code == 422
        assert client.post(endpoint, json=dict(submission, token="0"*64)).status_code == 400
        task = client.post(endpoint, json=submission).json()
        assert task["status"] == "ready" and task["usage"]["steps"] == 0
        assert task["budget"]["max_steps"] == 1
        assert [q["question"] for q in task["subquestions"]] == advice["followup"]["questions"]
        executor = feedback.ResearchTaskExecutor(store)
        executor.next(rid, task["id"])
        resumed = feedback.ResearchTaskExecutor(store).next(rid, task["id"])
        assert resumed.status == "budget_exhausted"
        linked = client.get(url).json()["linked_review"]
        assert linked["task_id"] == task["id"] and linked["remaining_steps"] == 0
        assert linked["action"] == "increase_budget" and linked["stop_reason"]
        assert all(not q["checked"] and not q["references"] for q in linked["questions"])
        duplicate = client.post(endpoint, json=dict(submission, max_steps=4)).json()
        assert duplicate["id"] == task["id"] and duplicate["budget"]["max_steps"] == 1
        assert duplicate["usage"]["steps"] == 1
        paired.execute(store, rid, 4, mapping)
        assert client.post(endpoint, json=submission).status_code == 400
        fresh = client.get(url).json()
        assert client.post(endpoint, json=dict(submission, token=fresh["followup"]["token"])).json()["id"] == task["id"]
        assert len(executor.list(rid)) == 1
        assert len(paired.history(store, rid, 4)) == 3
        revised = hypotheses.save(store, rid, bound.model_copy(update={"margin": 3}))
        rev = revised["revision"]
        paired.execute(store, rid, rev, mapping)
        offer = feedback.feedback(store, rid, rev)
        assert offer["action"] == "revise" and offer["linked_review"] is None
        review_task = feedback.follow_up(store, rid, rev, feedback.Confirmation(
            token=offer["followup"]["token"], approved=True))
        for _ in range(4):
            review_task = executor.next(rid, review_task.id)
        summary = feedback.feedback(store, rid, rev)["linked_review"]
        assert summary["task_id"] == review_task.id and all(q["checked"] for q in summary["questions"])
        assert [[r["id"] for r in q["references"]] for q in summary["questions"]] == [
            step.result.evidence_ids for step in review_task.steps if step.tool == "inspect_sources"]
        assert client.get(url).json()["linked_review"] == linked
        path = f"/api/research/runs/{rid}/hypotheses/1/paired"
        assert client.post(path, json=median_mapping.model_dump()).status_code == 400
        assert client.post(path, json=dict(mapping.model_dump(), confirmed=False)).status_code == 400
        assert client.post(path, json=mapping.model_dump()).json()["gain"] == "2"
        assert len(client.get(path).json()["items"]) == 2

        replay_url = path + "/" + result["id"] + "/replay"
        replay = client.post(replay_url).json()
        assert replay["reproduced"] and replay["gain"] == "2"
        assert not replay["live_data_changed"] and replay["replay_of"] == result["id"]
        assert client.post(path + "/" + replay["id"] + "/replay").status_code == 400

    with pytest.raises(ValueError, match="No replayable"):
        paired.replay(store, rid, 2, result["id"])
    with monkeypatch.context() as patch:
        live = store.load(rid)
        live.experiments[0].data.rows[0].values["new"] = 100
        patch.setattr(store, "load", lambda _: live)
        old = paired.replay(store, rid, 1, result["id"])
        assert old["live_data_changed"] and old["gain"] == "2"
        script = tmp_path / "modified.py"
        script.write_text("raise RuntimeError")
        patch.setattr(paired, "WORKER", script)
        assert paired.replay(store, rid, 1, result["id"])["status"] == "worker_changed"
    with monkeypatch.context() as patch:
        patch.setattr(paired, "compute", lambda _: {"status":"not_met"})
        assert paired.replay(store, rid, 1, result["id"])["status"] == "mismatch"

    def timeout(payload):
        raise subprocess.TimeoutExpired("worker", 10)
    monkeypatch.setattr(paired, "compute", timeout)
    assert paired.execute(store, rid, 1, mapping)["status"] == "timeout"
    assert paired.replay(store, rid, 1, result["id"])["status"] == "timeout"
    calls = iter([dict(status="met"), dict(status="not_met")])
    monkeypatch.setattr(paired, "compute", lambda _: next(calls))
    assert paired.execute(store, rid, 1, mapping)["status"] == "mismatch"
    assert paired.history(store, rid, 1)[-1] == result
    save_annotation(store, rid, note.model_copy(update={"verdict":"counterexample"}))
    blocked = feedback.feedback(store, rid, 4)
    assert blocked["action"] == "review" and "followup" not in blocked
    with pytest.raises(ValueError, match="Feedback changed"):
        feedback.follow_up(store, rid, 4, feedback.Confirmation(token=fresh["followup"]["token"], approved=True))
    assert any(r["verdict"] == "counterexample" for r in blocked["references"])
    with pytest.raises(ValueError):
        paired.execute(store, rid, 1, mapping)

    with closing(paired.database(store)) as db, db:
        db.execute("UPDATE paired_snapshots SET data=? WHERE attempt=?", (b"{}", result["id"]))
    with pytest.raises(ValueError, match="Snapshot changed"):
        paired.replay(store, rid, 1, result["id"])


def test_worker_runs_in_clean_directory(monkeypatch):
    from pathlib import Path
    seen = []
    original = subprocess.run
    monkeypatch.setenv("LOCAL_TEST_SECRET", "not-for-worker")

    def inspect(args, **kwargs):
        assert "LOCAL_TEST_SECRET" not in kwargs["env"]
        directory = Path(kwargs["cwd"])
        assert directory != Path.cwd() and not list(directory.iterdir())
        seen.append(directory)
        return original(args, **kwargs)

    monkeypatch.setattr(paired.subprocess, "run", inspect)
    result = paired.compute(b'{"rows":[[4,2]],"direction":"higher","margin":2}')
    assert result["status"] == "met"
    assert seen and not seen[0].exists()

def test_quota_failures_are_sanitized(monkeypatch):
    def refused(*args, **kwargs):
        raise OSError("private host details")
    monkeypatch.setattr(paired.limits, "install", refused)
    assert paired.limits.main() == paired.limits.SETUP_FAILED
    for code, expected in [(71, "quota_setup"), (72, "memory"), (1, "worker"), (-9, "signal")]:
        result = paired.failure(subprocess.CalledProcessError(code, "secret", stderr=b"private"))
        assert result["failure_code"] == expected
        assert "private" not in str(result) and "secret" not in str(result)


def test_os_worker_limits():
    import sys
    from pathlib import Path
    if sys.platform not in ("linux", "win32"):
        pytest.skip("OS quotas unavailable")
    path = str(Path(paired.limits.__file__).resolve())
    prefix = f"import runpy; m=runpy.run_path({path!r}); m['install']()\n"
    def probe(script):
        return subprocess.run([sys.executable, "-I", "-S", "-c", prefix + script],
                              capture_output=True, timeout=12).returncode
    assert probe("try:\n bytearray(m['MEMORY_BYTES'])\nexcept MemoryError:\n raise SystemExit(72)") == 72
    assert probe("while True: pass") in (0xC0000044, -9, -24)


def test_median_of_paired_differences():
    from memory.paired_median import compare as median
    rows = [[1, 0], [102, 100], [50, 60]]
    assert median(rows, "higher", 1) == {"gain":"1", "status":"met"}
    assert compare(rows, "higher", 1)["status"] == "not_met"
    assert median(rows[:2], "lower", 1)["gain"] == "-3/2"
    assert median([[None, 1]], "higher", 1)["status"] == "unresolved"
