"""Derive family limits and progress inside the executor's SQLite transaction."""
from schemas.research_tasks import ResearchTask, TaskUsage


def family(db, task, plans=None):
    members = {t.id: t for t in (plans if plans is not None else (
        ResearchTask.model_validate_json(row[0])
        for row in db.execute("SELECT data FROM tasks WHERE run_id=?", (task.run_id,))
    ))}
    members[task.id] = task

    def lineage(t):
        chain = [t]
        while t.parent_task_id:
            if len(chain) >= len(members) or t.parent_task_id not in members:
                raise ValueError("Invalid research plan ancestry")
            t = members[t.parent_task_id]
            chain.append(t)
        return chain

    path = lineage(task)
    root = path[-1]
    related = [t for t in members.values() if lineage(t)[-1].id == root.id]
    task.budget = root.budget.model_copy()
    others = [t.usage for t in related if t.id != task.id]
    task.other_usage = TaskUsage(steps=sum(u.steps for u in others),
                                 seconds=sum(u.seconds for u in others),
                                 evidence=sum(u.evidence for u in others))
    seen = set()
    rounds = 0
    for plan in reversed(path):
        if plan.source_sha256 != task.source_sha256:
            rounds = 0
            seen.clear()
            continue
        checks = [s for s in plan.steps if s.tool == "inspect_sources"]
        if not checks or not all(s.status == "completed" and s.result for s in checks):
            continue
        ids = {eid for s in checks for eid in s.result.evidence_ids}
        rounds = 0 if ids - seen else rounds + 1
        seen.update(ids)
    task.no_progress_rounds = rounds
    return related
