"""Offline replays of the handoff between registered checks and evidence tasks."""
import json

import pytest

from memory import feedback, hypotheses, paired
from services.experiments import import_experiment
from services.novelty_review import Annotation, Proposal, review, save_annotation
from services.research_store import ResearchStore
from test_research_investigation import corpus


def registered_check(tmp_path, margin=2, missing=False):
    store = ResearchStore(tmp_path)
    run = corpus()
    store.save(run)
    rid = run.id
    proposal = Proposal(method="conformal prediction")
    report = review(run, proposal)
    paper = report["papers"][0]
    source = dict(proposal=proposal, snapshot=report["snapshot"], source_id=paper["source_id"],
                  evidence_id=paper["fields"]["method"]["id"])
    save_annotation(store, rid, Annotation(**source, field="method", verdict="difference", note="Different loss"))
    data = dict(title="trial", columns=[dict(name=k, unit="ms") for k in ("new", "old")],
                rows=[dict(sample_id=str(i), values=dict(new=n, old=5))
                      for i, n in enumerate([2, 4, None if missing else 3])])
    ds = import_experiment(store, rid, json.dumps(data).encode()).experiments[-1]
    binding = hypotheses.ObservationBinding(dataset_id=ds.id, proposed="new", baseline="old")
    plan = hypotheses.Plan(**source, binding=binding, comparator="standard", dataset="trial",
                           conditions="same split", metric="time in ms", direction="lower",
                           margin=margin, reason="initial")
    hypotheses.save(store, rid, plan)
    paired.execute(store, rid, 1, paired.Pairing(**binding.model_dump(), confirmed=True))
    return store, rid


def test_missing_pairs_require_new_observations(tmp_path):
    store, rid = registered_check(tmp_path, missing=True)
    advice = feedback.feedback(store, rid, 1)
    assert advice["action"] == "collect" and "followup" not in advice
    assert not (store.root / "research_tasks.sqlite3").exists()


@pytest.mark.parametrize(("margin", "action"), [(2, "replicate"), (3, "revise")])
def test_resume_then_manual_stop(tmp_path, margin, action):
    store, rid = registered_check(tmp_path, margin)
    advice = feedback.feedback(store, rid, 1)
    assert advice["action"] == action
    consent = feedback.Confirmation(token=advice["followup"]["token"], approved=True, max_steps=1)
    task = feedback.follow_up(store, rid, 1, consent)
    executor = feedback.ResearchTaskExecutor(store)
    first = executor.next(rid, task.id)
    assert executor.next(rid, task.id).status == "budget_exhausted"
    executor = feedback.ResearchTaskExecutor(store)
    executor.increase_budget(rid, task.id, task.budget.model_copy(update={"max_steps": 4}))
    assert feedback.feedback(store, rid, 1)["linked_review"]["action"] == "run_step"
    resumed = executor.next(rid, task.id, expected_step_id=first.steps[1].id)
    assert resumed.steps[0] == first.steps[0]
    assert resumed.usage.steps == 2 and resumed.steps[1].status == "completed"
    with pytest.raises(ValueError, match="Suggested step changed"):
        executor.next(rid, task.id, expected_step_id=first.steps[1].id)
    child = executor.create(rid, feedback.ResearchTaskCreate(
        question="conformal prediction", parent_task_id=task.id, subquestions=["conformal prediction"]))
    executor.next(rid, child.id)
    linked = feedback.feedback(store, rid, 1)["linked_review"]
    assert linked["remaining_steps"] == 1
    executor.next(rid, child.id)
    linked = feedback.feedback(store, rid, 1)["linked_review"]
    assert linked["remaining_steps"] == 0 and linked["action"] == "increase_budget"
    executor.cancel(rid, task.id)
    stopped = feedback.follow_up(store, rid, 1, consent)
    assert stopped.id == task.id and stopped.status == "cancelled"
    assert feedback.feedback(store, rid, 1)["linked_review"]["action"] == "cancelled"
    assert executor.next(rid, task.id).usage.steps == 2
    assert len(paired.history(store, rid, 1)) == 1


@pytest.mark.parametrize("limit", [2, 4])
def test_expired_review_requires_manual_retry(tmp_path, monkeypatch, limit):
    from backend.app.api.research_tasks import task_decision
    from workflow.evidence_workflow import EvidenceWorkflow

    store, rid = registered_check(tmp_path)
    flow = EvidenceWorkflow(store=store)
    token = feedback.feedback(store, rid, 1)["followup"]["token"]
    task = feedback.follow_up(store, rid, 1, feedback.Confirmation(token=token, approved=True, max_steps=limit))
    now = [100.0]
    def clock():
        return now[0]

    monkeypatch.setattr(feedback, "time", clock)
    executor = feedback.ResearchTaskExecutor(store, clock=clock, lease_seconds=2)
    first = executor.next(rid, task.id)

    def interrupt(*args):
        raise KeyboardInterrupt()

    executor._compute = interrupt
    with pytest.raises(KeyboardInterrupt):
        executor.next(rid, task.id)
    before = executor.snapshot(rid, task.id)
    assert task_decision(rid, task.id, flow).action == "wait"
    assert feedback.feedback(store, rid, 1)["linked_review"]["action"] == "wait"
    now[0] += 2
    advice = task_decision(rid, task.id, flow)
    linked = feedback.feedback(store, rid, 1)["linked_review"]
    assert linked["action"] == advice.action == ("increase_budget" if limit == 2 else "review")
    assert "lease expired" in linked["reason"] == advice.reason
    assert advice.remaining_seconds == 28 and advice.step_id is None
    assert executor.snapshot(rid, task.id) == before
    restarted = feedback.ResearchTaskExecutor(store, clock=clock, lease_seconds=2)
    if limit == 2:
        restarted.increase_budget(rid, task.id, task.budget.model_copy(update={"max_steps": 4}))
    recovered = restarted.next(rid, task.id)
    assert recovered.steps[0] == first.steps[0]
    assert recovered.steps[1].attempts == 2 and recovered.steps[1].status == "completed"
    assert recovered.usage.steps == 3 and recovered.usage.seconds == 2
    assert task_decision(rid, task.id, flow).action == "run_step"


def test_two_windows_and_late_worker(tmp_path):
    from backend.app.api.research_tasks import CheckpointExecutor

    store, rid = registered_check(tmp_path)
    token = feedback.feedback(store, rid, 1)["followup"]["token"]
    task = feedback.follow_up(store, rid, 1, feedback.Confirmation(token=token, approved=True))
    now = [100.0]

    def window(checkpoint):
        return CheckpointExecutor(store, checkpoint, clock=lambda: now[0], lease_seconds=2)

    original = window("ready:0")
    saved = []

    def delayed_failure(*args):
        # Interleave requests after commit of the first lease, before its result.
        with pytest.raises(ValueError, match="Checkpoint changed"):
            window("ready:0").next(rid, task.id)
        assert window("running:1").next(rid, task.id).usage.steps == 1
        now[0] += 3
        saved.append(window("running:1").next(rid, task.id))
        raise RuntimeError("late failure")

    original._compute = delayed_failure
    final = original.next(rid, task.id)
    assert final == saved[0]
    assert final.usage.steps == 2 and final.usage.seconds == 2
    assert final.steps[0].status == "completed" and final.steps[0].attempts == 2
    assert final.steps[1].attempts == 0
    with pytest.raises(ValueError, match="Checkpoint changed"):
        window("running:1").next(rid, task.id)
    assert original.snapshot(rid, task.id) == final
    assert window("paused:2").next(rid, task.id).steps[1].status == "completed"


def test_shared_usage_conflicts_are_scoped_to_related_tasks(tmp_path):
    from backend.app.api.research_tasks import CheckpointExecutor
    from services.sqlite_store import ConflictError

    store, rid = registered_check(tmp_path)
    token = feedback.feedback(store, rid, 1)["followup"]["token"]
    parent = feedback.follow_up(store, rid, 1, feedback.Confirmation(token=token, approved=True))
    executor = feedback.ResearchTaskExecutor(store)
    child = executor.create(rid, feedback.ResearchTaskCreate(question="coverage", parent_task_id=parent.id))
    independent = executor.create(rid, feedback.ResearchTaskCreate(question="coverage", budget=parent.budget))
    executor.next(rid, child.id)
    before = executor.snapshot(rid, parent.id)
    usage = before.other_usage
    assert before.usage.steps == 0 and usage.steps == 1

    def guarded(suffix):
        return CheckpointExecutor(store, "ready:0/4:30:6/" + suffix)

    for suffix in ("0:0:0", f"1:{usage.seconds + 1}:{usage.evidence}",
                   f"1:{usage.seconds}:{usage.evidence + 1}", "invalid"):
        with pytest.raises(ConflictError, match="Shared usage changed"):
            guarded(suffix).next(rid, parent.id)
    with pytest.raises(ConflictError):
        guarded("0:0:0").cancel(rid, parent.id)
    with pytest.raises(ConflictError):
        guarded("0:0:0").increase_budget(rid, parent.id, parent.budget.model_copy(update={"max_steps": 5}))
    assert executor.snapshot(rid, parent.id) == before
    assert guarded("0:0:0").next(rid, independent.id).usage.steps == 1
    updated = guarded(f"1:{usage.seconds}:{usage.evidence}").next(rid, parent.id)
    assert updated.total_usage.steps == 2


def test_budget_change_during_execution_preserves_checkpoint(tmp_path):
    from backend.app.api.research_tasks import CheckpointExecutor
    from services.sqlite_store import ConflictError

    store, rid = registered_check(tmp_path)
    token = feedback.feedback(store, rid, 1)["followup"]["token"]
    parent = feedback.follow_up(store, rid, 1, feedback.Confirmation(token=token, approved=True))
    worker = CheckpointExecutor(store, "ready:0/4:30:6/0:0:0")
    child = feedback.ResearchTaskExecutor(store).create(
        rid, feedback.ResearchTaskCreate(question="coverage", parent_task_id=parent.id))
    compute = worker._compute

    def increase_then_finish(*args):
        other = CheckpointExecutor(store, "ready:0/4:30:6/1:0:0")
        other.increase_budget(rid, child.id, parent.budget.model_copy(update={"max_seconds": 45}))
        return compute(*args)

    worker._compute = increase_then_finish
    saved = worker.next(rid, parent.id)
    assert saved.status == "paused" and saved.steps[0].status == "completed"
    assert saved.budget.max_seconds == 45 and saved.usage.steps == 1
    assert saved.steps[1].attempts == 0
    with pytest.raises(ConflictError):
        CheckpointExecutor(store, "paused:1/4:30:6/0:0:0").next(rid, parent.id)
    resumed = CheckpointExecutor(store, "paused:1/4:45:6/0:0:0").next(rid, parent.id)
    assert resumed.steps[0] == saved.steps[0] and resumed.usage.steps == 2
