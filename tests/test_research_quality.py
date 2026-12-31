from copy import deepcopy
import json
from pathlib import Path

import pytest

from evaluation.research_quality import blind, score


def report():
    a, b = [dict(id=x, source_id="paper", page=1, quote=x) for x in "ab"]
    return dict(provenance={"corpus_sha256": "a"*64}, cases=[dict(id="q", question="why?", subquestions=[])],
                trials=[dict(case_id="q", repeat=1, baseline=dict(selected=[a, a, b]),
                             executor=dict(selected=[a]))])


def test_blind_pending():
    r = report()
    p = blind(r)
    assert len(p["items"]) == 2
    assert "baseline" not in json.dumps(p)
    row = score(r, p)[0]
    assert row["strict_support"] is None and row["recall_at_6"] is None
    assert row["coverage"] == 0


def test_hand_calculation():
    r = report()
    p = blind(r)
    for item in p["items"]:
        item.update(reviewer="test", verdict="support" if item["quote"] == "a" else "partial", reason="fixture")
    a, b = score(r, p, {"q": ["a", "a", "c"]})
    assert a["strict_support"] == a["recall_at_6"] == 0.5
    assert b["strict_support"] == 1 and b["recall_at_6"] == 0.5
    assert a["coverage"] == 1


def test_stale_and_tampered():
    r = report()
    p = blind(r)
    bad = deepcopy(p)
    bad["items"][0]["page"] += 1
    with pytest.raises(ValueError):
        score(r, bad)
    r["cases"][0]["question"] = "changed"
    with pytest.raises(ValueError):
        score(r, p)


def test_real_report_unreviewed():
    r = json.loads((Path(__file__).resolve().parents[1] / "examples/research-execution/results.json").read_text(encoding="utf8"))
    rows = score(r, blind(r))
    assert len(rows) == 2 * len(r["trials"])
    assert all(row["strict_support"] is None for row in rows)


def test_unclear_and_missing_reviewer():
    r = report()
    p = blind(r)
    for item in p["items"]:
        item.update(verdict="unclear", reason="insufficient context")
    with pytest.raises(ValueError):
        score(r, p)
    for item in p["items"]:
        item["reviewer"] = "test"
    row = score(r, p)[0]
    assert row["unclear"] == 2 and row["strict_support"] is None


def test_cli(tmp_path, monkeypatch, capsys):
    from evaluation.research_quality import main
    source, packet, gold = [tmp_path / name for name in ("source", "packet", "gold")]
    source.write_text(json.dumps(report()), encoding="utf8")
    monkeypatch.setattr("sys.argv", ["quality", "blind", str(source), str(packet)])
    main()
    with pytest.raises(FileExistsError):
        main()
    p = json.loads(packet.read_text(encoding="utf8"))
    monkeypatch.setattr("sys.argv", ["quality", "score", str(source), str(packet), "--gold", str(gold)])
    gold.write_text(json.dumps(dict(snapshot_hash="old", cases={})), encoding="utf8")
    with pytest.raises(ValueError):
        main()
    gold.write_text(json.dumps(dict(snapshot_hash=p["snapshot_hash"], cases={"q": ["a"]})), encoding="utf8")
    main()
    assert json.loads(capsys.readouterr().out)["rows"][0]["recall_at_6"] == 1


def test_changed_evidence_id_invalidates_snapshot():
    r = report()
    p = blind(r)
    r["trials"][0]["executor"]["selected"][0]["id"] = "changed"
    with pytest.raises(ValueError):
        score(r, p)


def test_macro_equal_question_weights_and_paired_delta():
    from evaluation.research_quality import summarize
    rows = [dict(case_id=q, repeat=n, method=m, strict_support=v, recall_at_6=None, coverage=1)
            for q, n, values in [("a", 1, (0, 1)), ("a", 2, (0, 0)), ("b", 1, (1, 1))]
            for m, v in zip(("baseline", "executor"), values)]
    result = summarize(rows)
    assert result["strict_support"]["executor"]["mean"] == .75
    assert result["strict_support"]["paired_delta"]["mean"] == .25
    assert result["recall_at_6"]["baseline"]["mean"] is None
    rows[1]["coverage"] = .5
    assert summarize(rows)["strict_support"]["paired_delta"]["mean"] == 0
    rows.append(rows[0])
    with pytest.raises(ValueError):
        summarize(rows)


def reviewed(r, name):
    packet = blind(r)
    for item in packet["items"]:
        item.update(reviewer=name, verdict="support", reason="fixture")
    return packet


def test_conflicts_require_independent_decision():
    from evaluation.quality_review import reconcile
    r = report()
    a, b = reviewed(r, "Alice"), reviewed(r, "Bob")
    b["items"][0]["verdict"] = "partial"
    merged, log = reconcile(r, a, b)
    assert merged["items"][0]["verdict"] is None
    assert log[0]["status"] == "disputed" and log[1]["status"] == "agreed"
    judge = blind(r)
    judge["items"][0].update(reviewer=" alice ", verdict="partial", reason="test")
    with pytest.raises(ValueError):
        reconcile(r, a, b, judge)
    judge["items"][0]["reviewer"] = "C"
    merged, log = reconcile(r, a, b, judge)
    assert log[0]["status"] == "resolved"
    assert score(r, merged)[0]["strict_support"] == .5
    assert a["items"][0]["verdict"] == "support"
    with pytest.raises(ValueError):
        reconcile(r, a, a)


def test_compare_joint_review_and_threshold():
    from evaluation.quality_review import joint, compare
    a, b = report(), report()
    b["trials"][0]["executor"]["selected"] = [dict(id="c", source_id="paper", page=2, quote="c")]
    combined = joint(a, b)
    p = reviewed(combined, "test")
    for item in p["items"]:
        if item["quote"] == "c":
            item["verdict"] = "partial"
    assert compare(a, b, p, 0)["status"] == "regression"
    assert compare(a, b, p, 1)["status"] == "pass"
    assert compare(a, b, blind(combined), 0)["status"] == "insufficient"
    with pytest.raises(ValueError):
        compare(a, b, p, float("nan"))
    b["provenance"]["corpus_sha256"] = "b"*64
    with pytest.raises(ValueError):
        joint(a, b)


def test_joint_cli_pending(tmp_path, monkeypatch, capsys):
    from evaluation.quality_review import main
    old, new, pool, merged = map(str, [tmp_path / n for n in ("old", "new", "pool", "merged")])
    a, b = report(), report()
    b["trials"][0]["executor"]["selected"][0]["quote"] = "different"
    for path, data in ((old, a), (new, b)):
        Path(path).write_text(json.dumps(data), encoding="utf8")
    monkeypatch.setattr("sys.argv", ["quality", "pool", old, new, pool])
    main()
    monkeypatch.setattr("sys.argv", ["quality", "merge", old, pool, pool, merged, "--other", new])
    main()
    assert all(r["status"] == "pending" for r in json.loads(capsys.readouterr().out)["audit"])
    monkeypatch.setattr("sys.argv", ["quality", "compare", old, new, merged])
    assert main() == 2


def test_comparison_reports_empty_and_unclear_separately():
    from evaluation.quality_review import compare, joint
    old, new = report(), report()
    old["trials"][0]["executor"]["selected"] = []
    packet = reviewed(joint(old, new), "test")
    for item in packet["items"]:
        item["verdict"] = "unclear"
    result = compare(old, new, packet, 1)
    assert result["status"] == "insufficient" and result["delta"] is None
    assert [row["reason"] for row in result["missing"]] == ["empty", "unclear"]
    new["trials"][0]["repeat"] = 2
    with pytest.raises(ValueError):
        joint(old, new)
    new["trials"][0]["repeat"] = 1
    new["cases"][0]["question"] = "changed"
    with pytest.raises(ValueError):
        joint(old, new)
