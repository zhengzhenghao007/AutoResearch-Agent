"""Dual review and paired regression checks on a common blind evidence pool."""
import argparse
import json


from evaluation.research_quality import Label, blind, digest, labels_for, load, score, summarize


def reconcile(report, first, second, decision=None):
    merged = blind(report)
    packets = [first, second, decision if decision is not None else blind(report)]
    for packet in packets:
        labels_for(report, packet)
    audit = []
    for i, target in enumerate(merged["items"]):
        votes = [{k: p["items"][i][k] for k in Label.model_fields} for p in packets]
        a, b, judge = votes
        names = [v["reviewer"].strip().casefold() for v in votes if v["verdict"]]
        if len(set(names)) != len(names):
            raise ValueError("Reviewers must be distinct for each item")
        status = "pending"
        if a["verdict"] and b["verdict"]:
            if a["verdict"] == b["verdict"]:
                status = "agreed"
                target.update(a)
            else:
                status = "disputed"
        if judge["verdict"]:
            if status != "disputed":
                raise ValueError("Adjudication is only allowed on disagreements")
            target.update(judge)
            status = "resolved"
        audit.append(dict(uid=target["uid"], status=status, votes=votes))
    return merged, audit


def joint(old, new):
    def signature(r):
        trials = [(t["case_id"], t["repeat"]) for t in r["trials"]]
        cases = {c["id"]: c for c in r["cases"]}
        if len(cases) != len(r["cases"]) or len(set(trials)) != len(trials):
            raise ValueError("Duplicate cases or trials")
        if not cases or set(cases) != {k for k, _ in trials}:
            raise ValueError("Incomplete case set")
        return digest([r["provenance"]["corpus_sha256"], cases, sorted(trials)])

    if signature(old) != signature(new):
        raise ValueError("Corpus, questions or repeat sets differ")
    return dict(old, trials=old["trials"] + new["trials"])


def compare(old, new, packet, tolerance):
    if not 0 <= tolerance <= 1:
        raise ValueError("Allowed drop must be between 0 and 1")
    rows = score(joint(old, new), packet)
    split = len(rows) // 2
    result = dict(old_hash=digest(old), new_hash=digest(new), packet_hash=digest(packet),
                  metric="executor.strict_support", allowed_drop=tolerance)
    groups = [rows[:split], rows[split:]]
    missing = [dict(version=version, case_id=r["case_id"], repeat=r["repeat"],
                    reviewed=r["reviewed"], unique=r["unique"],
                    reason="empty" if not r["unique"] else
                           "unreviewed" if r["coverage"] != 1 else "unclear")
               for version, group in zip(("old", "new"), groups) for r in group
               if r["method"] == "executor" and
               (r["coverage"] != 1 or r["strict_support"] is None)]
    if missing:
        return dict(result, status="insufficient", missing=missing, delta=None)
    before, after = [summarize(group)["strict_support"]["executor"]["mean"] for group in groups]
    delta = after - before
    return dict(result, before=before, after=after, delta=delta,
                status="regression" if delta < -tolerance - 1e-12 else "pass")


def save(path, value):
    with open(path, "x", encoding="utf8") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("pool", "compare", "merge"):
        cmd = commands.add_parser(name)
        cmd.add_argument("report")
        cmd.add_argument("other" if name != "merge" else "first")
        if name == "merge":
            cmd.add_argument("second")
            cmd.add_argument("--decision")
            cmd.add_argument("--other")
        cmd.add_argument("packet")
        if name == "compare":
            cmd.add_argument("--allowed-drop", type=float, default=0)
    args = parser.parse_args()
    report = load(args.report)
    if args.action == "merge":
        if args.other:
            report = joint(report, load(args.other))
        packet, log = reconcile(report, load(args.first), load(args.second),
                                load(args.decision) if args.decision else None)
        save(args.packet, packet)
        print(json.dumps(dict(packet_hash=digest(packet), audit=log), indent=2))
    elif args.action == "pool":
        save(args.packet, blind(joint(report, load(args.other))))
    else:
        result = compare(report, load(args.other), load(args.packet), args.allowed_drop)
        print(json.dumps(result, indent=2))
        return {"pass": 0, "regression": 1, "insufficient": 2}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
