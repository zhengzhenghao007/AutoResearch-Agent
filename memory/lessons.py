"""Opt-in recall of reviewed lessons for an exact question and source snapshot."""
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import sqlite3
from uuid import uuid4

from pydantic import Field, StrictBool, model_validator

from schemas.research import Contract
from services.research_tasks import ResearchTaskExecutor, task_source_hash


class Review(Contract):
    advice: str = Field(min_length=1, max_length=800)
    conditions: str = Field(min_length=1, max_length=400)
    failure: str = Field(default="", max_length=400)
    reviewer: str = Field(min_length=1, max_length=100)
    days: int = Field(ge=1, le=365, strict=True)
    approved: StrictBool

    @model_validator(mode="after")
    def confirmed(self):
        if not self.approved:
            raise ValueError("Confirm review before saving.")
        return self


class Lesson(Review):
    id: str
    task_id: str
    question: str
    outcome: str
    source_sha256: str
    created_at: datetime
    expires_at: datetime


def normalize(text):
    return " ".join(text.casefold().split())


@contextmanager
def database(store):
    with closing(sqlite3.connect(store.root / "task_lessons.sqlite3", timeout=10)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS lessons(
            run_id TEXT, id TEXT, origin TEXT, mode TEXT, snapshot TEXT, question TEXT,
            expires REAL, payload TEXT, withdrawn REAL, PRIMARY KEY(run_id,id))""")
        db.execute("CREATE INDEX IF NOT EXISTS by_project ON lessons(run_id,mode,snapshot,question)")
        yield db


def current_task(store, run_id, task_id):
    task = ResearchTaskExecutor(store).snapshot(run_id, task_id)
    if task.status == "stale" or task_source_hash(store.load(run_id), task.mode) != task.source_sha256:
        raise ValueError("Sources changed. Update the task before using lessons.")
    return task


def save(store, run_id, task_id, review: Review):
    task = current_task(store, run_id, task_id)
    if task.status not in ("completed", "incomplete", "failed"):
        raise ValueError("Review a finished task first.")
    if task.status != "completed" and not review.failure:
        raise ValueError("Describe why the task did not finish successfully.")
    now = datetime.now(timezone.utc)
    lesson = Lesson(**review.model_dump(), id=uuid4().hex, task_id=task.id,
                    question=task.question, outcome=task.status, source_sha256=task.source_sha256,
                    created_at=now, expires_at=now + timedelta(days=review.days))
    with database(store) as db:
        db.execute("BEGIN IMMEDIATE")
        # A retried save must not extend the original review period.
        for row, in db.execute("""SELECT payload FROM lessons WHERE run_id=? AND origin=?
                                  AND withdrawn IS NULL AND expires>?""", (run_id, task.id, now.timestamp())):
            prior = Lesson.model_validate_json(row)
            if prior.model_dump(include=set(Review.model_fields)) == review.model_dump():
                return prior
        db.execute("INSERT INTO lessons VALUES(?,?,?,?,?,?,?,?,NULL)",
                   (run_id, lesson.id, task.id, task.mode, task.source_sha256, normalize(task.question),
                    lesson.expires_at.timestamp(), lesson.model_dump_json()))
    return lesson


def recall(store, run_id, task_id):
    task = current_task(store, run_id, task_id)
    with database(store) as db:
        rows = db.execute("""SELECT payload FROM lessons WHERE run_id=? AND mode=? AND snapshot=?
                             AND question=? AND withdrawn IS NULL AND expires>? ORDER BY rowid DESC""",
                          (run_id, task.mode, task.source_sha256, normalize(task.question),
                           datetime.now(timezone.utc).timestamp())).fetchall()
    return [Lesson.model_validate_json(row) for row, in rows]


def withdraw(store, run_id, task_id, lesson_id):
    # Withdrawal remains available even if the source task is stale.
    ResearchTaskExecutor(store).snapshot(run_id, task_id)
    with database(store) as db:
        changed = db.execute("""UPDATE lessons SET withdrawn=COALESCE(withdrawn,?)
                                WHERE run_id=? AND origin=? AND id=?""",
                             (datetime.now(timezone.utc).timestamp(), run_id, task_id, lesson_id))
        if not changed.rowcount:
            raise ValueError("Lesson not found for this task.")
    return {"withdrawn": True}
