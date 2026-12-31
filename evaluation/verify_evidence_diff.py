"""Verify an exported replay difference against local artifacts without launching a worker."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re

from schemas.experiment_run import ExperimentSpec
from schemas.research import ResearchRun
from services import experiment_runner as runner
from services.experiment_diagnostics import evidence_changes, output_changes


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def _number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite number")
    # Browser JSON exports serialize integral floats without the decimal point.
    return int(number) if number.is_integer() else number


def _read(path, label, errors):
    try:
        with path.open("rb") as stream:
            raw = stream.read(runner.MAX_BYTES + 1)
        if len(raw) > runner.MAX_BYTES:
            errors.append(f"{label}: exceeds 32 MiB")
            return None
        obj = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique, parse_constant=_number)
        if not isinstance(obj, dict):
            raise ValueError()
        return raw, obj
    except FileNotFoundError:
        errors.append(f"{label}: missing")
    except OSError:
        errors.append(f"{label}: unreadable")
    except (ValueError, RecursionError):
        errors.append(f"{label}: invalid JSON object")
    return None


def _equal(a, b):
    # Compare JSON types strictly while tolerating 1 vs 1.0.
    def canonical(value):
        return runner.digest(json.loads(json.dumps(value, allow_nan=False), parse_float=_number))
    return canonical(a) == canonical(b)


def verify(report_path, root, corpus=None):
    errors = []
    result = dict(status="invalid", errors=errors)
    report_path, root = Path(report_path), Path(root).resolve()
    exported = _read(report_path, "diff.json", errors)
    if not exported:
        return result
    report = exported[1]
    ids = [report.get(k) for k in ("original", "replay")]
    if not all(isinstance(i, str) and re.fullmatch("[0-9a-f]{32}", i) for i in ids) or ids[0] == ids[1]:
        errors.append("diff.json: invalid attempt identifiers")
        return result
    original, replay = ids
    result.update(original=original, replay=replay)

    def artifact(identity, filename):
        label = f"{identity}/{filename}"
        path = root / identity / filename
        try:
            if not path.resolve().is_relative_to(root):
                errors.append(f"{label}: outside artifact directory")
                return None
        except (RuntimeError, OSError):
            errors.append(f"{label}: unreadable")
            return None
        return _read(path, label, errors)

    manifests, outputs = {}, {}
    for role, identity in zip(("original", "replay"), ids):
        manifest = artifact(identity, "manifest.json")
        output = artifact(identity, "results.json")
        if manifest:
            m = manifests[identity] = manifest[1]
            valid = (m.get("status") in ("completed", "reproduced") if role == "original"
                     else m.get("status") == "mismatch" and m.get("parent") == original)
            if not valid or m.get("attempt_id") != identity:
                errors.append(f"{identity}/manifest.json: invalid status or lineage")
        if output:
            raw, outputs[identity] = output
            sha = hashlib.sha256(raw).hexdigest()
            if sha != report.get(role + "_sha256"):
                errors.append(f"{identity}/results.json: digest mismatch with diff.json")
            if manifest and sha != m.get("raw_sha256"):
                errors.append(f"{identity}/manifest.json: digest mismatch with results.json")

    provenance = outputs.get(original, {}).get("provenance")
    demo = isinstance(provenance, dict) and provenance.get("corpus") == runner.CORPUS.relative_to(runner.ROOT).as_posix()
    label = f"{original}/run.json"
    if corpus is not None:
        snapshot = _read(Path(corpus), "corpus", errors)
        label = "corpus"
    elif demo:
        snapshot = _read(runner.CORPUS, "demo/run.json", errors)
        label = "demo/run.json"
    else:
        snapshot = artifact(original, "run.json")
    if not snapshot:
        return result
    text = snapshot[0].decode("utf8").replace("\r\n", "\n").replace("\r", "\n")
    if hashlib.sha256(text.encode()).hexdigest() != report.get("corpus"):
        errors.append(f"{label}: digest mismatch")
    if errors:
        return result
    try:
        run = ResearchRun.model_validate_json(text)
    except ValueError:
        errors.append(f"{label}: invalid research snapshot")
        return result

    pairs = {}
    malformed = (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError, OverflowError)
    try:
        if runner.digest(manifests[original]["inputs"]) != runner.digest(manifests[replay]["inputs"]):
            errors.append("manifest.json: original and replay inputs differ")
        for identity in ids:
            m, output = manifests[identity], outputs[identity]
            try:
                binding = m["inputs"]
                spec = ExperimentSpec.model_validate(binding["config"])
                if (binding["corpus"] != report["corpus"] or output["repeats"] != spec.repeats
                        or output["provenance"]["corpus_sha256"] != binding["corpus"]
                        or output["provenance"]["sources_sha256"] != binding["sources"]
                        or runner.digest(output["cases"]) != binding["cases"]):
                    raise ValueError()
                rows = runner.validate_trials(output, spec, run)
                if runner.digest(rows) != m["output_hash"] or runner.digest(m["pairs"]) != m["output_hash"]:
                    raise ValueError()
                pairs[identity] = rows
            except malformed:
                errors.append(f"{identity}/results.json or manifest.json: invalid inputs, selections or metrics")
        if errors:
            return result
        old, new = pairs[original], pairs[replay]
        if runner.digest(old) == runner.digest(new):
            errors.append("results.json: no replay mismatch")
        expected = dict(cases=outputs[original]["cases"], diagnostics=output_changes(old, new),
                        evidence=evidence_changes(run, old, new))
        for key, value in expected.items():
            if not _equal(report.get(key), value):
                errors.append(f"diff.json: {key} mismatch")
        if report.keys() - (expected.keys() | {"original","replay","corpus","original_sha256","replay_sha256"}):
            errors.append("diff.json: unexpected fields")
        if not errors:
            result.update(status="verified", evidence_changes=len(expected["evidence"]))
    except malformed:
        errors.append("manifest.json or diff.json: malformed comparison data")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--root", type=Path, required=True, help="Directory containing both attempt folders")
    parser.add_argument("--corpus", type=Path, help="Explicit saved run.json")
    args = parser.parse_args()
    result = verify(args.report, args.root, args.corpus)
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
