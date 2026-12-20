"""Offline blind review of evaluate_research_tasks reports."""
import argparse
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, TypeAdapter

METHODS = ("baseline", "executor")


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    verdict: Literal["support", "partial", "contradiction", "unrelated", "unclear"] | None
    reviewer: str | None
    reason: str | None


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def key(case, evidence):
    return digest([case, evidence["source_id"], evidence["page"], evidence["quote"]])


def blind(report):
    cases = {c["id"]: c for c in report["cases"]}
    if len(cases) != len(report["cases"]):
        raise ValueError("Duplicate question")
    items = {}
    bindings = set()
    for trial in report["trials"]:
        case = cases[trial["case_id"]]
        for method in METHODS:
            for e in trial[method]["selected"]:
                uid = key(case["id"], e)
                bindings.add((uid, e['id']))
                items[uid] = dict(uid=uid, question=case["question"], subquestions=case["subquestions"],
                                  source_id=e["source_id"], page=e["page"], quote=e["quote"],
                                  reviewer=None, verdict=None, reason=None)
    ordered = [items[k] for k in sorted(items)]
    corpus = report["provenance"]["corpus_sha256"]
    return dict(rubric_version=1, corpus_sha256=corpus,
                snapshot_hash=digest([corpus, cases, ordered, sorted(bindings)]), items=ordered)


def labels_for(report, packet):
    expected = blind(report)
    if not isinstance(packet, dict) or not isinstance(packet.get("items"), list):
        raise ValueError("Invalid packet")
    labels = {}
    clean = []
    for item in packet["items"]:
        if not isinstance(item, dict):
            raise ValueError("Invalid review item")
        row = item.copy()
        label = Label.model_validate({k: row.pop(k) for k in Label.model_fields if k in row})
        if label.verdict is not None:
            if not (label.reviewer or "").strip() or not (label.reason or "").strip():
                raise ValueError("A verdict requires reviewer and reason")
            labels[row.get("uid")] = label.verdict
        clean.append(dict(row, reviewer=None, reason=None, verdict=None))
    if digest(dict(packet, items=clean)) != digest(expected):
        raise ValueError("Stale or modified review packet")
    return labels


def score(report, packet, gold=None):
    labels = labels_for(report, packet)
    gold = TypeAdapter(dict[str, list[str]]).validate_python({} if gold is None else gold, strict=True)
    if gold.keys() - {c["id"] for c in report["cases"]}:
        raise ValueError("Unknown gold question")
    rows = []
    for trial in report["trials"]:
        case = trial["case_id"]
        targets = set(gold.get(case, []))
        for method in METHODS:
            selected = trial[method]["selected"]
            ids = {key(case, e) for e in selected}
            judgments = [labels[k] for k in ids if k in labels]
            decided = len(judgments) - judgments.count("unclear")
            hits = targets & {e["id"] for e in selected[:6]}
            rows.append(dict(case_id=case, repeat=trial["repeat"], method=method,
                             unique=len(ids), reviewed=len(judgments), unclear=judgments.count("unclear"),
                             coverage=len(judgments)/len(ids) if ids else None,
                             strict_support=judgments.count("support")/decided if decided else None,
                             recall_at_6=len(hits)/len(targets) if targets else None))
    return rows


def summarize(rows):
    """Average repeats within a question before averaging across questions."""
    from collections import defaultdict
    from statistics import fmean

    pairs = defaultdict(dict)
    for row in rows:
        group = pairs[row["case_id"], row["repeat"]]
        method = row["method"]
        if method not in METHODS or method in group:
            raise ValueError("Unknown or duplicate method in trial")
        group[method] = row

    def macro(values):
        return dict(mean=fmean(fmean(v) for v in values.values()) if values else None,
                    questions=len(values), observations=sum(map(len, values.values())))

    summary = {}
    for metric in ("coverage", "strict_support", "recall_at_6"):
        series = {name: defaultdict(list) for name in (*METHODS, "paired_delta")}
        for (case, _), group in pairs.items():
            for method, row in group.items():
                if row[metric] is not None:
                    series[method][case].append(row[metric])
            if not all(m in group and group[m][metric] is not None for m in METHODS):
                continue
            if metric == "strict_support" and any(r["coverage"] != 1 for r in group.values()):
                continue
            delta = group["executor"][metric] - group["baseline"][metric]
            series["paired_delta"][case].append(delta)
        summary[metric] = {name: macro(values) for name, values in series.items()}
    return summary


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["blind", "score"])
    parser.add_argument("report")
    parser.add_argument("packet")
    parser.add_argument("--gold")
    args = parser.parse_args()
    report = load(args.report)
    if args.action == "blind":
        packet = blind(report)
        with open(args.packet, "x", encoding="utf8") as out:
            json.dump(packet, out, ensure_ascii=False, indent=2)
        return
    packet = load(args.packet)
    gold = load(args.gold) if args.gold else None
    if gold is not None:
        if gold["snapshot_hash"] != packet["snapshot_hash"]:
            raise ValueError("Stale gold set")
        gold = gold["cases"]
    rows = score(report, packet, gold)
    print(json.dumps(dict(snapshot_hash=packet["snapshot_hash"], rubric_version=1,
                          report_hash=digest(report), packet_hash=digest(packet),
                          gold_hash=digest(gold) if gold is not None else None, summary=summarize(rows), rows=rows), indent=2))


if __name__ == "__main__":
    main()
