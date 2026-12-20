"""Deterministic offline policy. No tool calls or task mutations."""
from typing import Literal
from schemas.research import Contract
from schemas.research_tasks import ResearchTask
from services.skill_registry import RESEARCH_SKILLS


class Decision(Contract):
    task_id: str
    run_id: str
    action: Literal["run_step", "wait", "increase_budget", "refresh_sources", "suggest_search",
                    "review", "cancelled", "failed"]
    reason: str
    step_id: str | None = None
    gaps: list[str]
    queries: list[str]
    remaining_steps: int
    remaining_seconds: float
    remaining_evidence: int


def decide(task: ResearchTask) -> Decision:
    steps = max(0, task.budget.max_steps - task.total_usage.steps)
    seconds = max(0, task.budget.max_seconds - task.total_usage.seconds)
    evidence = max(0, task.budget.max_evidence - task.total_usage.evidence)
    done = {s.id for s in task.steps if s.status == "completed"}
    gaps = list(dict.fromkeys(g for s in task.steps if s.id in done and s.result for g in s.result.gaps))

    def decision(action, reason, step_id=None, queries=()):
        return Decision(run_id=task.run_id, task_id=task.id, action=action, reason=reason,
                        step_id=step_id, gaps=[] if action == "refresh_sources" else gaps,
                        queries=list(queries), remaining_steps=steps,
                        remaining_seconds=seconds, remaining_evidence=evidence)

    stops = {
        "stale": ("refresh_sources", "Sources changed. Create a plan using the current record."),
        "cancelled": ("cancelled", "This task was cancelled."),
        "failed": ("failed", "Inspect the failed checkpoint before replanning."),
        "running": ("wait", "A step is running. Refresh before continuing."),
        "budget_exhausted": ("increase_budget", "Review limits before continuing."),
    }
    if task.status in stops:
        return decision(*stops[task.status])
    if task.no_progress_rounds >= 2:
        return decision("review", "Two rounds added no verified quotations. Review the gaps or change the sources before continuing.")
    checked = [s for s in task.steps if s.id in done and s.tool == "inspect_sources" and s.result]
    missing = {s.question_id for s in checked if not s.result.evidence_ids}
    queries = [q.question for q in task.subquestions if q.id in missing]
    step = next((s for s in task.steps if s.status == "pending" and set(s.depends_on) <= done), None)
    if queries and (not step or task.mode == "research" or task.status == "incomplete"):
        return decision("suggest_search", "No verified quotations for these questions. Search the library or add sources before replanning.", queries=queries)
    if task.status in ("completed", "incomplete"):
        return decision("review", "Review unresolved gaps and source support." if gaps else
                        "Check the quotations and their meaning before using the findings.")
    if not step:
        return decision("review", "No eligible checkpoint. Inspect the plan dependencies.")
    if not steps or not seconds or (not evidence and RESEARCH_SKILLS.resolve(step.tool, step.skill_version).consumes_evidence):
        return decision("increase_budget", "The next checkpoint exceeds the remaining budget.")
    return decision("run_step", step.title, step.id)
