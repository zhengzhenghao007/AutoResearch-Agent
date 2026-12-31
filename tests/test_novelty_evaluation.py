import pytest
from requests import Timeout
from test_research_investigation import corpus
from evaluation.evaluate_novelty import packet, evaluate, recall
from services.novelty_review import Proposal, review
from services.novelty_search import describe
from services.multi_source_search import multi_search
from schemas.multi_source_search import SearchRequest


def test_cutoff_and_duplicate_hits():
    assert recall(list(range(11)), {0,10}) == .5
    assert recall([1,1], {1,2}) == .5
    assert recall([], {1}) == 0
    assert recall([1], set()) is None


def test_pending_partial_and_complete():
    run = corpus()
    data = packet(run)
    assert evaluate(run, data)["macro_recall_at_10"] is None
    data["reviewer"] = "synthetic fixture"
    for case in data["cases"]:
        for sid in case["relevant"]:
            case["relevant"][sid] = False
    assert evaluate(run, data)["macro_recall_at_10"] is None
    for case in data["cases"]:
        case["relevant"][next(iter(case["relevant"]))] = True
    assert evaluate(run, data)["macro_recall_at_10"] is not None
    data["cases"][0]["relevant"][next(iter(data["cases"][0]["relevant"]))] = None
    assert evaluate(run, data)["macro_recall_at_10"] is None


def test_stale_and_incomplete_scope_rejected():
    run = corpus()
    data = packet(run)
    data["cases"][0]["relevant"].popitem()
    with pytest.raises(ValueError):
        evaluate(run, data)
    data = packet(run)
    run.papers[0].document.source.sha256 = "a"*64
    with pytest.raises(ValueError):
        evaluate(run, data)


def test_same_topic_does_not_imply_same_method():
    result = review(corpus(), Proposal(problem="conformal", method="xyznonexistent"))
    assert result["papers"] and all(p["fields"]["method"] is None for p in result["papers"])


def test_timeout_never_implies_novelty():
    def timeout(*args):
        raise Timeout()
    batch = multi_search("r", SearchRequest(query="coverage",sources=["crossref"]),timeout)
    result = describe(batch, None)
    assert result["outcomes"] == {"crossref":"failed"}
    assert result["novelty"] == "unverified"


def test_pinned_ranking_is_an_engineering_regression_only():
    run = corpus()
    result = evaluate(run, packet(run))
    titles = {p.document.source.id:p.document.source.title for p in run.papers}
    assert [titles[row["ranked"][0]] for row in result["cases"]] == [
        "Conformal Prediction with Missing Values",
        "Probabilistically robust conformal prediction",
        "Epistemic Uncertainty in Conformal Scores: A Unified Approach",
    ]
    assert result["scored_cases"] == 0 and result["novelty"] == "unverified"


def test_cli_roundtrip_and_no_overwrite(tmp_path, monkeypatch, capsys):
    import json
    from evaluation.evaluate_novelty import main
    path = tmp_path / "blind.json"
    monkeypatch.setattr("sys.argv", ["evaluate_novelty", "--prepare", str(path)])
    main()
    with pytest.raises(FileExistsError):
        main()
    data = json.loads(path.read_text(encoding="utf8"))
    assert "ranked" not in data["cases"][0]
    monkeypatch.setattr("sys.argv", ["evaluate_novelty", "--labels", str(path)])
    main()
    assert json.loads(capsys.readouterr().out)["macro_recall_at_10"] is None


def test_invalid_judgments_and_duplicate_corpus():
    run = corpus()
    data = packet(run)
    labels = data["cases"][0]["relevant"]
    labels[next(iter(labels))] = True
    with pytest.raises(ValueError):
        evaluate(run, data)
    data["reviewer"] = "fixture"
    labels[next(iter(labels))] = 1
    with pytest.raises(ValueError):
        evaluate(run, data)
    run.papers.append(run.papers[0])
    with pytest.raises(ValueError):
        packet(run)
