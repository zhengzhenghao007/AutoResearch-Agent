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
    reviews = f"{url}/{identity}/reviews"
    assert client.get(reviews).json() == {"items": []}
    assert client.post(reviews, json={}).status_code == 400
    assert client.get(reviews + "/missing").status_code == 400
    assert client.get(f"{url}/{identity}/evidence-diff").status_code == 400
    pair = f"{url}/{identity}/review-pairs/first/second"
    assert client.get(pair).status_code == 400
    assert client.post(pair, json={}).status_code == 400
    comparison = f"{url}/{identity}/compare/other"
    assert client.get(url + "?status=failed").json()["active"] is True
    assert client.get(url + "?before=-1").status_code == 422
    assert client.get(url + "?status=bogus").status_code == 400
    assert client.get(url + "/reports").json() == {"items": [], "next_cursor": None}
    assert client.get(url + "/reports?before=-1").status_code == 422
    assert client.get(reviews + "/missing/decisions").status_code == 400
    assert client.get(comparison).status_code == 400
    assert client.get(comparison + "/history").json() == {"items": []}
    assert client.post(comparison + "/history/missing?allowed_drop=2").status_code == 422
    assert client.post(comparison + "/history/missing?allowed_drop=0").status_code == 400
    assert client.post(comparison, json={"packet": {}, "allowed_drop": 2}).status_code == 422


def test_project_snapshot_review_and_drift(tmp_path, monkeypatch):
    from services.experiment_runner import CORPUS
    store = ResearchStore(tmp_path)
    run = ResearchRun.model_validate_json(CORPUS.read_bytes())
    store.save(run)
    jobs = ExperimentJobs(store, run.id)
    first = jobs.start(Submission(question="How is missing data handled?", keywords=["missing", "data"]))
    result = wait(jobs)
    if result["status"] == "failed":
        folder = jobs.base / first
        pytest.fail((folder / "manifest.json").read_text()[-400:] + (folder / "worker.log").read_text()[-650:])
    assert result["status"] == "completed" and len(result["pairs"]) == 1
    packet = jobs.review(first)
    assert packet["items"] and "method" not in packet["items"][0]
    assert packet["corpus_sha256"] == result["corpus"]
    jobs.start(Submission(parent=first))
    assert wait(jobs)["status"] == "reproduced"
    run.papers[0].document.pages[0].text += " additional text"
    store.save(run)
    jobs.start(Submission(parent=first))
    changed = wait(jobs)
    assert changed["status"] == "inputs_changed"
    assert changed["diagnostics"] == {"inputs": ["corpus"]}
    assert "pairs" not in changed
    assert jobs.review(first) == packet
    with monkeypatch.context() as patch:
        patch.setattr("evaluation.research_quality.blind", lambda report: {"items": []})
        with pytest.raises(ValueError, match="No quotations"):
            jobs.review(first)
    (jobs.base / first / "results.json").write_bytes(b"{}")
    with pytest.raises(ValueError):
        jobs.review(first)
    with pytest.raises(ValueError):
        Submission(question="test", keywords=["test", "Test"])
    with pytest.raises(ValueError):
        Submission(question="test", keywords=["two words"])


def test_batch_separates_queries_from_scoring(tmp_path):
    from services.experiment_runner import CORPUS
    store = ResearchStore(tmp_path)
    run = ResearchRun.model_validate_json(CORPUS.read_bytes())
    store.save(run)
    jobs = ExperimentJobs(store, run.id)
    questions = [
        dict(question="How are missing values handled?", subquestions=["missing data"], keywords=["imputation"]),
        dict(question="What is robustness?", subquestions=["perturbations"], keywords=["coverage"]),
    ]
    for invalid in ([], questions * 3, questions[:1] * 2, [dict(questions[0], keywords=[])]):
        with pytest.raises(ValueError):
            Submission(questions=invalid)
    with pytest.raises(ValueError):
        Submission(questions=questions, parent="b"*32)
    identity = jobs.start(Submission(questions=questions, repeats=2))
    result = wait(jobs)
    assert result["status"] == "completed"
    assert [(p["case_id"],p["repeat"]) for p in result["pairs"]] == [
        ("project_1",1), ("project_1",2), ("project_2",1), ("project_2",2)]
    assert result["cases"][0]["facets"] == [["imputation"]]
    packet = jobs.review(identity)
    assert {tuple(i["subquestions"]) for i in packet["items"]} == {("missing data",), ("perturbations",)}
    jobs.start(Submission(parent=identity))
    replay = wait(jobs)
    assert replay["status"] == "reproduced" and replay["cases"] == result["cases"]
    assert jobs.review(replay["id"]) == packet
    candidate = replay["id"]
    assert jobs.comparison_pool(identity, candidate) == packet
    with pytest.raises(ValueError):
        jobs.comparison_pool(identity, identity)
    incomplete = jobs.compare_attempts(identity, candidate, packet, 0)
    assert incomplete["status"] == "insufficient" and incomplete["delta"] is None
    assert {row["version"] for row in incomplete["missing"]} == {"old", "new"}
    assert all(row["reason"] == "unreviewed" for row in incomplete["missing"])
    for item in packet["items"]:
        item.update(verdict="support", reviewer="test", reason="fixture")
    result = jobs.compare_attempts(identity, candidate, packet, 0)
    assert result["status"] == "pass" and result["delta"] == 0
    assert result["before"] == result["after"] == 1
    from copy import deepcopy
    scope = f"pool-{identity}-{candidate}"
    first = jobs.import_review(scope, packet)
    other = deepcopy(packet)
    for item in other["items"]:
        item["reviewer"] = "second"
    other["items"][0]["verdict"] = "partial"
    second = jobs.import_review(scope, other)
    preview = jobs.compare_reviews(scope, first, second)
    decision = jobs.comparison_pool(identity, candidate)
    decision["review_pair"] = preview["review_pair"]
    decision["items"][0].update(verdict="support", reviewer="judge", reason="fixture")
    merged = jobs.merge_reviews(scope, first, second, decision)
    assert {r["version"] for r in jobs.reviews(scope)[0]["rows"]} == {"reference", "candidate"}
    saved = jobs.save_comparison(identity, candidate, merged, .05)
    assert saved["status"] == "pass" and saved["revision"] == merged
    assert jobs.save_comparison(identity, candidate, merged, .05) == saved
    jobs.save_comparison(identity, candidate, merged, 0)
    reopened = ExperimentJobs(store, run.id)
    assert [r["allowed_drop"] for r in reopened.comparisons(identity, candidate)] == [0, .05]
    assert reopened.comparisons(candidate, identity) == []
    with reopened.db() as db:
        db.executemany("INSERT INTO attempts VALUES(?,?,NULL,1,0,'failed','{}')",
                       [(f"{i:032x}", run.id) for i in range(51)])
    assert identity not in {row["id"] for row in reopened.list()}
    newest = reopened.history(status="failed")
    assert len(newest["items"]) == 50
    last = reopened.history(status="failed", before=newest["next_cursor"])
    assert len(last["items"]) == 1 and last["next_cursor"] is None
    assert reopened.history(status="completed")["items"][0]["id"] == identity
    pair = reopened.history(baseline=candidate, candidate=identity)
    assert [item["id"] for item in pair["items"]] == [identity, candidate]
    assert all(len(item["pairs"]) == 4 for item in pair["items"])
    page = reopened.report_index(limit=1)
    assert page["items"][0]["merge"]["first"] == first
    assert "reviewer" not in str(page)
    single = reopened.save_comparison(identity, candidate, first, 0)
    older = reopened.report_index(before=page["next_cursor"], limit=1)
    assert older["items"][0]["report"] == saved and older["next_cursor"] is None
    assert reopened.report_index()["items"][0] == {"report": single, "merge": None}
    decisions = reopened.review_decisions(scope, merged)
    assert len(decisions) == 1 and decisions[0]["decision"]["reviewer"] == "judge"
    assert decisions[0]["second"]["verdict"] == "partial"
    stranger = "c"*32
    store.save(ResearchRun(id=stranger, topic="other", plan=[]))
    isolated = ExperimentJobs(store, stranger)
    assert isolated.report_index()["items"] == []
    with pytest.raises(ValueError):
        isolated.history(baseline=identity, candidate=candidate)
    with pytest.raises(ValueError):
        isolated.review_decisions(scope, merged)
    assert reopened.saved_review(scope, merged) == dict(packet, items=[decision["items"][0], *packet["items"][1:]])
    with pytest.raises(ValueError):
        jobs.save_comparison(candidate, identity, merged, 0)
    packet["items"][0]["quote"] += " altered"
    with pytest.raises(ValueError):
        jobs.compare_attempts(identity, candidate, packet, 0)


def test_review_history_binds_packet_and_preserves_versions(tmp_path):
    from copy import deepcopy
    store = setup(tmp_path)
    jobs = ExperimentJobs(store, "a"*32)
    identity = jobs.start(Submission())
    assert wait(jobs)["status"] == "completed"
    packet = jobs.review(identity)
    with pytest.raises(ValueError):
        jobs.import_review(identity, packet)
    packet["items"][0].update(verdict="unclear", reviewer="R1", reason="Missing context")
    first = jobs.import_review(identity, packet)
    assert jobs.import_review(identity, packet) == first
    before = deepcopy(packet)
    packet["items"][0].update(verdict="support", reason="Verified")
    second = jobs.import_review(identity, packet)
    history = ExperimentJobs(store, "a"*32).reviews(identity)
    assert [r["id"] for r in history] == [second, first]
    assert any(r["strict_support"] == 1 for r in history[0]["rows"])
    assert all(r["strict_support"] is None for r in history[1]["rows"])
    assert jobs.saved_review(identity, first) == before
    other = ExperimentJobs(store, "b"*32)
    with pytest.raises(ValueError):
        other.saved_review(identity, first)
    for key in ["snapshot_hash", "corpus_sha256"]:
        with pytest.raises(ValueError):
            jobs.import_review(identity, dict(packet, **{key:"f"*64}))
    packet["items"][0]["quote"] += " altered"
    with pytest.raises(ValueError):
        jobs.import_review(identity, packet)
    assert len(jobs.reviews(identity)) == 2


def test_dual_review_and_bound_adjudication(tmp_path):
    jobs = ExperimentJobs(setup(tmp_path), "a"*32)
    identity = jobs.start(Submission())
    assert wait(jobs)["status"] == "completed"

    def vote(name, outcome):
        packet = jobs.review(identity)
        packet["items"][0].update(reviewer=name, verdict=outcome, reason="checked")
        return packet

    a = jobs.import_review(identity, vote("Alice", "support"))
    b = jobs.import_review(identity, vote("Bob", "partial"))
    same = jobs.import_review(identity, vote(" ALICE ", "partial"))
    with pytest.raises(ValueError):
        jobs.compare_reviews(identity, a, same)
    preview = jobs.compare_reviews(identity, a, b)
    assert preview["audit"][0]["status"] == "disputed"
    assert "votes" not in str(preview) and "Alice" not in str(preview)
    assert len(jobs.reviews(identity)) == 3
    with pytest.raises(ValueError):
        jobs.merge_reviews(identity, a, b)
    decision = dict(vote("Bob", "partial"), review_pair=preview["review_pair"])
    with pytest.raises(ValueError):
        jobs.merge_reviews(identity, a, b, decision)
    decision["items"][0]["reviewer"] = "Carol"
    with pytest.raises(ValueError):
        jobs.merge_reviews(identity, b, a, decision)
    merged = jobs.merge_reviews(identity, a, b, decision)
    assert jobs.merge_reviews(identity, a, b, decision) == merged
    assert jobs.saved_review(identity, merged)["items"][0]["reviewer"] == "Carol"
    assert jobs.reviews(identity)[0]["merge"]["resolved"] == 1
    with pytest.raises(ValueError):
        jobs.compare_reviews(identity, a, merged)
    agreed = jobs.import_review(identity, vote("Dan", "support"))
    assert jobs.merge_reviews(identity, a, agreed) != a


def test_mismatch_evidence_uses_frozen_pages(tmp_path, monkeypatch):
    import json
    from services import experiment_runner as runner
    store = setup(tmp_path)
    run = ResearchRun.model_validate_json(runner.CORPUS.read_bytes())
    store.save(run)
    jobs = ExperimentJobs(store, run.id)
    original = jobs.start(Submission(question="What about missing values?", keywords=["missing"]))
    assert wait(jobs)["status"] == "completed"
    with pytest.raises(ValueError):
        jobs.evidence_diff(original)

    def changed_worker(folder, spec, cancelled):
        data = json.loads((jobs.base / original / "results.json").read_bytes())
        trial = data["trials"][0]
        baseline = trial["baseline"]
        selected = baseline["selected"]
        replacement = next(e.model_dump() for p in run.papers for e in p.evidence if e.model_dump() not in selected)
        baseline["selected"] = [replacement, *reversed(selected[1:])]
        baseline["metrics"] = runner.measure_selection(run, baseline["selected"], data["cases"][0]["facets"])
        (folder / "results.json").write_text(json.dumps(data), encoding="utf8")

    monkeypatch.setattr(runner, "_worker", changed_worker)
    replay = jobs.start(Submission(parent=original))
    assert wait(jobs)["status"] == "mismatch"
    run.papers[0].document.pages[0].text += " newer text"
    store.save(run)
    report = jobs.evidence_diff(replay)
    assert report["original"] == original and report["replay"] == replay
    changes = report["evidence"]
    assert {e["change"] for e in changes} == {"added", "removed", "moved"}
    assert all(e["method"] == "baseline" and e["quote"] in e["context"] and e["page"] > 0 for e in changes)
    assert all("uri" not in e for e in changes)
    with pytest.raises(ValueError):
        ExperimentJobs(store, "b"*32).evidence_diff(replay)
    from evaluation.verify_evidence_diff import verify
    exported = tmp_path / "diff.json"
    exported.write_text(json.dumps(report), encoding="utf8")
    assert verify(exported, jobs.base)["status"] == "verified"
    import subprocess
    import sys
    command = [sys.executable, "-m", "evaluation.verify_evidence_diff", str(exported), "--root", str(jobs.base)]
    checked = subprocess.run(command, capture_output=True, check=True, timeout=30)
    assert json.loads(checked.stdout)["evidence_changes"] == len(changes)
    original_bytes = exported.read_bytes()
    report["evidence"][0]["quote"] += " altered"
    exported.write_text(json.dumps(report), encoding="utf8")
    assert "diff.json: evidence mismatch" in verify(exported, jobs.base)["errors"]
    exported.write_bytes(original_bytes)
    checked = subprocess.run(command + ["--corpus", str(tmp_path / "missing.json")],
                             capture_output=True, timeout=30)
    assert checked.returncode == 1 and "corpus: missing" in json.loads(checked.stdout)["errors"]
    replay_path = jobs.base / replay / "results.json"
    raw = replay_path.read_bytes()
    replay_path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="integrity"):
        jobs.evidence_diff(replay)
    problems = verify(exported, jobs.base)
    assert problems["status"] == "invalid"
    assert any(replay + "/results.json" in e for e in problems["errors"])
    replay_path.write_bytes(raw)
    (jobs.base / original / "run.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="snapshot"):
        jobs.evidence_diff(replay)

    (jobs.base / replay / "manifest.json").unlink()
    (jobs.base / original / "results.json").unlink()
    problems = verify(exported, jobs.base)
    assert any(original + "/run.json" in e for e in problems["errors"])
    assert replay + "/manifest.json: missing" in problems["errors"]
    assert original + "/results.json: missing" in problems["errors"]
