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
        assert result.json()["papers"][0]["fields"]["method"]["id"]
    finally:
        app.dependency_overrides.pop(get_workflow)
