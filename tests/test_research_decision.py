from uuid import uuid4
import pytest
from schemas.research import ResearchRun
from schemas.research_tasks import ResearchTaskCreate, TaskBudget
from services.research_store import ResearchStore
from services.research_tasks import ResearchTaskExecutor
from services.research_decision import decide


def plan(tmp_path, **kwargs):
    store = ResearchStore(tmp_path)
    run = ResearchRun(id=uuid4().hex, topic="coverage", plan=[])
    store.save(run)
    ex = ResearchTaskExecutor(store)
    return ex, ex.create(run.id, ResearchTaskCreate(question="coverage limits", **kwargs))


def test_replay_and_duplicate_submission(tmp_path):
    ex, task = plan(tmp_path)
    ids = task.run_id, task.id
    d = decide(task)
    assert d.action == "run_step" and d.step_id == task.steps[0].id
    assert decide(ResearchTaskExecutor(ex.store).snapshot(*ids)) == d
    after = ex.next(*ids, expected_step_id=d.step_id)
    with pytest.raises(ValueError):
        ex.next(*ids, expected_step_id=d.step_id)
    assert ex.snapshot(*ids) == after
    assert decide(after).step_id == task.steps[1].id
    last = ex.next(*ids)
    for _ in task.steps[2:]:
        assert decide(last).action == "run_step"
        last = ex.next(*ids, expected_step_id=decide(last).step_id)
    assert decide(last).action == "suggest_search"
    assert decide(last).queries and decide(last).gaps
    assert ex.snapshot(*ids) == last


def test_limits_cancel_and_stale(tmp_path):
    ex, task = plan(tmp_path, budget=TaskBudget(max_steps=0))
    assert decide(task).action == "increase_budget"
    assert decide(ex.cancel(task.run_id, task.id)).action == "cancelled"
    task.status = "stale"
    assert decide(task).action == "refresh_sources"


def test_no_further_unverified_synthesis(tmp_path):
    ex, task = plan(tmp_path, mode="research")
    for _ in range(2):
        task = ex.next(task.run_id, task.id)
    assert decide(task).action == "suggest_search"
    with pytest.raises(ValueError):
        ex.next(task.run_id, task.id, expected_step_id=task.steps[2].id)


def test_siblings_share_limits_without_double_charging(tmp_path):
    ex, root = plan(tmp_path, budget=TaskBudget(max_steps=2))
    def child():
        return ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id))
    a = child()
    ex.next(root.run_id, a.id)
    b = child()
    assert b.budget.max_steps == 2
    assert decide(b).remaining_steps == 1
    ex.next(root.run_id, b.id)
    assert ex.next(root.run_id, root.id).status == "budget_exhausted"
    assert decide(ex.snapshot(root.run_id, a.id)).remaining_steps == 0
    ex.increase_budget(root.run_id, b.id, TaskBudget(max_steps=3))
    resumed = ex.next(root.run_id, root.id)
    assert resumed.usage.steps == 1
    assert decide(resumed).remaining_steps == 0


def test_two_empty_rounds_pause_guidance(tmp_path):
    ex, root = plan(tmp_path, subquestions=["coverage"])
    def finish(t):
        for _ in t.steps:
            t = ex.next(t.run_id, t.id)
        return t
    first = finish(root)
    assert decide(first).action == "suggest_search"
    second = finish(ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id)))
    assert second.no_progress_rounds == 2
    assert decide(second).action == "review"
    third = ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=second.id))
    assert decide(third).action == "review"
    assert decide(ex.snapshot(root.run_id, root.id)).action == "suggest_search"


def test_active_sibling_reservation_blocks_parallel_work(tmp_path):
    ex, root = plan(tmp_path)
    child = ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id))
    original = ex._compute
    def compute(*args):
        with pytest.raises(ValueError, match="another plan"):
            ResearchTaskExecutor(ex.store).next(root.run_id, child.id)
        return original(*args)
    ex._compute = compute
    assert ex.next(root.run_id, root.id).status == "paused"
    assert ex.snapshot(root.run_id, child.id).usage.steps == 0


def test_expired_sibling_lease_charged_once(tmp_path):
    ex, root = plan(tmp_path, budget=TaskBudget(max_seconds=2))
    now = [100.]
    ex.clock = lambda: now[0]
    ex.lease_seconds = 2
    child = ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id))
    def crash(*args):
        raise KeyboardInterrupt()
    ex._compute = crash
    with pytest.raises(KeyboardInterrupt):
        ex.next(root.run_id, root.id)
    now[0] += 3
    assert ex.next(root.run_id, child.id).status == "budget_exhausted"
    assert ex.next(root.run_id, root.id).total_usage.seconds == 2
    assert ex.snapshot(root.run_id, child.id).total_usage.seconds == 2


def test_distinct_verified_ids_reset_stall_counter(tmp_path):
    from schemas.research_tasks import TaskResult
    ex, root = plan(tmp_path, subquestions=["coverage"])
    for n, eid in enumerate(["a", "a", "a", "b"]):
        if n:
            root = ex.create(root.run_id, ResearchTaskCreate(question="coverage", parent_task_id=root.id))
        ex._compute = lambda *args: TaskResult(evidence_ids=[eid], summary="fixture")
        for _ in root.steps:
            root = ex.next(root.run_id, root.id)
        assert root.no_progress_rounds == [0, 1, 2, 0][n]
    assert root.total_usage.evidence == 4
    assert root.usage.evidence == 1
