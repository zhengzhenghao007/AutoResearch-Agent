"""Offline Recall@10 evaluation of local related-work retrieval."""
import argparse
import json
import re
from pathlib import Path
from statistics import fmean

from schemas.research import ResearchRun
from services.arxiv_identity import recognized_arxiv_identifier
from services.novelty_review import Proposal, review
from services.research_tasks import source_hash

DEFAULT = Path(__file__).resolve().parents[1] / "examples/conformal-prediction/outputs/run.json"
CASES = {
    "missing": Proposal(problem="missing values", method="conformal prediction"),
    "robust": Proposal(method="robust CP", aliases=["probabilistically robust conformal prediction"]),
    "uncertainty": Proposal(problem="epistemic uncertainty", metric="conformal scores"),
}


def recall(ranked, gold):
    return len(set(ranked[:10]) & gold) / len(gold) if gold else None


def packet(run, proposals=CASES):
    sources, hashes, arxiv = {}, set(), set()
    for paper in run.papers:
        src = paper.document.source
        identifier = re.sub(r"v[0-9]+$", "", recognized_arxiv_identifier(src.uri) or "")
        if src.id in sources or src.sha256 in hashes or (identifier and identifier in arxiv):
            raise ValueError("Deduplicate paper versions before preparing gold labels.")
        hashes.add(src.sha256)
        arxiv.add(identifier)
        sources[src.id] = dict(title=src.title, uri=src.uri)
    if not sources:
        raise ValueError("Evaluation requires a nonempty corpus.")
    return dict(version=1, snapshot=source_hash(run), reviewer=None, sources=sources,
                cases=[dict(id=name, proposal=q.model_dump(), relevant=dict.fromkeys(sources))
                       for name, q in proposals.items()])


def evaluate(run, data, proposals=CASES):
    expected = packet(run, proposals)
    if not isinstance(data, dict) or set(data) != set(expected):
        raise ValueError("Invalid review packet.")
    reviewer = data["reviewer"]
    if reviewer is not None and (not isinstance(reviewer, str) or not reviewer.strip()):
        raise ValueError("Invalid reviewer.")
    cases = data["cases"]
    if not isinstance(cases, list) or len(cases) != len(proposals):
        raise ValueError("Case set changed.")
    rows = []
    for case, original in zip(cases, expected["cases"]):
        labels = case.get("relevant") if isinstance(case, dict) else None
        if not isinstance(labels, dict) or labels.keys() != original["relevant"].keys():
            raise ValueError("Incomplete or unknown source set.")
        if any(v is not None and (type(v) is not bool or not reviewer) for v in labels.values()):
            raise ValueError("Labels require a reviewer and true, false or null.")
        original["relevant"] = labels
    expected["reviewer"] = reviewer
    if expected != data:
        raise ValueError("Corpus, snapshot or proposal changed.")
    for case in cases:
        result = review(run, proposals[case["id"]])
        ranked = [p["source_id"] for p in result["papers"]]
        labels = case["relevant"]
        gold = {sid for sid, value in labels.items() if value}
        pending = sum(value is None for value in labels.values())
        status = "pending" if pending else "no_positives" if not gold else "scored"
        rows.append(dict(id=case["id"], status=status, pending=pending, ranked=ranked,
                         retrieval_status=result["status"], excluded=result["excluded"],
                         missed=sorted(gold - set(ranked[:10])) if not pending else None,
                         recall_at_10=recall(ranked, gold) if not pending else None))
    scores = [row["recall_at_10"] for row in rows if row["status"] == "scored"]
    complete = not any(row["pending"] for row in rows)
    return dict(snapshot=expected["snapshot"], reviewer=reviewer, corpus_size=len(run.papers),
                scored_cases=len(scores), macro_recall_at_10=fmean(scores) if scores and complete else None,
                novelty="unverified", cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=DEFAULT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", type=Path)
    mode.add_argument("--labels", type=Path)
    args = parser.parse_args()
    run = ResearchRun.model_validate_json(args.corpus.read_text(encoding="utf-8-sig"))
    if args.prepare:
        with args.prepare.open("x", encoding="utf8") as out:
            json.dump(packet(run), out, ensure_ascii=False, indent=2)
        return
    data = json.loads(args.labels.read_text(encoding="utf-8-sig")) if args.labels else packet(run)
    print(json.dumps(evaluate(run, data), indent=2))


if __name__ == "__main__":
    main()
