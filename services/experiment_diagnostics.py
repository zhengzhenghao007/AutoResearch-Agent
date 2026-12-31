"""Replay differences safe to expose without raw environment details."""
from collections import Counter

from schemas.experiment_run import ExperimentSpec


def input_changes(old, new):
    keys = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
    known = {"config", "corpus", "sources", "cases", "code", "packages", "python", "platform"}
    labels = keys & known
    if keys - known:
        labels.add("other")
    details = {}
    if "packages" in labels:
        labels.remove("packages")
        labels.add("dependencies")
        a, b = old.get("packages", {}), new.get("packages", {})
        details["dependencies"] = dict(added=len(b.keys() - a.keys()), removed=len(a.keys() - b.keys()),
                                       updated=sum(a[k] != b[k] for k in a.keys() & b.keys()))
    if "config" in labels:
        a, b = old.get("config", {}), new.get("config", {})
        details["settings"] = [k for k in ExperimentSpec.model_fields if a.get(k) != b.get(k)]
    return dict(inputs=sorted(labels), **details)


def _selection(old, new):
    details = {}
    if old["ids"] != new["ids"]:
        a, b = Counter(old["ids"]), Counter(new["ids"])
        if a == b:
            details["selection"] = "reordered"
        else:
            details.update(selection="changed", added=sum((b-a).values()), removed=sum((a-b).values()))
    a, b = old["metrics"], new["metrics"]
    fields = sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))
    if fields:
        details["metrics"] = fields
    if "lexical_facet_coverage" in fields:
        details["coverage"] = [m["lexical_facet_coverage"] for m in (a, b)]
    return details


def output_changes(old, new):
    def index(rows):
        return {(r["case_id"], r["repeat"]): r for r in rows}

    before, after = index(old), index(new)
    trials = []
    for key in sorted(before.keys() | after.keys()):
        a, b = before.get(key), after.get(key)
        if a == b:
            continue
        diff = dict(case_id=key[0], repeat=key[1])
        if not a or not b:
            diff["presence"] = "added" if b else "removed"
        else:
            if a["executor_status"] != b["executor_status"]:
                diff["status"] = [a["executor_status"], b["executor_status"]]
            for method in ("baseline", "executor"):
                if a[method] != b[method]:
                    diff[method] = _selection(a[method], b[method])
            if a["lexical_delta"] != b["lexical_delta"]:
                diff["delta"] = [a["lexical_delta"], b["lexical_delta"]]
        trials.append(diff)
    return dict(trials=trials)


def evidence_changes(run, old, new):
    """Match repeated selections by occurrence and report one-based ranks."""
    registry = {e.id: (e, paper.document) for paper in run.papers for e in paper.evidence}

    def ranks(ids):
        counts = Counter()
        positions = {}
        for rank, identity in enumerate(ids, 1):
            counts[identity] += 1
            positions[identity, counts[identity]] = rank
        return positions

    changes = []
    for a, b in zip(old, new, strict=True):
        if (a["case_id"], a["repeat"]) != (b["case_id"], b["repeat"]):
            raise ValueError("Trial sets differ.")
        for method in ("baseline", "executor"):
            before = ranks(a[method]["ids"])
            after = ranks(b[method]["ids"])
            for key in dict.fromkeys([*before, *after]):
                start, end = before.get(key), after.get(key)
                if start == end:
                    continue
                evidence, document = registry[key[0]]
                page = next(p for p in document.pages if p.number == evidence.page and evidence.quote in p.text)
                offset = page.text.index(evidence.quote)
                context = page.text[max(0, offset-160):offset+len(evidence.quote)+160]
                changes.append(dict(case_id=a["case_id"], repeat=a["repeat"], method=method,
                                    change="added" if start is None else "removed" if end is None else "moved",
                                    before=start, after=end, title=document.source.title,
                                    source_sha256=document.source.sha256, context=context, **evidence.model_dump()))
    return changes
