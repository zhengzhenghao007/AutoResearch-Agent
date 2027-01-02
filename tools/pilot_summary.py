"""Aggregate pilot workload without exposing reviewer names, notes or paper contents."""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from tools.annotation_preflight import checked_inputs
from tools.pilot_annotation import FILES

KINDS = dict(zip(FILES, ("papers", "evidence")))


def timings(folder, templates):
    path = folder / "notes.jsonl"
    groups = defaultdict(list)
    if not path.exists():
        return groups
    with path.open(encoding="utf8") as log:
        for line, raw in enumerate(log, 1):
            try:
                event = json.loads(raw)
                kind = KINDS[event["sheet"]]
                number, seconds = event["question"], event["seconds"]
                cases = templates[kind]["cases"]
                if (type(number) is not int or not 1 <= number <= len(cases)
                        or event["item"] not in cases[number - 1]["relevant"]
                        or event["choice"] not in ("y", "n", "?")
                        or type(seconds) not in (float, int) or not math.isfinite(seconds) or seconds < 0):
                    raise ValueError
            except (KeyError, TypeError, ValueError, OverflowError):
                raise ValueError(f"Invalid annotation log at line {line}") from None
            groups[kind, number].append(event)
    return groups


def workload(votes, events):
    latest = {e["item"]: e["choice"] for e in events}
    timed = sum(v is not None and latest.get(k) == ("y" if v else "n") for k, v in votes.items())
    return dict(completed=sum(v is not None for v in votes.values()), timed_completed=timed,
                deferred_events=sum(e["choice"] == "?" for e in events),
                recorded_seconds=round(math.fsum(e["seconds"] for e in events), 2) if events else None)


def summary(report, copies, logs):
    result = []
    for i in range(report["counts"]["questions"]):
        question = dict(question=i + 1, ready_for_adjudication=True)
        for kind in KINDS.values():
            row = report[kind][i]
            paired = row["total"] - row["pending"]
            conflicts = len(row["disagreements"])
            question[kind] = dict(total=row["total"], paired=paired, pending=row["pending"],
                                  conflicts=conflicts, disagreement_rate=conflicts / paired if paired else None,
                                  reviewers=[workload(sheet["cases"][i]["relevant"], log[kind, i + 1])
                                             for sheet, log in zip(copies[kind], logs, strict=True)])
            if row["pending"]:
                question["ready_for_adjudication"] = False
        result.append(question)
    return dict(pilot_only=True, questions=result)


def summarize(corpus, questions, batch, reviewers):
    report, templates, copies, _ = checked_inputs(corpus, questions, batch, reviewers)
    return summary(report, copies, [timings(folder, templates) for folder in reviewers])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "questions", "batch"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--reviewers", type=Path, nargs=2, required=True)
    try:
        print(json.dumps(summarize(**vars(parser.parse_args())), indent=2, allow_nan=False))
    except (OSError, ValueError, TypeError, KeyError, OverflowError) as exc:
        parser.exit(1, f"Pilot summary failed: {exc}\n")
