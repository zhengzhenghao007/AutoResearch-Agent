"""Check frozen annotation packets offline. Never retrieve, score or write reviewer files."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from evaluation.joint_acceptance import accept
from services.experiment_runner import digest


def read(path):
    return json.loads(path.read_bytes())


def validate(template, sheet):
    reviewer = sheet.get("reviewer") if isinstance(sheet, dict) else None
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("Expected a named reviewer.")
    rows = sheet.get("cases")
    if not isinstance(rows, list) or len(rows) != len(template["cases"]):
        raise ValueError("Question count changed.")
    normalized = []
    for row, original in zip(rows, template["cases"]):
        votes = row.get("relevant") if isinstance(row, dict) else None
        if not isinstance(votes, dict) or votes.keys() != original["relevant"].keys():
            raise ValueError("Annotation IDs changed.")
        if any(v is not None and type(v) is not bool for v in votes.values()):
            raise ValueError("Only boolean or null judgments are valid.")
        normalized.append(dict(row, relevant=original["relevant"]))
    if digest(dict(sheet, reviewer=None, cases=normalized)) != digest(template):
        raise ValueError("Source or question changed.")
    return reviewer.strip().casefold()


def compare(template, sheets):
    if len(sheets) != 2 or len({validate(template, s) for s in sheets}) != 2:
        raise ValueError("Two different reviewers required.")
    results = []
    for n, (a, b) in enumerate(zip(*(s["cases"] for s in sheets)), 1):
        left, right = a["relevant"], b["relevant"]
        both = [k for k in left if left[k] is not None and right[k] is not None]
        results.append(dict(question=n, total=len(left), pending=len(left)-len(both),
                            disagreements=[k for k in both if left[k] != right[k]]))
    return results


def checked_inputs(corpus, questions, batch, reviewers):
    frozen = read(batch / "freeze.json")
    with TemporaryDirectory() as tmp:
        actual = accept(Path(tmp), corpus=corpus, questions=read(questions),
                        repeats=frozen["config"]["repeats"], prepare_only=True)
        if digest(actual) != digest(frozen):
            raise ValueError("Frozen corpus, questions, settings or code changed.")
        result = dict(counts=actual["counts"], frozen=True)
        templates, copies = {}, {}
        identities = None
        for key, name in (("papers", "paper-labels.json"), ("evidence", "reference-labels.json")):
            template = read(Path(tmp) / name)
            if digest(template) != digest(read(batch / name)):
                raise ValueError("Original blank sheet changed.")
            templates[key] = template
            if reviewers:
                sheets = [read(folder / name) for folder in reviewers]
                copies[key] = sheets
                result[key] = compare(template, sheets)
                names = [s["reviewer"].strip().casefold() for s in sheets]
                if identities is not None and names != identities:
                    raise ValueError("Reviewer identity differs between sheets.")
                identities = names
        return result, templates, copies, digest(frozen)


def check(corpus, questions, batch, reviewers):
    return checked_inputs(corpus, questions, batch, reviewers)[0]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "questions", "batch"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--reviewers", type=Path, nargs=2)
    args = parser.parse_args()
    try:
        print(json.dumps(check(**vars(args)), indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Preflight failed: {exc}\n")
