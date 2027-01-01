"""Append-only, project-scoped hypotheses. A saved plan is never an experiment result."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
from typing import Annotated, Literal

from pydantic import Field
from schemas.research import Contract
from services.novelty_review import Proposal, gap_report
from services.research_tasks import source_hash

Text = Annotated[str, Field(min_length=1, max_length=500)]


PairedTemplate = Literal["paired-mean-v1", "paired-median-v1"]


class ObservationBinding(Contract):
    dataset_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposed: str = Field(min_length=1, max_length=64)
    baseline: str = Field(min_length=1, max_length=64)


class Plan(Contract):
    binding: ObservationBinding | None = None
    template: PairedTemplate = "paired-mean-v1"
    proposal: Proposal
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_id: Text
    evidence_id: Text
    comparator: Text
    dataset: Text
    conditions: Text
    metric: Text
    direction: Literal["higher", "lower"]
    margin: float = Field(gt=0, strict=True, allow_inf_nan=False)
    reason: Text


def database(store):
    db = sqlite3.connect(store.root / "hypotheses.sqlite3", timeout=10)
    db.execute("""CREATE TABLE IF NOT EXISTS versions(
        run_id TEXT, revision INTEGER, payload TEXT, PRIMARY KEY(run_id,revision))""")
    return db


def validate_comparison(store, run_id, plan, *, report=None):
    if plan.binding:
        binding = plan.binding
        ds = next((d for d in store.load(run_id).experiments if d.id == binding.dataset_id), None)
        if not ds or ds.sha256 != binding.dataset_id or ds.data.title.strip() != plan.dataset:
            raise ValueError("Dataset title or digest differs from this project.")
        units = {c.name: c.unit for c in ds.data.columns}
        a, b = binding.proposed, binding.baseline
        if a == b or not units.get(a) or units[a] != units.get(b):
            raise ValueError("Bind distinct columns with the same declared unit.")
    if report is None:
        report = gap_report(store, run_id, plan.proposal)
    gaps = report["gaps"]
    if report["snapshot"] != plan.snapshot or gaps.get("method", {}).get("status") != "hypothesis":
        raise ValueError("Refresh the method comparison before saving.")
    if any(g["status"] in ("counterexample", "conflict") for g in gaps.values()):
        raise ValueError("Resolve contrary evidence first.")
    if plan.comparator.casefold() == plan.proposal.method.casefold():
        raise ValueError("Choose a distinct baseline method.")
    ref = next((r for r in gaps["method"]["references"] if r["source_id"] == plan.source_id
                and r["evidence_id"] == plan.evidence_id and r["verdict"] == "difference"), None)
    if not ref:
        raise ValueError("Baseline must match a reviewed difference.")
    paper = next(p for p in report["papers"] if p["source_id"] == plan.source_id)
    return dict(plan=plan.model_dump(exclude_none=True), title=paper["title"], passage=paper["fields"]["method"],
                  review=ref["note"])


def save(store, run_id, plan):
    record = validate_comparison(store, run_id, plan)
    with closing(database(store)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        last = db.execute("SELECT revision,payload FROM versions WHERE run_id=? ORDER BY revision DESC LIMIT 1",
                          (run_id,)).fetchone()
        if last:
            prior = json.loads(last[1])
            if all(prior[k] == v for k, v in record.items()):
                return prior
        revision = last[0] + 1 if last else 1
        record.update(revision=revision, saved_at=datetime.now(timezone.utc).isoformat())
        db.execute("INSERT INTO versions VALUES(?,?,?)", (run_id, revision, json.dumps(record)))
    return record


def history(store, run_id):
    snapshot = source_hash(store.load(run_id))
    with closing(database(store)) as db:
        rows = db.execute("SELECT payload FROM versions WHERE run_id=? ORDER BY revision DESC LIMIT 50",
                          (run_id,)).fetchall()
    items = [json.loads(row[0]) for row in rows]
    return [dict(item, stale=item["plan"]["snapshot"] != snapshot) for item in items]
