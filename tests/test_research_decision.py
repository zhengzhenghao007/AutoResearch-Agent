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
