import pytest
from test_research_investigation import corpus
from services.novelty_review import Proposal, review


def test_compare_bound_passages_and_unmatched_dimension():
    run = corpus()
    result = review(run, Proposal(method="conformal prediction", dataset="xyznomatch"))
    assert result["status"] == "matches" and result["novelty"] == "unverified"
    row = result["papers"][0]
    assert row["fields"]["dataset"] is None
    hit = row["fields"]["method"]
    assert any(e.id == hit["id"] and e.quote == hit["quote"] and e.page == hit["page"]
               for p in run.papers if p.document.source.id == row["source_id"] for e in p.evidence)


def test_no_match_is_not_no_evidence():
    run = corpus()
    q = Proposal(method="xyznomatch")
    assert review(run, q)["status"] == "no_match"
    for p in run.papers:
        p.evidence[0].quote = "Fabricated text from nowhere."
    assert review(run, q)["status"] == "insufficient"
    with pytest.raises(ValueError):
        review(run, Proposal(method="the and of"))


def test_duplicates_and_scope():
    run = corpus()
    one = run.papers[0]
    run.papers = [one, one.model_copy(deep=True)]
    run.papers[1].document.source.uri = "https://arxiv.org/abs/2401.12345v2"
    one.document.source.uri = "https://arxiv.org/abs/2401.12345v1"
    run.papers[1].document.source.sha256 = "b"*64
    result = review(run, Proposal(method="conformal"))
    assert len(result["papers"]) == 1 and result["duplicates"] == 1


def test_local_api(tmp_path):
    from fastapi.testclient import TestClient
    from backend.app.main import app
    from backend.app.api.research import get_workflow
    from services.research_store import ResearchStore
    from types import SimpleNamespace
    store = ResearchStore(tmp_path)
    run = corpus()
    store.save(run)
    app.dependency_overrides[get_workflow] = lambda: SimpleNamespace(store=store)
    try:
        client = TestClient(app)
        path = f"/api/research/runs/{run.id}/novelty-review"
        assert client.post(path, json={}).status_code == 400
        result = client.post(path, json={"method":"conformal prediction"})
        assert result.status_code == 200
        report = result.json()
        paper = report["papers"][0]
        url = f"/api/research/runs/{run.id}/novelty-notes"
        body = dict(proposal=report["proposal"], snapshot=report["snapshot"], source_id=paper["source_id"],
                    evidence_id=paper["fields"]["method"]["id"], field="method", verdict="difference", note="Design differs")
        saved = client.post(url, json=body)
        assert saved.status_code == 200
        updated = client.post(path, json=report["proposal"]).json()
        assert updated["gaps"]["method"]["status"] == "hypothesis"
        assert client.get(url).json()["items"][0]["note"] == "Design differs"
        plans = f"/api/research/runs/{run.id}/hypotheses"
        plan = {k: body[k] for k in ("proposal", "snapshot", "source_id", "evidence_id")}
        plan.update(comparator="baseline", dataset="fixed data", conditions="same split",
                    metric="error", direction="lower", margin=2, reason="Initial")
        assert client.post(plans, json=dict(plan, margin=0)).status_code == 422
        assert client.post(plans, json=dict(plan, evidence_id="wrong")).status_code == 400
        assert client.post(plans, json=dict(plan, snapshot="0"*64)).status_code == 400
        for _ in range(2):
            assert client.post(plans, json=plan).json()["revision"] == 1
        updated_plan = dict(plan, margin=3, reason="Raise threshold")
        assert client.post(plans, json=updated_plan).json()["revision"] == 2
        assert client.post(url, json=dict(body, verdict="counterexample")).status_code == 200
        assert client.post(plans, json=plan).status_code == 400
        versions = client.get(plans).json()["items"]
        assert [v["plan"]["margin"] for v in versions] == [3, 2]
        assert versions[0]["passage"]["id"] == body["evidence_id"]
        assert not versions[0]["stale"]
    finally:
        app.dependency_overrides.pop(get_workflow)


def test_alias_snapshot_and_counterexample(tmp_path):
    from services.novelty_review import Annotation, save_annotation, history
    from services.research_store import ResearchStore
    run = corpus()
    store = ResearchStore(tmp_path)
    store.save(run)
    q = Proposal(method="xyzunknown", aliases=["conformal prediction"])
    report = review(run, q)
    row = report["papers"][0]
    hit = row["fields"]["method"]
    assert hit["matched_query"] == "conformal prediction"
    a = Annotation(proposal=q, snapshot=report["snapshot"], source_id=row["source_id"],
                   field="method", evidence_id=hit["id"], verdict="counterexample", note="Prior use")
    assert history(store, run.id) == []
    with pytest.raises(ValueError):
        save_annotation(store, run.id, a.model_copy(update={"evidence_id":"fake"}))
    save_annotation(store, run.id, a)
    saved = history(store, run.id)[0]
    assert saved["passage"]["quote"] == hit["quote"] and not saved["stale"]
    run.papers[0].document.source.sha256 = "e"*64
    store.save(run)
    assert history(store, run.id)[0]["stale"]
    with pytest.raises(ValueError):
        save_annotation(store, run.id, a)


def test_gap_report_requires_current_evidence_and_preserves_disagreement(tmp_path):
    from services.novelty_review import Annotation, save_annotation, gap_report
    from services.research_store import ResearchStore
    store = ResearchStore(tmp_path)
    run = corpus()
    store.save(run)
    proposal = Proposal(method="conformal prediction", dataset="xyzunknown")
    report = gap_report(store, run.id, proposal)
    assert report["gaps"]["dataset"]["status"] == "no_match"
    assert report["gaps"]["method"]["status"] == "needs_review"
    paper = report["papers"][0]
    hit = paper["fields"]["method"]
    for verdict, expected in [("difference","hypothesis"),("overlap","conflict"),("counterexample","counterexample")]:
        note = Annotation(proposal=proposal, snapshot=report["snapshot"], field="method",
                          source_id=paper["source_id"], evidence_id=hit["id"], verdict=verdict, note="Check scope")
        save_annotation(store, run.id, note)
        gap = gap_report(store, run.id, proposal)["gaps"]["method"]
        assert gap["status"] == expected
        assert gap["references"][0]["evidence_id"] == hit["id"]
    assert len(gap["references"]) == 3
    assert gap_report(store, run.id, Proposal(method="conformal prediction"))["gaps"]["method"]["status"] == "needs_review"
    run.papers[0].document.source.sha256 = "a"*64
    store.save(run)
    assert gap_report(store, run.id, proposal)["gaps"]["method"]["references"] == []
