"""Check an archived prediction against paired observations in its own project."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from tempfile import TemporaryDirectory
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

from pydantic import Field, StrictBool

from memory import hypotheses, paired_limits as limits
from schemas.research import Contract

WORKER = Path(__file__).with_name("paired_worker.py").resolve()


class Pairing(Contract):
    dataset_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    proposed: str = Field(min_length=1, max_length=64)
    baseline: str = Field(min_length=1, max_length=64)
    confirmed: StrictBool
    template: hypotheses.PairedTemplate = "paired-mean-v1"


def quota_record():
    return dict(cpu_seconds=limits.CPU_SECONDS, memory_bytes=limits.MEMORY_BYTES,
                wall_seconds=limits.WALL_SECONDS, platform=sys.platform,
                launcher_sha256=hashlib.sha256(Path(limits.__file__).read_bytes()).hexdigest())


def failure(exc):
    if isinstance(exc, subprocess.TimeoutExpired):
        return dict(status="timeout", failure_code="wall_time", reason="Wall time exceeded. Check system load before retrying.")
    code = getattr(exc, "returncode", None)
    if code == limits.SETUP_FAILED:
        return dict(status="failed", failure_code="quota_setup", reason="Could not enforce process limits. Check host support and permissions.")
    if code == limits.OUT_OF_MEMORY:
        return dict(status="failed", failure_code="memory", reason="Memory limit reached. Review input size before retrying.")
    if sys.platform == "win32" and code == 0xC0000044:
        return dict(status="failed", failure_code="quota", reason="Windows ended the worker for exceeding a quota.")
    if code is not None and code < 0:
        return dict(status="failed", failure_code="signal", reason=f"Worker stopped by signal {-code}. Check host resource limits.")
    return dict(status="failed", failure_code="worker", reason="Computation failed. Check the worker installation and input.")


def worker_hash(template):
    script = WORKER.with_name("paired_median.py") if template == "paired-median-v1" else WORKER
    return hashlib.sha256(script.read_bytes()).hexdigest()


def compute(payload, *, median=False):
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    with TemporaryDirectory() as work:
        command = [sys.executable, "-I", "-S", str(Path(limits.__file__).resolve())]
        if median:
            command.append("--median")
        result = subprocess.run(command, input=payload,
                                cwd=work, env=env,
                                capture_output=True, timeout=limits.WALL_SECONDS, check=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return json.loads(result.stdout)


def calculate(payload, template):
    if template == "paired-median-v1":
        return compute(payload, median=True)
    if template != "paired-mean-v1":
        raise ValueError("Unknown paired template.")
    return compute(payload)


def database(store):
    db = hypotheses.database(store)
    db.execute("""CREATE TABLE IF NOT EXISTS paired_checks(
        run_id TEXT, revision INTEGER, payload TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS paired_snapshots(
        run_id TEXT, revision INTEGER, attempt TEXT, original_row INTEGER,
        record_hash TEXT, data BLOB, PRIMARY KEY(run_id,revision,attempt))""")
    return db


def history(store, run_id, revision):
    store.load(run_id)
    with closing(database(store)) as db:
        rows = db.execute("""SELECT payload FROM paired_checks WHERE run_id=? AND revision=?
                             ORDER BY rowid DESC LIMIT 20""", (run_id, revision)).fetchall()
    return [json.loads(row[0]) for row in rows]


def execute(store, run_id, revision, pairing):
    run = store.load(run_id)
    with closing(database(store)) as db:
        row = db.execute("SELECT payload FROM versions WHERE run_id=? AND revision=?",
                         (run_id, revision)).fetchone()
    if not row:
        raise ValueError("Unknown project revision.")
    saved = json.loads(row[0])
    plan = hypotheses.Plan.model_validate(saved["plan"])
    registered = saved["plan"].get("template")
    if registered and pairing.template != registered:
        raise ValueError("Statistic differs from the saved plan. Save a new revision to change it.")
    if plan.binding and any(getattr(pairing, k) != v for k, v in plan.binding.model_dump().items()):
        raise ValueError("Dataset or column mapping differs from the saved plan.")
    current = hypotheses.validate_comparison(store, run_id, plan)
    if registered is None:
        # Pre-registration was unavailable in earlier versions.
        current["plan"].pop("template")
    if any(saved[k] != value for k, value in current.items()):
        raise ValueError("Comparison changed. Save a new plan.")
    ds = next((d for d in run.experiments if d.id == pairing.dataset_id), None)
    if not ds or ds.data.title.strip() != plan.dataset:
        raise ValueError("Choose the dataset named in the plan.")
    a, b = pairing.proposed, pairing.baseline
    units = {c.name: c.unit for c in ds.data.columns}
    if not pairing.confirmed or a == b or not units.get(a) or units[a] != units.get(b):
        raise ValueError("Confirm two distinct columns with the same declared unit.")
    rows = [[r.values[a], r.values[b]] for r in ds.data.rows]
    payload = json.dumps(dict(rows=rows, direction=plan.direction, margin=plan.margin)).encode()
    snapshot = json.dumps(dict(inputs=json.loads(payload), sample_ids=[r.sample_id for r in ds.data.rows],
                               plan=saved["plan"], plan_saved_at=saved["saved_at"]), allow_nan=False).encode()
    record = dict(snapshot_sha256=hashlib.sha256(snapshot).hexdigest(), id=uuid4().hex, revision=revision, started=datetime.now(timezone.utc).isoformat(),
                  registered_binding=saved["plan"].get("binding"), registered_template=registered, plan_saved_at=saved["saved_at"],
                  template=pairing.template, python=sys.version.split()[0], pairing=pairing.model_dump(),
                  dataset_sha256=ds.sha256, samples=len(rows), unit=units[a], metric=plan.metric,
                  direction=plan.direction, margin=plan.margin, conditions=plan.conditions,
                  worker_sha256=worker_hash(pairing.template),
                  input_sha256=hashlib.sha256(payload).hexdigest())
    try:
        record["limits"] = quota_record()
        record["failed_stage"] = "initial"
        first = calculate(payload, pairing.template)
        record["failed_stage"] = "verification"
        second = calculate(payload, pairing.template)
        del record["failed_stage"]
        if first != second:
            record.update(status="mismatch")
        else:
            record.update(first, reproduced=True)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        record.update(failure(exc))
    with closing(database(store)) as db, db:
        raw = json.dumps(record)
        cursor = db.execute("INSERT INTO paired_checks VALUES(?,?,?)", (run_id, revision, raw))
        if record.get("reproduced"):
            db.execute("INSERT INTO paired_snapshots VALUES(?,?,?,?,?,?)",
                       (run_id, revision, record["id"], cursor.lastrowid, hashlib.sha256(raw.encode()).hexdigest(), snapshot))
    return record


def replay(store, run_id, revision, attempt):
    run = store.load(run_id)
    with closing(database(store)) as db:
        row = db.execute("""SELECT c.payload,s.record_hash,s.data FROM paired_snapshots s
            JOIN paired_checks c ON c.rowid=s.original_row AND c.run_id=s.run_id AND c.revision=s.revision
            WHERE s.run_id=? AND s.revision=? AND s.attempt=?""", (run_id, revision, attempt)).fetchone()
    if not row:
        raise ValueError("No replayable snapshot for this project revision.")
    raw, expected, data = row
    if hashlib.sha256(raw.encode()).hexdigest() != expected:
        raise ValueError("Original check changed. Replay stopped.")
    original = json.loads(raw)
    if original["id"] != attempt or hashlib.sha256(data).hexdigest() != original["snapshot_sha256"]:
        raise ValueError("Snapshot changed. Replay stopped.")
    frozen = json.loads(data)
    payload = json.dumps(frozen["inputs"]).encode()
    if hashlib.sha256(payload).hexdigest() != original["input_sha256"]:
        raise ValueError("Archived worker input changed.")
    pairing = Pairing.model_validate(original["pairing"])
    ds = next((d for d in run.experiments if d.id == pairing.dataset_id), None)
    changed = ds is None or ds.sha256 != original["dataset_sha256"]
    if ds is not None:
        units = {c.name: c.unit for c in ds.data.columns}
        changed |= any(units.get(name) != original["unit"] for name in (pairing.proposed, pairing.baseline))
        changed |= ds.data.title.strip() != frozen["plan"]["dataset"]
        changed |= [r.sample_id for r in ds.data.rows] != frozen["sample_ids"]
        changed |= [[r.values.get(pairing.proposed), r.values.get(pairing.baseline)]
                    for r in ds.data.rows] != frozen["inputs"]["rows"]
    record = dict(id=uuid4().hex, revision=revision, replay_of=attempt, live_data_changed=changed,
                  started=datetime.now(timezone.utc).isoformat(), pairing=original["pairing"],
                  samples=original["samples"], unit=original["unit"], template=original["template"],
                  direction=original["direction"], margin=original["margin"], metric=original["metric"],
                  input_sha256=original["input_sha256"], dataset_sha256=original["dataset_sha256"],
                  snapshot_sha256=original["snapshot_sha256"], python=sys.version.split()[0],
                  registered_binding=frozen["plan"].get("binding"), registered_template=frozen["plan"].get("template"), plan_saved_at=frozen.get("plan_saved_at"),
                  original_python=original["python"], original_worker_sha256=original["worker_sha256"])
    try:
        record["limits"] = quota_record()
        record["worker_sha256"] = worker_hash(pairing.template)
        if record["worker_sha256"] != original["worker_sha256"]:
            record.update(status="worker_changed", reason="Worker changed. No computation performed.")
        else:
            observed = calculate(payload, pairing.template)
            prior = {k: original[k] for k in ("status", "reason", "gain", "baseline_mean", "proposed_mean")
                     if k in original}
            record.update(expected=prior, observed=observed)
            if observed == prior:
                record.update(observed, reproduced=True)
            else:
                record.update(status="mismatch")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        record.update(failure(exc))
    with closing(database(store)) as db, db:
        db.execute("INSERT INTO paired_checks VALUES(?,?,?)", (run_id, revision, json.dumps(record)))
    return record
