"""Run or replay the two built-in offline retrieval methods."""
import argparse
from datetime import datetime, timezone
import hashlib
from importlib.metadata import distributions
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
from concurrent.futures import CancelledError
from uuid import uuid4

from evaluation.evaluate_research_tasks import CASES, measure_selection, text_sha256
from schemas.experiment_run import ExperimentSpec
from services.experiment_diagnostics import input_changes, output_changes
from schemas.research import ResearchRun

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "examples/conformal-prediction/outputs/run.json"
SOURCES = CORPUS.parents[1] / "sources.json"
DEFAULT = ROOT / "data/retrieval-experiments"
MAX_BYTES = 32 * 1024 * 1024


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def retrieval_code_hash():
    files = [ROOT / "evaluation/evaluate_research_tasks.py", *ROOT.glob("services/*.py"),
             *ROOT.glob("schemas/*.py"), *ROOT.glob("requirements*.txt")]
    return digest({f.relative_to(ROOT).as_posix(): text_sha256(f) for f in files})


def inputs(spec, snapshot=None):
    corpus, sources, cases = CORPUS, SOURCES, CASES
    if snapshot:
        corpus, sources = snapshot / 'run.json', snapshot / 'sources.json'
        cases = json.loads(sources.read_bytes())['cases']
    return dict(config=spec.model_dump(), corpus=text_sha256(corpus), sources=text_sha256(sources),
                cases=digest(cases), code=retrieval_code_hash(),
                packages={d.metadata["Name"]:d.version for d in distributions() if d.metadata["Name"]},
                python=platform.python_version(), platform=platform.platform())


def _worker(folder, spec, cancelled=None):
    env = {k:v for k,v in os.environ.items() if k.upper() in {
        "PATH","SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR","LANG","LC_ALL","SYSTEMDRIVE"}}
    env.update(PYTHON_DOTENV_DISABLED="1", PYTHONHASHSEED="0", PYTHONUTF8="1")
    with (folder / "worker.log").open("xb") as log:
        command = [sys.executable, "-m", "evaluation.evaluate_research_tasks",
                   "--output", str(folder / "results.json"), "--repeats", str(spec.repeats)]
        if (folder / 'run.json').exists():
            command.append('--project-snapshot')
        if cancelled and cancelled():
            raise CancelledError()
        with subprocess.Popen(command, cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as proc:
            deadline = time.monotonic() + spec.seconds
            try:
                while proc.poll() is None:
                    if cancelled and cancelled():
                        raise CancelledError()
                    if time.monotonic() >= deadline:
                        raise subprocess.TimeoutExpired(command, spec.seconds)
                    time.sleep(.2)
                if proc.returncode:
                    raise subprocess.CalledProcessError(proc.returncode, command)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def normalize(report, spec, binding, corpus=CORPUS):
    provenance = report["provenance"]
    if (provenance["corpus_sha256"] != binding["corpus"] or
            provenance["sources_sha256"] != binding["sources"] or digest(report["cases"]) != binding["cases"]):
        raise ValueError("Experiment inputs changed")
    return validate_trials(report, spec, ResearchRun.model_validate_json(corpus.read_bytes()))


def validate_trials(report, spec, run):
    expected = {(c["id"], i):c for c in report["cases"] for i in range(1, spec.repeats+1)}
    pairs = []
    for trial in report["trials"]:
        key = trial["case_id"], trial["repeat"]
        case = expected.pop(key)
        status = trial["executor"]["status"]
        if status not in ("completed", "incomplete"):
            raise ValueError(f"Unexpected task outcome: {status}")
        row = dict(case_id=key[0], repeat=key[1], executor_status=status)
        for method in ("baseline", "executor"):
            selected = trial[method]["selected"]
            metrics = measure_selection(run, selected, case["facets"])
            if len(selected) > spec.evidence_limit or metrics["invalid_binding_ids"] or metrics != trial[method]["metrics"]:
                raise ValueError("Invalid selection or metrics")
            row[method] = dict(ids=[e["id"] for e in selected], metrics=metrics)
        row["lexical_delta"] = (row["executor"]["metrics"]["lexical_facet_coverage"] -
                                row["baseline"]["metrics"]["lexical_facet_coverage"])
        pairs.append(row)
    if expected:
        raise ValueError("Missing paired trials")
    return sorted(pairs, key=lambda row: (row["case_id"], row["repeat"]))


def _save(folder, record):
    tmp = folder / "manifest.tmp"
    tmp.write_text(json.dumps(record, indent=2, allow_nan=False), encoding="utf8")
    tmp.replace(folder / "manifest.json")


def execute(base, spec, *, previous=None, identity=None, cancelled=None, project=None):
    spec = ExperimentSpec.model_validate(spec)
    identity = identity or uuid4().hex
    if not re.fullmatch("[a-f0-9]{32}", identity):
        raise ValueError("Invalid attempt ID")
    folder = Path(base).resolve() / identity
    folder.mkdir(parents=True)
    record = dict(attempt_id=folder.name, parent=previous and previous["attempt_id"],
                  started=datetime.now(timezone.utc).isoformat(), status="running", human_review="pending")
    _save(folder, record)
    try:
        try:
            record["git_head"] = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=ROOT, timeout=5, text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.SubprocessError):
            record["git_head"] = None
        if project:
            run, cases = project
            (folder / 'run.json').write_bytes(run.model_dump_json().encode())
            sources = dict(license='unknown', license_url=None, cases=cases,
                           papers=[p.document.source.id for p in run.papers])
            (folder / 'sources.json').write_bytes(json.dumps(sources).encode())
        binding = inputs(spec, folder) if project else inputs(spec)
        record["inputs"] = binding
        if previous and binding != previous["inputs"]:
            record["status"] = "inputs_changed"
            record["diagnostics"] = input_changes(previous["inputs"], binding)
        else:
            if cancelled is None:
                _worker(folder, spec)
            else:
                _worker(folder, spec, cancelled)
            if sum(f.stat().st_size for f in folder.iterdir()) > MAX_BYTES:
                raise ValueError("Output exceeds 32 MiB")
            raw = (folder / "results.json").read_bytes()
            pairs = normalize(json.loads(raw), spec, binding, folder / 'run.json' if project else CORPUS)
            if (inputs(spec, folder) if project else inputs(spec)) != binding:
                raise ValueError("Inputs changed during execution")
            output = digest(pairs)
            status = "completed"
            if previous:
                status = "reproduced" if previous["output_hash"] == output else "mismatch"
                if status == "mismatch":
                    record["diagnostics"] = output_changes(previous["pairs"], pairs)
            record.update(status=status, pairs=pairs, output_hash=output,
                          raw_sha256=hashlib.sha256(raw).hexdigest())
    except CancelledError:
        record["status"] = "cancelled"
    except subprocess.TimeoutExpired:
        record["status"] = "timeout"
    except KeyboardInterrupt:
        record["status"] = "cancelled"
        raise
    except Exception as exc:
        record.update(status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
    finally:
        record["finished"] = datetime.now(timezone.utc).isoformat()
        _save(folder, record)
    return record


def replay(base, attempt, *, identity=None, cancelled=None, project=None):
    if not re.fullmatch("[a-f0-9]{32}", attempt):
        raise ValueError("Invalid attempt identifier")
    folder = Path(base) / attempt
    prior = json.loads((folder / "manifest.json").read_text(encoding="utf8"))
    if prior["attempt_id"] != attempt or prior["status"] not in ("completed", "reproduced"):
        raise ValueError("Select a successful attempt")
    raw = (folder / "results.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != prior["raw_sha256"] or digest(prior["pairs"]) != prior["output_hash"]:
        raise ValueError("Prior result integrity check failed")
    return execute(base, ExperimentSpec.model_validate(prior["inputs"]["config"]), previous=prior, identity=identity, cancelled=cancelled, project=project)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path, default=DEFAULT)
    action = cli.add_mutually_exclusive_group()
    action.add_argument("--replay")
    action.add_argument("--repeats", type=int, default=1)
    args = cli.parse_args()
    record = replay(args.output, args.replay) if args.replay else execute(args.output, ExperimentSpec(repeats=args.repeats))
    print(json.dumps({k:v for k,v in record.items() if k not in ("inputs","pairs")}, indent=2))
    return 0 if record["status"] in ("completed", "reproduced") else 1


if __name__ == "__main__":
    raise SystemExit(main())
