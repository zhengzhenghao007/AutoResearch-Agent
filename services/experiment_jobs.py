"""Project-scoped experiment jobs, isolated from research-record mutations."""
from contextlib import closing, contextmanager
import hashlib
import json
from typing import Annotated
import re
import sqlite3
import threading
import time
from uuid import uuid4

from pydantic import Field, model_validator
from schemas.research import Contract, ResearchRun
from schemas.experiment_run import ExperimentSpec
from services import experiment_runner as runner


Keyword = Annotated[str, Field(pattern=r"^[a-zA-Z]{1,64}$")]
Prompt = Annotated[str, Field(min_length=1, max_length=2000)]


class ProjectQuestion(Contract):
    question: Prompt
    subquestions: list[Prompt] = Field(default_factory=list, max_length=6)
    keywords: list[Keyword] = Field(min_length=1, max_length=6)

    @model_validator(mode="after")
    def distinct(self):
        for values in (self.subquestions, self.keywords):
            if len({v.casefold() for v in values}) != len(values):
                raise ValueError("Use distinct subquestions and distinct scoring keywords.")
        return self

    def case(self, identity):
        return dict(id=identity, question=self.question, subquestions=self.subquestions or [self.question],
                    facets=[[term] for term in self.keywords])


class Submission(Contract):
    parent: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    repeats: int = Field(default=1, ge=1, le=5, strict=True)


    questions: list[ProjectQuestion] | None = Field(default=None, min_length=1, max_length=5)
    # Legacy single-question clients used keywords for retrieval too.
    question: Prompt | None = None
    keywords: list[Keyword] = Field(default_factory=list, max_length=6)

    @model_validator(mode="after")
    def check_question(self):
        if bool(self.question) != bool(self.keywords) or sum(map(bool, (self.parent, self.question, self.questions))) > 1:
            raise ValueError("Choose a replay or one question format.")
        if len(set(k.lower() for k in self.keywords)) != len(self.keywords):
            raise ValueError("Use distinct English keywords.")
        if self.questions and len({q.question.casefold() for q in self.questions}) != len(self.questions):
            raise ValueError("Use distinct research questions.")
        return self


class ComparisonRequest(Contract):
    packet: dict
    allowed_drop: float = Field(default=0, ge=0, le=1, strict=True, allow_inf_nan=False)


class ExperimentJobs:
    def __init__(self, store, run_id):
        store.load(run_id)
        self.store = store
        self.run_id = run_id
        self.base = store.root / "retrieval-experiments"
        self.base.mkdir(exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS attempts(
                id TEXT PRIMARY KEY, project TEXT, parent TEXT, repeats INTEGER,
                started REAL, status TEXT, result TEXT)""")

            db.execute("""CREATE TABLE IF NOT EXISTS experiment_reviews(
                id TEXT PRIMARY KEY, project TEXT NOT NULL, attempt TEXT NOT NULL,
                created REAL NOT NULL, fingerprint TEXT NOT NULL, packet TEXT NOT NULL,
                summary TEXT NOT NULL, UNIQUE(project, attempt, fingerprint))""")

            db.execute("""CREATE TABLE IF NOT EXISTS comparison_history(
                project TEXT NOT NULL, baseline TEXT NOT NULL, candidate TEXT NOT NULL,
                fingerprint TEXT NOT NULL, report TEXT NOT NULL,
                UNIQUE(project, baseline, candidate, fingerprint))""")

            db.execute("CREATE INDEX IF NOT EXISTS attempts_by_project ON attempts(project)")
            db.execute("CREATE INDEX IF NOT EXISTS attempts_by_status ON attempts(project,status)")
            db.execute("CREATE INDEX IF NOT EXISTS reports_by_project ON comparison_history(project)")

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
        return self.history()["items"]

    def history(self, before=None, status=None, baseline=None, candidate=None):
        if status is not None and status not in {
            "running", "cancelling", "cancelled", "interrupted", "failed", "timeout",
            "completed", "reproduced", "mismatch", "inputs_changed"
        }:
            raise ValueError("Unknown experiment status.")
        with self.db() as db:
            self._recover(db)
            active = db.execute("""SELECT 1 FROM attempts
                WHERE project=? AND status IN ('running','cancelling') LIMIT 1""",
                (self.run_id,)).fetchone() is not None
            if baseline is not None or candidate is not None:
                if not baseline or not candidate or baseline == candidate or status or before:
                    raise ValueError("Select two different experiments without history filters.")
                # The comparison panel defaults to candidate first, reference second.
                rows = db.execute("""SELECT * FROM attempts WHERE project=? AND id IN (?,?)
                    ORDER BY id=? DESC""", (self.run_id, baseline, candidate, candidate)).fetchall()
                if len(rows) != 2:
                    raise ValueError("Experiment pair not found in this project.")
            else:
                query = "SELECT rowid AS cursor,* FROM attempts WHERE project=? AND rowid<?"
                args = [self.run_id, before if before is not None else 2**63-1]
                if status:
                    query += " AND status=?"
                    args.append(status)
                rows = db.execute(query + " ORDER BY rowid DESC LIMIT 51", args).fetchall()
            items = [dict(id=r["id"], parent=r["parent"], repeats=r["repeats"], started=r["started"],
                          status=r["status"], **json.loads(r["result"])) for r in rows[:50]]
            return dict(items=items, active=active, next_cursor=rows[49]["cursor"] if len(rows)>50 else None)

    def start(self, request):
        identity = uuid4().hex
        with self.db() as db:
            self._recover(db)
            repeats = request.repeats
            cases = [q.case(f"project_{i}") for i, q in enumerate(request.questions or [], 1)]
            if request.question:
                cases = [dict(id="project", question=request.question, subquestions=request.keywords,
                            facets=[[term] for term in request.keywords])]
            if request.parent:
                parent = db.execute("SELECT * FROM attempts WHERE project=? AND id=?",
                                    (self.run_id, request.parent)).fetchone()
                if not parent or parent["status"] not in ("completed", "reproduced"):
                    raise ValueError("Select a successful attempt in this project.")
                repeats = parent["repeats"]
                prior = json.loads(parent["result"])
                cases = prior.get("cases") or ([prior["case"]] if prior.get("case") else [])
            project = None
            if cases:
                run = self.store.load(self.run_id)
                papers = run.papers
                ids = [e.id for p in papers for e in p.evidence]
                if not request.parent and (not ids or len(ids) != len(set(ids))):
                    raise ValueError("Save evidence with unique IDs before starting.")
                project = (ResearchRun(id=self.run_id, topic="Project snapshot", plan=[], papers=papers,
                                       review=run.review, generated_claims=run.generated_claims,
                                       artifacts=run.artifacts), cases)
            if db.execute("SELECT 1 FROM attempts WHERE status IN ('running','cancelling')").fetchone():
                raise ValueError("Another experiment is running. Refresh before retrying.")
            db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,'running',?)",
                       (identity, self.run_id, request.parent, repeats, time.time(), json.dumps(dict(cases=cases))))
        try:
            threading.Thread(target=self._run, args=(identity, request.parent, repeats, project), daemon=True).start()
        except RuntimeError:
            self._finish(identity, "failed", {})
            raise ValueError("Unable to start experiment worker.")
        return identity

    def evidence_diff(self, identity):
        from services.experiment_diagnostics import evidence_changes, output_changes
        with self.db() as db:
            def lookup(key, statuses):
                row = db.execute("SELECT * FROM attempts WHERE project=? AND id=?",
                                 (self.run_id, key)).fetchone()
                if not row or row["status"] not in statuses:
                    raise ValueError("Select a mismatched replay with a successful parent.")
                return row["parent"], json.loads(row["result"]), row["repeats"]

            parent, replay, repeats = lookup(identity, ("mismatch",))
            _, original, _ = lookup(parent, ("completed", "reproduced"))

        path = self.base / parent / "run.json"
        if not original.get("cases") and not original.get("case"):
            path = runner.CORPUS
        try:
            text = path.read_text(encoding="utf8")
        except OSError as exc:
            raise ValueError("Original snapshot unavailable.") from exc
        corpus = hashlib.sha256(text.encode()).hexdigest()
        if corpus != original["corpus"] or replay["corpus"] != corpus:
            raise ValueError("Original evidence snapshot changed.")
        run = ResearchRun.model_validate_json(text)

        def verified(key, saved):
            try:
                raw = (self.base / key / "results.json").read_bytes()
            except OSError as exc:
                raise ValueError("Experiment output unavailable.") from exc
            if hashlib.sha256(raw).hexdigest() != saved.get("raw_sha256"):
                raise ValueError("Experiment output integrity check failed.")
            report = json.loads(raw)
            if report["provenance"]["corpus_sha256"] != corpus:
                raise ValueError("Result does not match original snapshot.")
            pairs = runner.validate_trials(report, ExperimentSpec(repeats=repeats), run)
            if runner.digest(pairs) != saved["output_hash"]:
                raise ValueError("Experiment selection integrity check failed.")
            return pairs, report["cases"]

        old, cases = verified(parent, original)
        new, replay_cases = verified(identity, replay)
        if cases != replay_cases:
            raise ValueError("Experiment questions differ.")
        return dict(original=parent, replay=identity, corpus=original["corpus"], cases=cases,
                    original_sha256=original["raw_sha256"], replay_sha256=replay["raw_sha256"],
                    diagnostics=output_changes(old, new), evidence=evidence_changes(run, old, new))

    def _report(self, identity):
        with self.db() as db:
            row = db.execute("SELECT status,result FROM attempts WHERE project=? AND id=?",
                             (self.run_id, identity)).fetchone()
        if not row or row["status"] not in ("completed", "reproduced"):
            raise ValueError("Select a successful experiment.")
        raw = (self.base / identity / "results.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != json.loads(row["result"]).get("raw_sha256"):
            raise ValueError("Review unavailable. Run the comparison again.")
        return json.loads(raw)

    def review(self, identity):
        from evaluation.research_quality import blind
        packet = blind(self._report(identity))
        if not packet["items"]:
            raise ValueError("No quotations were selected for blind review.")
        return packet

    def _comparison_reports(self, baseline, candidate):
        if baseline == candidate:
            raise ValueError("Select two different experiments.")
        return self._report(baseline), self._report(candidate)

    def comparison_pool(self, baseline, candidate):
        from evaluation.quality_review import joint
        from evaluation.research_quality import blind
        packet = blind(joint(*self._comparison_reports(baseline, candidate)))
        if not packet["items"]:
            raise ValueError("Neither experiment selected quotations for review.")
        return packet

    def compare_attempts(self, baseline, candidate, packet, allowed_drop):
        from evaluation.quality_review import compare
        old, new = self._comparison_reports(baseline, candidate)
        try:
            if len(json.dumps(packet, ensure_ascii=False, allow_nan=False).encode()) > 20 * 1024 * 1024:
                raise ValueError("Review exceeds 20 MiB.")
            result = compare(old, new, packet, allowed_drop)
        except (TypeError, RecursionError) as exc:
            raise ValueError("Invalid joint review packet.") from exc
        return dict(result, baseline=baseline, candidate=candidate)

    def _review_report(self, identity):
        from evaluation.quality_review import joint
        pair = re.fullmatch(r"pool-([0-9a-f]{32})-([0-9a-f]{32})", identity)
        if pair:
            return joint(*self._comparison_reports(*pair.groups()))
        return self._report(identity)

    def save_comparison(self, baseline, candidate, revision, allowed_drop):
        from evaluation.research_quality import digest
        scope = f"pool-{baseline}-{candidate}"
        packet = self.saved_review(scope, revision)
        result = self.compare_attempts(baseline, candidate, packet, float(allowed_drop))
        result.update(revision=revision, snapshot_hash=packet["snapshot_hash"])
        fingerprint = digest(result)
        with self.db() as db:
            prior = db.execute("""SELECT report FROM comparison_history
                WHERE project=? AND baseline=? AND candidate=? AND fingerprint=?""",
                (self.run_id, baseline, candidate, fingerprint)).fetchone()
            if prior:
                return json.loads(prior["report"])
            result.update(id=uuid4().hex, created=time.time())
            db.execute("INSERT INTO comparison_history VALUES(?,?,?,?,?)",
                       (self.run_id, baseline, candidate, fingerprint, json.dumps(result, allow_nan=False)))
        return result

    def comparisons(self, baseline, candidate):
        with self.db() as db:
            rows = db.execute("""SELECT report FROM comparison_history
                WHERE project=? AND baseline=? AND candidate=? ORDER BY rowid DESC""",
                (self.run_id, baseline, candidate))
            return [json.loads(row["report"]) for row in rows]

    def report_index(self, before=None, limit=10):
        # Keyset pagination keeps older pages stable when a new report arrives.
        with self.db() as db:
            rows = db.execute("""SELECT h.rowid AS cursor, h.report,
                       json_extract(r.summary, '$.merge') AS metadata
                FROM comparison_history h
                LEFT JOIN experiment_reviews r ON r.project=h.project
                  AND r.attempt='pool-' || h.baseline || '-' || h.candidate
                  AND r.id=json_extract(h.report, '$.revision')
                WHERE h.project=? AND h.rowid < ?
                ORDER BY h.rowid DESC LIMIT ?""",
                (self.run_id, before if before is not None else 2**63-1, limit+1)).fetchall()
        return dict(items=[dict(report=json.loads(row["report"]),
                                merge=json.loads(row["metadata"]) if row["metadata"] else None)
                           for row in rows[:limit]],
                    next_cursor=rows[limit-1]["cursor"] if len(rows)>limit else None)

    def review_decisions(self, identity, revision):
        from evaluation.research_quality import digest
        with self.db() as db:
            def read(version):
                row = db.execute("""SELECT packet,summary,fingerprint FROM experiment_reviews
                    WHERE project=? AND attempt=? AND id=?""", (self.run_id, identity, version)).fetchone()
                if not row:
                    raise ValueError("Review version not found.")
                packet = json.loads(row["packet"])
                merge = json.loads(row["summary"]).get("merge")
                if digest([merge, packet] if merge else packet) != row["fingerprint"]:
                    raise ValueError("Review integrity check failed.")
                return packet["items"], merge

            final, merge = read(revision)
            if not merge:
                raise ValueError("Select a merged review.")
            first, _ = read(merge["first"])
            second, _ = read(merge["second"])

        def vote(item):
            return {key:item[key] for key in ("reviewer", "verdict", "reason")}

        decisions = []
        for a, b, item in zip(first, second, final, strict=True):
            if not a["uid"] == b["uid"] == item["uid"]:
                raise ValueError("Review item mismatch.")
            if a["verdict"] and b["verdict"] and a["verdict"] != b["verdict"]:
                decisions.append(dict(uid=item["uid"], question=item["question"], quote=item["quote"],
                                      source_id=item["source_id"], page=item["page"],
                                      first=vote(a), second=vote(b), decision=vote(item)))
        if len(decisions) != merge["resolved"]:
            raise ValueError("Resolution count mismatch.")
        return decisions

    def _reconcile(self, identity, first, second, decision=None):
        from evaluation.quality_review import reconcile
        from evaluation.research_quality import digest
        originals = {r["id"] for r in self.reviews(identity) if not r.get("merge")}
        if first == second or not {first, second} <= originals:
            raise ValueError("Select two different original reviews of this experiment.")
        report = self._review_report(identity)
        a = self.saved_review(identity, first)
        b = self.saved_review(identity, second)
        pair = digest([identity, first, second, a["snapshot_hash"]])
        if decision is not None:
            decision = decision.copy()
            if decision.pop("review_pair", None) != pair:
                raise ValueError("Use the decision exported for this review pair in the same order.")
        try:
            merged, audit = reconcile(report, a, b, decision)
        except (TypeError, RecursionError) as exc:
            raise ValueError("Invalid adjudication packet.") from exc
        return merged, dict(review_pair=pair, snapshot_hash=merged["snapshot_hash"],
                            audit=[dict(uid=r["uid"], status=r["status"]) for r in audit])

    def compare_reviews(self, identity, first, second):
        return self._reconcile(identity, first, second)[1]

    def merge_reviews(self, identity, first, second, decision=None):
        packet, comparison = self._reconcile(identity, first, second, decision)
        statuses = [r["status"] for r in comparison["audit"]]
        if "disputed" in statuses:
            raise ValueError("Resolve all disagreements before saving a merged review.")
        metadata = dict(first=first, second=second, review_pair=comparison["review_pair"],
                        agreed=statuses.count("agreed"), resolved=statuses.count("resolved"),
                        pending=statuses.count("pending"))
        return self._save_review(identity, packet, metadata)

    def import_review(self, identity, packet):
        return self._save_review(identity, packet)

    def _save_review(self, identity, packet, merge=None):
        from evaluation.research_quality import digest, score
        report = self._review_report(identity)
        try:
            encoded = json.dumps(packet, ensure_ascii=False, allow_nan=False)
            if len(encoded.encode()) > 20 * 1024 * 1024:
                raise ValueError()
            rows = score(report, packet)
            if identity.startswith("pool-"):
                for index, row in enumerate(rows):
                    row["version"] = "reference" if index < len(rows) // 2 else "candidate"
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("Invalid review. Check the snapshot, quotations, reviewer and reasons.") from exc
        reviewed = sum(item["verdict"] is not None for item in packet["items"])
        if not reviewed:
            raise ValueError("At least one verdict is required.")
        summary = dict(snapshot_hash=packet["snapshot_hash"], reviewed=reviewed,
                       total=len(packet["items"]), rows=rows)
        if merge:
            summary["merge"] = merge
        fingerprint = digest([merge, packet]) if merge else digest(packet)
        with self.db() as db:
            prior = db.execute("""SELECT id FROM experiment_reviews
                WHERE project=? AND attempt=? AND fingerprint=?""",
                (self.run_id, identity, fingerprint)).fetchone()
            if prior:
                return prior["id"]
            revision = uuid4().hex
            db.execute("INSERT INTO experiment_reviews VALUES(?,?,?,?,?,?,?)",
                       (revision, self.run_id, identity, time.time(), fingerprint, encoded,
                        json.dumps(summary, allow_nan=False)))
        return revision

    def reviews(self, identity):
        with self.db() as db:
            rows = db.execute("""SELECT id,created,summary FROM experiment_reviews
                WHERE project=? AND attempt=? ORDER BY rowid DESC""", (self.run_id, identity))
            return [dict(id=row["id"], created=row["created"], **json.loads(row["summary"])) for row in rows]

    def saved_review(self, identity, revision):
        with self.db() as db:
            row = db.execute("""SELECT packet FROM experiment_reviews
                WHERE project=? AND attempt=? AND id=?""", (self.run_id, identity, revision)).fetchone()
        if not row:
            raise ValueError("Review version not found.")
        return json.loads(row["packet"])

    def cancel(self, identity):
        with self.db() as db:
            if not db.execute("""UPDATE attempts SET status='cancelling'
                WHERE id=? AND project=? AND status='running'""", (identity, self.run_id)).rowcount:
                raise ValueError("No running experiment with this ID.")

    def _finish(self, identity, status, result):
        with self.db() as db:
            row = db.execute("SELECT status,result FROM attempts WHERE id=?", (identity,)).fetchone()
            if row["status"] == "cancelling":
                status, result = "cancelled", {}
            if row["status"] in ("running", "cancelling"):
                result.update(json.loads(row["result"]))
                db.execute("UPDATE attempts SET status=?,result=? WHERE id=?",
                           (status, json.dumps(result, allow_nan=False), identity))

    def _run(self, identity, parent, repeats, project):
        def cancelled():
            with self.db() as db:
                return db.execute("SELECT status FROM attempts WHERE id=?", (identity,)).fetchone()[0] != "running"
        try:
            if parent:
                record = runner.replay(self.base, parent, identity=identity, cancelled=cancelled, project=project)
            else:
                record = runner.execute(self.base, ExperimentSpec(repeats=repeats),
                                        identity=identity, cancelled=cancelled, project=project)
            result = {k:record[k] for k in ("pairs", "output_hash", "finished", "raw_sha256", "diagnostics") if k in record}
            result["corpus"] = record.get("inputs", {}).get("corpus")
            self._finish(identity, record["status"], result)
        except Exception:
            self._finish(identity, "failed", {})
