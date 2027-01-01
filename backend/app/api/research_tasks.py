"""Research task routes inherit principal isolation and writer middleware."""
from memory import lessons
from typing import Annotated, Literal
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from backend.app.api.research import get_workflow, invoke
from schemas.research_tasks import ResearchTask, ResearchTaskCreate, TaskBudget
from services.research_tasks import ResearchTaskExecutor, task_source_hash
from services.research_decision import Decision, decide
from services.research_supplement import SupplementRequest, supplement
from services.research_task_reports import build_task_report, render_task_report
from workflow.evidence_workflow import EvidenceWorkflow

router = APIRouter(prefix='/api/research/runs/{run_id}/tasks', tags=['research tasks'])
Flow = Annotated[EvidenceWorkflow, Depends(get_workflow)]

@router.get('')
def list_tasks(run_id: str, flow: Flow):
    return invoke(lambda: {'items': ResearchTaskExecutor(flow.store).list(run_id)})

@router.post('', response_model=ResearchTask)
def create_task(run_id: str, request: ResearchTaskCreate, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).create(run_id, request))

@router.get('/skills')
def available_skills(run_id: str, flow: Flow):
    from services.skill_registry import RESEARCH_SKILLS
    def catalog():
        flow.store.load(run_id)
        return {'items': RESEARCH_SKILLS.catalog()}
    return invoke(catalog)

@router.get('/{task_id}', response_model=ResearchTask)
def get_task(run_id: str, task_id: str, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).get(run_id, task_id))

@router.get('/{task_id}/report')
def task_report(run_id: str, task_id: str, flow: Flow, format: Literal['json', 'markdown'] = 'json'):
    def export():
        task = ResearchTaskExecutor(flow.store).snapshot(run_id, task_id)
        report = build_task_report(task, flow.store.load(run_id))
        suffix = 'md' if format == 'markdown' else 'json'
        headers = {'Content-Disposition': f'attachment; filename="research-task-{task.id}.{suffix}"',
                   'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
        if format == 'markdown':
            return Response(render_task_report(report), media_type='text/markdown', headers=headers)
        return JSONResponse(report, headers=headers)
    return invoke(export)

@router.post('/{task_id}/next', response_model=ResearchTask)
def next_task(run_id: str, task_id: str, flow: Flow, expected_step_id: str | None = None):
    return invoke(lambda: ResearchTaskExecutor(flow.store).next(run_id, task_id, expected_step_id=expected_step_id))

@router.post('/{task_id}/cancel', response_model=ResearchTask)
def cancel_task(run_id: str, task_id: str, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).cancel(run_id, task_id))

@router.post('/{task_id}/budget', response_model=ResearchTask)
def increase_budget(run_id: str, task_id: str, request: TaskBudget, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).increase_budget(run_id, task_id, request))

@router.get('/{task_id}/decision', response_model=Decision)
def task_decision(run_id: str, task_id: str, flow: Flow):
    def suggest():
        task = ResearchTaskExecutor(flow.store).snapshot(run_id, task_id)
        if task.source_sha256 != task_source_hash(flow.store.load(run_id), task.mode):
            task = task.model_copy(update={'status': 'stale'})
        return decide(task)
    return invoke(suggest)


@router.post('/{task_id}/supplement')
def task_supplement(run_id: str, task_id: str, request: SupplementRequest, flow: Flow):
    return invoke(lambda: supplement(flow.store, run_id, task_id, request))

@router.get('/{task_id}/replan-preview')
def replan_preview(run_id: str, task_id: str, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).preview_replan(run_id, task_id))


@router.post('/{task_id}/replan/{token}', response_model=ResearchTask)
def apply_replan(run_id: str, task_id: str, token: str, flow: Flow):
    return invoke(lambda: ResearchTaskExecutor(flow.store).apply_replan(run_id, task_id, token))

@router.get('/{task_id}/lessons', response_model=list[lessons.Lesson])
def task_lessons(run_id: str, task_id: str, flow: Flow, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return invoke(lambda: lessons.recall(flow.store, run_id, task_id))


@router.post('/{task_id}/lessons', response_model=lessons.Lesson)
def save_lesson(run_id: str, task_id: str, request: lessons.Review, flow: Flow):
    return invoke(lambda: lessons.save(flow.store, run_id, task_id, request))


@router.post('/{task_id}/lessons/{lesson_id}/withdraw')
def withdraw_lesson(run_id: str, task_id: str, lesson_id: str, flow: Flow):
    return invoke(lambda: lessons.withdraw(flow.store, run_id, task_id, lesson_id))
