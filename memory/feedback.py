"""Read-only guidance for one saved revision. Replays never add observations."""
from contextlib import closing
from fractions import Fraction
import json
import hashlib
import sqlite3
from time import time
from services.research_decision import decide
from services.research_family import family
from pydantic import Field, StrictBool

from schemas.research import Contract
from schemas.research_tasks import ResearchTask, ReplanPreview, ResearchTaskCreate, TaskBudget
from services.research_tasks import ResearchTaskExecutor, source_hash

from memory import hypotheses, paired
from services.novelty_review import gap_report


def assess(plan, records):
    if not plan.binding:
        return "bind", "Save a revision with a fixed dataset and column order before evaluating the prediction."
    checks = [r for r in records if not r.get("replay_of")]
    if not checks:
        return "run", "Confirm the sample pairing and run the planned comparison."
    latest = checks[0]
    if any(r.get("replay_of") == latest["id"] and
           (not r.get("reproduced") or r.get("live_data_changed")) for r in records):
        return "inspect", "An archived replay failed or the observations changed. Check the inputs and run a fresh comparison."
    if not latest.get("reproduced"):
        return "inspect", "The latest calculation did not reproduce. Inspect its diagnostics before drawing conclusions."
    if latest["status"] == "unresolved":
        return "collect", "Resolve missing pairs. Bind corrected observations in a new revision."
    outcomes = set()
    for check in checks:
        if not check.get("reproduced") or check["status"] == "unresolved":
            continue
        if (check.get("registered_binding") != plan.binding.model_dump()
                or check.get("registered_template") != plan.template
                or check.get("dataset_sha256") != plan.binding.dataset_id
                or check.get("direction") != plan.direction or check.get("margin") != plan.margin):
            return "inspect", "A recorded check does not match this plan. Review the archived inputs."
        try:
            gain = Fraction(check["gain"])
        except (KeyError, ValueError, TypeError, ZeroDivisionError):
            return "inspect", "The improvement cannot be verified. Inspect the saved report."
        status = "met" if gain >= Fraction(str(plan.margin)) else "not_met"
        if check["status"] != status:
            return "inspect", "The recorded verdict conflicts with the improvement. Review the saved report."
        outcomes.add(gain)
    if len(outcomes) != 1:
        return "inspect", "Results disagree for fixed inputs. Resolve the discrepancy before proceeding."
    if latest["status"] == "met":
        return "replicate", "Threshold met on these observations. Test the same prediction on independent data."
    return "revise", "Threshold missed. Check assumptions and contrary evidence before revising or dropping the prediction."


def review_key(run_id, revision, action):
    return hashlib.sha256(json.dumps(["paired-followup-v1", run_id, revision, action]).encode()).hexdigest()


def checkpoint_decision(db, task):
    """Preview recovery without claiming a lease or charging the reservation."""
    advice = decide(task)
    if task.status != "running":
        return advice
    row = db.execute("SELECT lease, reserved FROM tasks WHERE run_id=? AND id=? AND owner IS NOT NULL",
                     (task.run_id, task.id)).fetchone()
    if not row or row[0] is None or row[0] > time():
        return advice
    seconds = max(0, advice.remaining_seconds - row[1])
    exhausted = not advice.remaining_steps or not seconds
    reason = ("The step lease expired. Its attempt counts and recovery charges the reserved time. "
              "Completed checkpoints are preserved. ")
    if exhausted:
        reason += "Increase task limits before selecting Run next step to retry."
    else:
        reason += "Refresh the task, then select Run next step to retry the unfinished checkpoint once."
    return advice.model_copy(update=dict(action="increase_budget" if exhausted else "review",
                                         reason=reason, remaining_seconds=seconds))


def linked_review(store, run_id, revision, action, snapshot):
    path = store.root / "research_tasks.sqlite3"
    if not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='replans'").fetchone():
            return None
        row = db.execute("SELECT t.data FROM replans r JOIN tasks t ON r.task_id=t.id "
                         "WHERE r.token=? AND t.run_id=?", (review_key(run_id, revision, action), run_id)).fetchone()
        if not row:
            return None
        task = ResearchTask.model_validate_json(row[0])
        # Descendant checkpoints consume the same limits without rewriting this row.
        family(db, task)
        decision = checkpoint_decision(db, task)
    run = store.load(run_id)
    if task.source_sha256 != snapshot or task.status == "stale" or source_hash(run) != snapshot:
        return dict(task_id=task.id, status="stale", action="refresh_sources", reason="Sources changed.",
                    remaining_steps=0, stop_reason=None, questions=[], gaps=[])
    evidence = {e.id: e for paper in run.papers for e in paper.evidence}
    checks = {s.question_id: s.result for s in task.steps
              if s.tool == "inspect_sources" and s.status == "completed" and s.result}
    questions = []
    for q in task.subquestions:
        check = checks.get(q.id)
        refs = [dict(id=e.id, source_id=e.source_id, page=e.page, quote=e.quote)
                for eid in check.evidence_ids if eid in check.bindings and (e := evidence.get(eid))] if check else []
        questions.append(dict(question=q.question, checked=check is not None, references=refs))
    return dict(task_id=task.id, status=task.status, action=decision.action, reason=decision.reason,
                remaining_steps=decision.remaining_steps, stop_reason=task.stop_reason,
                questions=questions, gaps=decision.gaps)


def feedback(store, run_id, revision):
    store.load(run_id)
    with closing(paired.database(store)) as db:
        row = db.execute("SELECT payload FROM versions WHERE run_id=? AND revision=?", (run_id, revision)).fetchone()
        if not row:
            raise ValueError("Unknown project revision.")
        saved = json.loads(row[0])
        records = [json.loads(raw) for raw, in db.execute(
            "SELECT payload FROM paired_checks WHERE run_id=? AND revision=? ORDER BY rowid DESC",
            (run_id, revision))]
    plan = hypotheses.Plan.model_validate(saved["plan"])
    latest = next((r for r in records if not r.get("replay_of")), None)
    result = dict(run_id=run_id, revision=revision, check_id=latest["id"] if latest else None,
                  references=[], scientific_validation="not_assessed")
    report = gap_report(store, run_id, plan.proposal)
    if report["snapshot"] != plan.snapshot:
        return dict(result, action="refresh", reason="Sources changed. Repeat the comparison against current papers.")
    for field, gap in report["gaps"].items():
        if gap["status"] in ("counterexample", "conflict"):
            for ref in gap["references"]:
                result["references"].append(dict(field=field, **ref))
    if result["references"]:
        return dict(result, action="review", reason="Review contrary evidence before interpreting the measurements.")
    try:
        current = hypotheses.validate_comparison(store, run_id, plan, report=report)
    except ValueError:
        return dict(result, action="refresh", reason="Recheck the source comparison and observation binding.")
    if current["review"] != saved["review"] or current["passage"] != saved["passage"]:
        return dict(result, action="refresh", reason="The reviewed comparison changed. Save a fresh revision.")
    action, reason = assess(plan, records)
    result.update(action=action, reason=reason)
    if action in ("replicate", "revise"):
        focus = "replication datasets and evaluation protocols" if action == "replicate" else "limitations and failure cases"
        questions = [f"{plan.proposal.method}: {focus} for {plan.metric}",
                     f"{plan.comparator}: assumptions and comparison under {plan.conditions}"]
        proposal = dict(questions=questions, source_sha256=plan.snapshot,
                        budget=TaskBudget(max_steps=4, max_seconds=30, max_evidence=6).model_dump())
        token = hashlib.sha256(json.dumps([result, proposal], sort_keys=True).encode()).hexdigest()
        result["followup"] = dict(proposal, token=token)
        result["linked_review"] = linked_review(store, run_id, revision, action, plan.snapshot)
    return result


class Confirmation(Contract):
    token: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved: StrictBool
    max_steps: int = Field(default=4, ge=1, le=4, strict=True)


def follow_up(store, run_id, revision, confirmation):
    if not confirmation.approved:
        raise ValueError("Explicit confirmation required.")
    current = feedback(store, run_id, revision)
    offer = current.get("followup")
    if not offer or offer["token"] != confirmation.token:
        raise ValueError("Feedback changed. Reload checks and review the new guidance.")
    action = current["action"]
    # The consent token tracks the current check. The task key survives repeated checks.
    key = review_key(run_id, revision, action)
    title = f"Plan #{revision} · {action} · local evidence review"
    preview = ReplanPreview(token=key, source_sha256=offer["source_sha256"],
                            questions=offer["questions"], unresolved=[],
                            reason=f"{title} · original check {current['check_id']}")
    budget = TaskBudget(**(offer["budget"] | {"max_steps": confirmation.max_steps}))
    request = ResearchTaskCreate(question=title, subquestions=preview.questions, budget=budget)
    return ResearchTaskExecutor(store).create(run_id, request, preview=preview)
