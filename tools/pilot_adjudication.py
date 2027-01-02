"""Prepare and verify one offline pilot adjudication. No retrieval or scoring."""
import argparse
import json
from pathlib import Path

from tools.annotation_preflight import checked_inputs, digest, read


def draft(corpus, questions, batch, reviewers, number):
    report, templates, copies, freeze = checked_inputs(corpus, questions, batch, reviewers)
    if not 1 <= number <= report["counts"]["questions"]:
        raise ValueError("Invalid question number.")
    index = number - 1
    if any(report[k][index]["pending"] for k in ("papers", "evidence")):
        raise ValueError("Both reviewers must finish this question first.")
    papers, evidence = templates["papers"], templates["evidence"]
    case = evidence["cases"][index]["case"]
    conflicts = []
    votes = {}
    for kind, sheets in copies.items():
        votes[kind] = [s["cases"][index]["relevant"] for s in sheets]
        for key in report[kind][index]["disagreements"]:
            quote = evidence["evidence"][key] if kind == "evidence" else None
            source_id = quote["source_id"] if quote else key
            conflicts.append(dict(kind=kind, item=key, source_id=source_id,
                                  source=papers["sources"][source_id], quote=quote,
                                  relevant=None, reason=""))
    return dict(freeze=freeze, number=number,
                question=case["question"], subquestions=case["subquestions"],
                reviewers=[s["reviewer"] for s in copies["papers"]], votes_digest=digest(votes),
                adjudicator="", conflicts=conflicts), votes


def resolve(expected, votes, completed):
    if not isinstance(completed, dict):
        raise ValueError("Invalid adjudication.")
    name = completed.get("adjudicator")
    if not isinstance(name, str) or not name.strip() or name.strip().casefold() in {
            r.strip().casefold() for r in expected["reviewers"]}:
        raise ValueError("A distinct adjudicator is required.")
    rows = completed.get("conflicts")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("Invalid conflict list.")
    clean = [dict(row, relevant=None, reason="") for row in rows]
    if digest(dict(completed, adjudicator="", conflicts=clean)) != digest(expected):
        raise ValueError("Inputs or conflict list changed. Prepare a new draft.")
    if digest(votes) != expected["votes_digest"]:
        raise ValueError("Votes changed.")
    decisions = {}
    for row in rows:
        if type(row.get("relevant")) is not bool or not isinstance(row.get("reason"), str) or not row["reason"].strip():
            raise ValueError("Each conflict requires a boolean decision and a reason.")
        decisions[row["kind"], row["item"]] = row["relevant"]
    result = {}
    for kind, (left, right) in votes.items():
        result[kind] = {}
        for key, value in left.items():
            if type(value) is not bool or type(right[key]) is not bool:
                raise ValueError("Unfinished votes.")
            result[kind][key] = value if value == right[key] else decisions[kind, key]
    return dict(pilot_only=True, audit=completed, original_votes=votes, resolved=result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("corpus", "questions", "batch", "first", "second", "output"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--question", required=True, type=int)
    parser.add_argument("--completed", type=Path)
    args = parser.parse_args()
    try:
        packet, votes = draft(args.corpus, args.questions, args.batch, [args.first, args.second], args.question)
        result = resolve(packet, votes, read(args.completed)) if args.completed else packet
        with args.output.open("x", encoding="utf8") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
        print(f"Question {args.question}, conflicts {len(packet['conflicts'])}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Adjudication failed: {exc}\n")


if __name__ == "__main__":
    main()
