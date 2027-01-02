from copy import deepcopy

import pytest

from evaluation.joint_acceptance import accept, reference_labels, evaluate_recall
from services import experiment_runner as runner
from schemas.research import ResearchRun


def test_four_modules_offline(tmp_path):
    result = accept(tmp_path)
    assert result["engineering"] == "passed"
    assert result["scientific"] == "demo_only"
    assert result["measurement"]["ready"] is False
    assert result["measurement"]["pending"] == {"evidence":1310, "papers":15, "quotations":50}
    assert "demo_corpus" in result["measurement"]["blockers"]
    assert result["recall"]["summary"] is None
    assert result["related_work"]["macro_recall_at_10"] is None
    assert result["support"]["executor"]["mean"] is None
    assert result["original"] != result["replay"]
    assert len(result["trials"]) == 5
    for trial in result["trials"]:
        assert trial["steps"] > 0 and trial["task_id"]
        assert trial["action"] in ("review", "suggest_search")
        assert trial["novelty"] == "unverified"
        assert max(trial["baseline_count"], trial["executor_count"]) <= 6
    assert any(t["related"] for t in result["trials"])
    assert (tmp_path / "acceptance.json").exists()


def test_recall_requires_complete_bound_labels():
    run = ResearchRun.model_validate_json(runner.CORPUS.read_bytes())
    cases = runner.CASES[:1]
    packet = reference_labels(run, cases)
    a, b = [e.model_dump() for p in run.papers for e in p.evidence][:2]
    trial = dict(case_id=cases[0]["id"], repeat=1, baseline=dict(selected=[a]), executor=dict(selected=[a,b]))
    report = dict(cases=cases,trials=[trial],provenance={"corpus_sha256":"test"})
    labels = deepcopy(packet)
    labels["reviewer"] = "fixture"
    judgments = labels["cases"][0]["relevant"]
    judgments[a["id"]] = True
    assert evaluate_recall(report, packet, labels)["summary"] is None
    for key in judgments:
        judgments[key] = key in (a["id"], b["id"])
    summary = evaluate_recall(report, packet, labels)["summary"]
    assert summary["baseline"]["mean"] == .5
    assert summary["executor"]["mean"] == 1
    assert summary["paired_delta"]["mean"] == .5
    labels["snapshot"] = "changed"
    with pytest.raises(ValueError):
        evaluate_recall(report, packet, labels)


def test_preparation_rejects_demo_and_prejudged_inputs(tmp_path):
    with pytest.raises(ValueError, match="independent"):
        accept(tmp_path, prepare_only=True)
    with pytest.raises(ValueError, match="blank"):
        accept(tmp_path, prepare_only=True, corpus=runner.CORPUS, labels={})
    assert not list(tmp_path.iterdir())


def test_public_case_cannot_be_declared_holdout(tmp_path):
    with pytest.raises(ValueError, match="overlap"):
        accept(tmp_path, corpus=runner.CORPUS, questions=[dict(question="Missing?", keywords=["missing"])])


def test_external_input_and_cli_measurement_gate(tmp_path, monkeypatch):
    import json
    import sys
    from evaluation.joint_acceptance import main
    from schemas.research import CATEGORIES, Claim, Document, Evidence, Page, PaperEvidence, Review, Source
    from services.literature_synthesis import build_suggestions, synthesize

    quote = "We use a median filter to remove impulsive noise."
    paper = PaperEvidence(
        document=Document(source=Source(id="paper", title="Synthetic fixture", uri="upload:fixture", sha256="c"*64),
                          pages=[Page(number=1, text=quote)], total_pages=1),
        evidence=[Evidence(id="e1", source_id="paper", page=1, quote=quote)],
        claims=[Claim(id="c1", text=quote, category="method", evidence_ids=["e1"])],
        missing_fields=[k for k in CATEGORIES if k != "method"])
    run = ResearchRun(id="d"*32, topic="filters", plan=[], papers=[paper],
                      review=Review(approved=True, issues=[]), artifacts=synthesize([paper]),
                      generated_claims=build_suggestions([paper]))
    corpus, questions = tmp_path/"run.json", tmp_path/"questions.json"
    corpus.write_text(run.model_dump_json(), encoding="utf8")
    questions.write_text(json.dumps([dict(question="Which filter removes noise?", keywords=["median"])]))
    args = ["accept", "--require-measurement", "--corpus", str(corpus), "--questions", str(questions)]
    prepared = tmp_path / "prepared"
    with monkeypatch.context() as guarded:
        from evaluation import evaluate_novelty
        guarded.setattr(evaluate_novelty, "evaluate", lambda *a: pytest.fail("early ranking"))
        guarded.setattr(runner, "execute", lambda *a, **kw: pytest.fail("early retrieval"))
        guarded.setattr(sys, "argv", ["accept", "--prepare-only", *args[2:], "--output", str(prepared)])
        assert main() == 0
        from tools.annotation_preflight import check
        from tools.pilot_annotation import annotate, prepare
        pilot = tmp_path / "pilot"
        paths = corpus, questions, prepared, pilot
        prepare(*paths, "pilot-a")
        with pytest.raises(FileExistsError):
            prepare(*paths, "pilot-b")
        answers = iter(["y", "? unclear"])
        annotate(*paths, 1, lambda _: next(answers))
        annotate(*paths, 1, lambda _: "q")
        annotate(*paths, 1, lambda _: "n")
        events = [json.loads(line) for line in (pilot / "notes.jsonl").read_text(encoding="utf8").splitlines()]
        assert [e["choice"] for e in events] == ["y", "?", "n"]
        assert events[1]["note"] == "unclear"
        folders = [tmp_path / name for name in ("alice", "bob")]
        for folder, vote in zip(folders, (True, False)):
            folder.mkdir()
            for name in ("paper-labels.json", "reference-labels.json"):
                sheet = json.loads((prepared / name).read_bytes())
                sheet["reviewer"] = folder.name
                votes = sheet["cases"][0]["relevant"]
                votes[next(iter(votes))] = vote if name == "paper-labels.json" else None
                (folder / name).write_text(json.dumps(sheet))
        resumed = check(corpus, questions, prepared, [pilot, folders[0]])
        assert resumed["papers"][0]["pending"] == 0
        assert not resumed["papers"][0]["disagreements"]
        result = check(corpus, questions, prepared, folders)
        assert len(result["papers"][0]["disagreements"]) == 1
        assert result["evidence"][0]["pending"] == 1
        assert not result["evidence"][0]["disagreements"]
        with pytest.raises(ValueError, match="different reviewers"):
            check(corpus, questions, prepared, [folders[0]] * 2)
        from tools.pilot_adjudication import draft, resolve
        with pytest.raises(ValueError, match="finish"):
            draft(corpus, questions, prepared, folders, 1)
        for folder in folders:
            path = folder / "reference-labels.json"
            copy = json.loads(path.read_bytes())
            copy["cases"][0]["relevant"]["e1"] = False
            path.write_text(json.dumps(copy))
        packet, originals = draft(corpus, questions, prepared, folders, 1)
        assert len(packet["conflicts"]) == 1
        completed = deepcopy(packet)
        completed["adjudicator"] = " ALICE "
        with pytest.raises(ValueError, match="distinct"):
            resolve(packet, originals, completed)
        completed["adjudicator"] = "third"
        with pytest.raises(ValueError, match="reason"):
            resolve(packet, originals, completed)
        completed["conflicts"][0].update(relevant=False, reason="Outside scope")
        with pytest.raises(ValueError, match="changed"):
            resolve(packet, originals, dict(completed, conflicts=[]))
        resolved = resolve(packet, originals, completed)
        assert resolved["resolved"] == {"papers": {"paper": False}, "evidence": {"e1": False}}
        assert resolved["original_votes"]["papers"][0]["paper"] is True
        votes[next(iter(votes))] = 1
        (folders[1] / name).write_text(json.dumps(sheet))
        with pytest.raises(ValueError, match="boolean"):
            check(corpus, questions, prepared, folders)
    assert {p.name for p in prepared.iterdir()} == {"freeze.json", "paper-labels.json", "reference-labels.json"}
    freeze = prepared / "freeze.json"
    frozen = json.loads(freeze.read_bytes())
    assert frozen["counts"] == dict(evidence=1, papers=1, questions=1)
    for change in (dict(repeats=2), dict(questions=[dict(question="Changed?", keywords=["median"])])):
        with pytest.raises(ValueError, match="Frozen"):
            accept(tmp_path/"changed", corpus=corpus, freeze=freeze,
                   **{"questions": json.loads(questions.read_bytes()), **change})
    original = corpus.read_bytes()
    corpus.write_bytes(original + b" ")
    with pytest.raises(ValueError, match="Frozen"):
        accept(tmp_path/"changed", corpus=corpus, questions=json.loads(questions.read_bytes()), freeze=freeze)
    corpus.write_bytes(original)
    with monkeypatch.context() as drift:
        drift.setattr(runner, "retrieval_code_hash", lambda: "other version")
        with pytest.raises(ValueError, match="Frozen"):
            accept(tmp_path/"changed", corpus=corpus, questions=json.loads(questions.read_bytes()), freeze=freeze)
    assert not (tmp_path/"changed").exists()
    args.extend(["--freeze", str(freeze)])
    monkeypatch.setattr(sys, "argv", args + ["--output", str(tmp_path/"pending")])
    assert main() == 2
    packet = json.loads((tmp_path/"pending"/"reference-labels.json").read_bytes())
    packet["reviewer"] = "synthetic test"
    packet["cases"][0]["relevant"]["e1"] = True
    labels = tmp_path/"labeled.json"
    labels.write_text(json.dumps(packet))
    papers = json.loads((tmp_path/"pending"/"paper-labels.json").read_bytes())
    papers["reviewer"] = "synthetic test"
    papers["cases"][0]["relevant"]["paper"] = True
    paper_file = tmp_path/"papers.json"
    paper_file.write_text(json.dumps(papers))
    votes = json.loads((tmp_path/"pending"/"blind-review.json").read_bytes())
    for item in votes["items"]:
        item.update(reviewer="synthetic test", reason="test only", verdict="partial")
    vote_file = tmp_path/"votes.json"
    vote_file.write_text(json.dumps(votes))
    args.append("--require-joint-measurement")
    monkeypatch.setattr(sys, "argv", args + ["--output", str(tmp_path/"partial"), "--labels", str(labels)])
    assert main() == 2
    partial = json.loads((tmp_path/"partial"/"acceptance.json").read_bytes())
    assert partial["scientific"] == "measured"
    assert set(partial["measurement"]["blockers"]) == {"paper_labels", "quotation_reviews"}
    monkeypatch.setattr(sys, "argv", args + ["--output", str(tmp_path/"scored"), "--labels", str(labels),
                                            "--paper-labels", str(paper_file), "--review", str(vote_file)])
    assert main() == 0
    saved = json.loads((tmp_path/"scored"/"acceptance.json").read_bytes())
    assert saved["verified_freeze"] == frozen
    assert saved["measurement"]["ready"] is True
    assert saved["related_work"]["macro_recall_at_10"] == 1
    assert saved["support"]["executor"]["mean"] == 0
    assert saved["recall"]["summary"]["baseline"]["mean"] == 1
    assert saved["recall"]["summary"]["executor"]["mean"] == 1


def test_joint_gate_rejects_undefined_support_and_missing_positive_sets():
    from evaluation.joint_acceptance import measurement_status
    rows = [dict(case_id="q", repeat=1, method="baseline", unique=1, strict_support=None, coverage=1),
            dict(case_id="q", repeat=1, method="executor", unique=0, strict_support=None, coverage=None)]
    result = measurement_status(False, dict(pending=0, summary=None, rows=rows),
                                dict(cases=[dict(pending=0)], macro_recall_at_10=None),
                                dict(items=[dict(verdict="unclear")]))
    assert not result["ready"]
    assert set(result["blockers"]) == {"undefined_paired_support", "no_relevant_evidence", "no_relevant_papers"}
    assert [item["reason"] for item in result["missing_support"]] == ["unclear", "empty"]
