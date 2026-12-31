"""Project-scoped experiment jobs, isolated from research-record mutations."""
from contextlib import closing, contextmanager
import json
import sqlite3
import threading
import time
from uuid import uuid4

from pydantic import Field
from schemas.research import Contract
from schemas.experiment_run import ExperimentSpec
from services import experiment_runner as runner


class Submission(Contract):
    parent: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    repeats: int = Field(default=1, ge=1, le=5, strict=True)


class ExperimentJobs:
    def __init__(self, store, run_id):
        store.load(run_id)
        self.run_id = run_id
        self.base = store.root / "retrieval-experiments"
        self.base.mkdir(exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS attempts(
                id TEXT PRIMARY KEY, project TEXT, parent TEXT, repeats INTEGER,
                started REAL, status TEXT, result TEXT)""")

    @contextmanager
    def db(self):
        with closing(sqlite3.connect(self.base / "jobs.sqlite3", timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN IMMEDIATE")
            yield db

    def _recover(self, db):
        db.execute("""UPDATE attempts SET status='interrupted'
                      WHERE status IN ('running','cancelling') AND started < ?""", (time.time()-300,))

    def list(self):
        with self.db() as db:
            self._recover(db)
            rows = db.execute("""SELECT * FROM attempts WHERE project=? ORDER BY rowid DESC LIMIT 50""",
                              (self.run_id,))
            return [dict(id=r["id"], parent=r["parent"], repeats=r["repeats"], started=r["started"],
                         status=r["status"], **json.loads(r["result"])) for r in rows]

    def start(self, request):
        identity = uuid4().hex
        with self.db() as db:
            self._recover(db)
            repeats = request.repeats
            if request.parent:
                parent = db.execute("SELECT * FROM attempts WHERE project=? AND id=?",
                                    (self.run_id, request.parent)).fetchone()
                if not parent or parent["status"] not in ("completed", "reproduced"):
                    raise ValueError("Select a successful attempt in this project.")
                repeats = parent["repeats"]
            if db.execute("SELECT 1 FROM attempts WHERE status IN ('running','cancelling')").fetchone():
                raise ValueError("Another experiment is running. Refresh before retrying.")
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,'running','{}')",
                       (identity, self.run_id, request.parent, repeats, time.time()))
        try:
            threading.Thread(target=self._run, args=(identity, request.parent, repeats), daemon=True).start()
        except RuntimeError:
            self._finish(identity, "failed", {})
            raise ValueError("Unable to start experiment worker.")
        return identity

    def cancel(self, identity):
        with self.db() as db:
            if not db.execute("""UPDATE attempts SET status='cancelling'
                WHERE id=? AND project=? AND status='running'""", (identity, self.run_id)).rowcount:
                raise ValueError("No running experiment with this ID.")

    def _finish(self, identity, status, result):
        with self.db() as db:
            row = db.execute("SELECT status FROM attempts WHERE id=?", (identity,)).fetchone()
            if row["status"] == "cancelling":
                status, result = "cancelled", {}
            if row["status"] in ("running", "cancelling"):
                db.execute("UPDATE attempts SET status=?,result=? WHERE id=?",
                           (status, json.dumps(result, allow_nan=False), identity))

    def _run(self, identity, parent, repeats):
        def cancelled():
            with self.db() as db:
                return db.execute("SELECT status FROM attempts WHERE id=?", (identity,)).fetchone()[0] != "running"
        try:
            if parent:
                record = runner.replay(self.base, parent, identity=identity, cancelled=cancelled)
            else:
                record = runner.execute(self.base, ExperimentSpec(repeats=repeats),
                                        identity=identity, cancelled=cancelled)
            result = {k:record[k] for k in ("pairs", "output_hash", "finished") if k in record}
            self._finish(identity, record["status"], result)
        except Exception:
            self._finish(identity, "failed", {})
