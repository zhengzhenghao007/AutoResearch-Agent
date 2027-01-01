"""Offline P10 acceptance: decision policy, local prior work, replay and paired Recall@6."""
import argparse
import hashlib
import json
from pathlib import Path

from evaluation import evaluate_novelty
from evaluation.research_quality import blind, score, summarize
from schemas.experiment_run import ExperimentSpec
from schemas.research import ResearchRun
from schemas.research_tasks import ResearchTask
from services import experiment_runner as runner
from services.experiment_jobs import Submission
from services.novelty_review import Proposal, review
from services.research_decision import decide
from services.research_tasks import source_hash


def reference_labels(run, cases):
    # Include missed evidence too. The union of retrieved quotes is not a recall denominator.
    evidence = {e.id: e.model_dump() for p in run.papers for e in p.evidence}
    if not evidence or len(evidence) != sum(len(p.evidence) for p in run.papers):
        raise ValueError("Expected unique saved evidence IDs.")
    return dict(snapshot=source_hash(run), reviewer=None, evidence=evidence,
                cases=[dict(case=case, relevant=dict.fromkeys(evidence)) for case in cases])


def evaluate_recall(report, template, labels, judgments=None):
    gold = {}
    pending = 0
    if [item["case"] for item in template["cases"]] != report["cases"]:
        raise ValueError("Report questions do not match the reference packet.")
    if not isinstance(labels, dict) or not isinstance(labels.get("cases"), list):
        raise ValueError("Invalid reference labels.")
    reviewer = labels.get("reviewer")
    if reviewer is not None and (not isinstance(reviewer, str) or not reviewer.strip()):
        raise ValueError("Invalid reviewer.")
    expected = dict(template, reviewer=reviewer, cases=[])
    for row, original in zip(labels["cases"], template["cases"], strict=True):
        votes = row.get("relevant") if isinstance(row, dict) else None
        if not isinstance(votes, dict) or votes.keys() != original["relevant"].keys():
            raise ValueError("Reference evidence set differs.")
        if any(v is not None and type(v) is not bool for v in votes.values()):
            raise ValueError("Use true, false or null for each relevance judgment.")
        if any(v is not None for v in votes.values()) and not (isinstance(reviewer, str) and reviewer.strip()):
            raise ValueError("Provide a reviewer for relevance labels.")
        expected["cases"].append(dict(original, relevant=votes))
        pending += sum(v is None for v in votes.values())
        gold[original["case"]["id"]] = [k for k, v in votes.items() if v]
    if runner.digest(expected) != runner.digest(labels):
        raise ValueError("Labels do not match the source snapshot and questions.")
    rows = score(report, blind(report) if judgments is None else judgments, None if pending else gold)
    summary = summarize(rows)["recall_at_6"] if not pending and any(gold.values()) else None
    return dict(pending=pending, summary=summary, rows=rows,
                no_targets=[] if pending else [k for k, ids in gold.items() if not ids])


def measurement_status(demo, recall, papers, reviews):
    """Track missing annotations separately from quality or superiority claims."""
    pending = dict(evidence=recall["pending"], papers=sum(c["pending"] for c in papers["cases"]),
                   quotations=sum(item["verdict"] is None for item in reviews["items"]))
    blockers = ["demo_corpus"] if demo else []
    if pending["evidence"]:
        blockers.append("evidence_labels")
    elif recall["summary"] is None:
        blockers.append("no_relevant_evidence")
    if pending["papers"]:
        blockers.append("paper_labels")
    elif papers["macro_recall_at_10"] is None:
        blockers.append("no_relevant_papers")
    if pending["quotations"]:
        blockers.append("quotation_reviews")
    missing = []
    for row in recall["rows"]:
        if row["strict_support"] is None or row["coverage"] != 1:
            reason = "empty" if not row["unique"] else "unreviewed" if row["coverage"] != 1 else "unclear"
            missing.append(dict(case_id=row["case_id"], repeat=row["repeat"],
                                method=row["method"], reason=reason))
    if not pending["quotations"] and missing:
        blockers.append("undefined_paired_support")
    return dict(ready=not blockers, pending=pending, blockers=blockers, missing_support=missing)


def _trace(report, run):
    snapshot = source_hash(run)
    checks, trials = {}, []
    cases = {case["id"]:case for case in report["cases"]}
    for trial in report["trials"]:
        case_id = trial["case_id"]
        task = ResearchTask.model_validate(trial["executor"]["task"])
        final = decide(task)
        steps = [e.message for e in task.events if e.type == "decision"]
        if (task.run_id != run.id or task.source_sha256 != snapshot or task.question != cases[case_id]["question"]
                or not steps or len(steps) != task.usage.steps or final.action not in ("review", "suggest_search")):
            raise ValueError(f"Decision binding failed for {case_id}")
        if case_id not in checks:
            related = review(run, Proposal(problem=task.question))
            if related["snapshot"] != snapshot or related["novelty"] != "unverified" or not related["searched"]:
                raise ValueError(f"Prior-work screening unavailable for {case_id}")
            checks[case_id] = dict(status=related["status"], papers=related["papers"],
                                  searched=related["searched"], excluded=related["excluded"])
        trials.append(dict(case_id=case_id, repeat=trial["repeat"], task_id=task.id,
                           steps=len(steps), decisions=steps, action=final.action, reason=final.reason,
                           gaps=final.gaps, novelty="unverified", related=len(checks[case_id]["papers"]),
                           baseline_count=len(trial["baseline"]["selected"]),
                           executor_count=len(trial["executor"]["selected"])))
    return checks, trials


def accept(folder, *, corpus=None, questions=None, labels=None, repeats=1, paper_labels=None, judgments=None,
           prepare_only=False, freeze=None):
    if (prepare_only or freeze is not None) and corpus is None:
        raise ValueError("Preparation and freeze checks require an independent corpus.")
    if prepare_only and any(x is not None for x in (labels, paper_labels, judgments, freeze)):
        raise ValueError("Preparation only creates blank labels.")
    spec = ExperimentSpec(repeats=repeats)
    demo = ResearchRun.model_validate_json(runner.CORPUS.read_bytes())
    run, cases, project = demo, runner.CASES, None
    if corpus is not None:
        raw = Path(corpus).read_bytes()
        run = ResearchRun.model_validate_json(raw)
        public = {p.document.source.sha256 for p in demo.papers}
        if any(p.document.source.sha256 in public for p in run.papers):
            raise ValueError("Holdout papers overlap the public demo.")
        submission = Submission(questions=questions)
        if not submission.questions:
            raise ValueError("Independent corpus requires questions.")
        cases = [q.case(f"project_{i}") for i, q in enumerate(submission.questions, 1)]
        run = ResearchRun(id=run.id, topic="Project snapshot", plan=[], papers=run.papers,
                          review=run.review, generated_claims=run.generated_claims, artifacts=run.artifacts)
        project = (run, cases)
    elif questions is not None:
        raise ValueError("Provide an independent corpus with questions.")
    proposals = {case["id"]: Proposal(problem=case["question"]) for case in cases}
    paper_template = evaluate_novelty.packet(run, proposals)
    template = reference_labels(run, cases)
    manifest = None
    if project and (prepare_only or freeze is not None):
        manifest = dict(version=1, corpus=hashlib.sha256(raw).hexdigest(),
                        questions=runner.digest(cases), config=spec.model_dump(),
                        retrieval_code=runner.retrieval_code_hash(),
                        evaluation_code=runner.digest({p.name: runner.text_sha256(p)
                                                       for p in Path(__file__).parent.glob("*.py")}),
                        counts=dict(papers=len(run.papers), questions=len(cases),
                                    evidence=len(template["evidence"])))
        if freeze is not None and runner.digest(json.loads(Path(freeze).read_bytes())) != runner.digest(manifest):
            raise ValueError("Frozen inputs or code changed. Check the corpus, questions, config and versions.")
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("Use an empty output directory to preserve prior acceptance records.")
    if prepare_only:
        for name, value in (("reference-labels", template), ("paper-labels", paper_template), ("freeze", manifest)):
            with (folder / f"{name}.json").open("x", encoding="utf8") as out:
                json.dump(value, out, indent=2, ensure_ascii=False, allow_nan=False)
        return manifest
    paper_scores = evaluate_novelty.evaluate(run, paper_template if paper_labels is None else paper_labels, proposals)
    first = runner.execute(folder, spec, project=project)
    if first["status"] != "completed":
        raise ValueError(f"Experiment {first['attempt_id']} ended with {first['status']}. Inspect manifest.json.")
    second = runner.replay(folder, first["attempt_id"], project=project)
    if second["status"] != "reproduced":
        raise ValueError(f"Replay {second['attempt_id']} ended with {second['status']}.")
    reports = []
    for attempt in (first, second):
        raw = (folder / attempt["attempt_id"] / "results.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != attempt["raw_sha256"]:
            raise ValueError("Experiment results changed.")
        reports.append(json.loads(raw))
    report, replay = reports
    checks, trials = _trace(report, run)
    replay_checks, replay_trials = _trace(replay, run)
    if not project and (checks["absent_topic"]["status"] != "no_match" or
                        any(not checks[c]["papers"] for c in ("missing_inputs", "perturbed_inputs", "sparse_regions"))):
        raise ValueError("Public prior-work controls failed.")
    if checks != replay_checks or blind(report) != blind(replay):
        raise ValueError("Prior work or blind evidence changed on replay.")
    for row, other in zip(trials, replay_trials, strict=True):
        if {k:v for k,v in row.items() if k != "task_id"} != {k:v for k,v in other.items() if k != "task_id"}:
            raise ValueError("Decision trace changed on replay.")
        row["replay_task_id"] = other["task_id"]
    for item in paper_scores["cases"]:
        if item["ranked"] != [p["source_id"] for p in checks[item["id"]]["papers"]]:
            raise ValueError("Prior-work label rankings differ from the decision trace.")
    recall = evaluate_recall(report, template, template if labels is None else labels, judgments)
    quality = summarize(recall["rows"])
    result = dict(engineering="passed", related_work=paper_scores, support=quality["strict_support"],
                  review_coverage=quality["coverage"], scientific="demo_only" if not project else
                  ("pending_labels" if recall["pending"] else "no_targets" if not recall["summary"] else "measured"),
                  run_id=run.id, snapshot=template["snapshot"], original=first["attempt_id"],
                  replay=second["attempt_id"], evidence_limit=6, trials=trials, prior_work=checks,
                  recall=recall, labels_hash=runner.digest(labels) if labels is not None else None)
    result["measurement"] = measurement_status(project is None, recall, paper_scores,
                                               blind(report) if judgments is None else judgments)
    if freeze is not None:
        result["verified_freeze"] = manifest
    result["submitted_hashes"] = {}
    for name, data in (("labels", labels), ("paper-labels", paper_labels), ("review", judgments)):
        if data is not None:
            result["submitted_hashes"][name] = runner.digest(data)
            (folder / f"submitted-{name}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    for name, value in (("reference-labels", template), ("paper-labels", paper_template),
                        ("blind-review", blind(report)), ("acceptance", result)):
        (folder / f"{name}.json").write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--corpus", type=Path)
    parser.add_argument("--questions", type=Path)
    parser.add_argument("--labels", type=Path, help="Complete question-by-evidence judgments for Recall@6")
    parser.add_argument("--paper-labels", type=Path, help="Paper relevance judgments for Recall@10")
    parser.add_argument("--review", type=Path, help="P6 blind review of selected quotations")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--require-measurement", action="store_true", help="Require evidence Recall@6")
    parser.add_argument("--require-joint-measurement", action="store_true",
                        help="Also require paper Recall@10 and complete paired support scores")
    parser.add_argument("--prepare-only", action="store_true", help="Freeze inputs and create unranked label sheets")
    parser.add_argument("--freeze", type=Path, help="Check a prepared freeze.json before running retrieval")
    args = parser.parse_args()
    if args.prepare_only and (args.require_measurement or args.require_joint_measurement):
        parser.error("Preparation cannot measure results.")
    try:
        result = accept(args.output, prepare_only=args.prepare_only, freeze=args.freeze, corpus=args.corpus, repeats=args.repeats,
                        questions=json.loads(args.questions.read_bytes()) if args.questions else None,
                        paper_labels=json.loads(args.paper_labels.read_bytes()) if args.paper_labels else None,
                        judgments=json.loads(args.review.read_bytes()) if args.review else None,
                        labels=json.loads(args.labels.read_bytes()) if args.labels else None)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Acceptance failed: {exc}\n")
    if args.prepare_only:
        print(json.dumps(dict(prepared=True, counts=result["counts"], freeze_digest=runner.digest(result))))
        return 0
    print(json.dumps(dict(engineering=result["engineering"], scientific=result["scientific"],
                          trials=len(result["trials"]), pending=result["recall"]["pending"],
                          joint_ready=result["measurement"]["ready"], blockers=result["measurement"]["blockers"],
                          pending_by_type=result["measurement"]["pending"], recall_at_6=result["recall"]["summary"],
                          paper_recall_at_10=result["related_work"]["macro_recall_at_10"],
                          paired_support_delta=result["support"]["paired_delta"]["mean"]), indent=2))
    if args.require_joint_measurement and not result["measurement"]["ready"]:
        return 2
    return 2 if args.require_measurement and result["scientific"] != "measured" else 0


if __name__ == "__main__":
    raise SystemExit(main())
