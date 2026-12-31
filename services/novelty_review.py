"""Offline lexical screening of proposed contributions against saved quotations."""
from datetime import datetime, timezone
import re
from typing import Annotated, Literal
import json
import sqlite3
from contextlib import closing
from pydantic import Field
from schemas.research import Contract
from services.arxiv_identity import recognized_arxiv_identifier
from services.evidence_review import review_paper
from services.research_investigation import STOPWORDS
from services.research_tasks import source_hash

Text = Annotated[str, Field(max_length=500)]


class Proposal(Contract):
    problem: Text = ""
    method: Text = ""
    aliases: list[Annotated[str, Field(min_length=1, max_length=150)]] = Field(default_factory=list, max_length=8)
    dataset: Text = ""
    metric: Text = ""
    conditions: Text = ""


def terms(text):
    result = set()
    for word in re.findall(r"[a-z0-9]+|[一-鿿]+", text.casefold()):
        if re.fullmatch(r"[一-鿿]+", word):
            result.update(word[i:i+2] for i in range(len(word)-1))
        elif len(word) > 1 and word not in STOPWORDS and word not in {"the", "and", "of", "for", "in", "to", "on", "an", "is", "by", "or"}:
            result.add(word)
    return result


def review(run, proposal):
    if proposal.aliases and not proposal.method:
        raise ValueError("Provide a proposed method before adding aliases.")
    queries = {k: [(v, terms(v))] for k, v in proposal.model_dump(exclude={"aliases"}).items() if v}
    if proposal.aliases:
        queries["method"].extend((a, terms(a)) for a in proposal.aliases)
    if not queries or any(not words for options in queries.values() for _, words in options):
        raise ValueError("Enter meaningful search terms in each nonempty field.")
    ranked, excluded, partial = [], [], []
    for paper in run.papers:
        doc = paper.document
        src = doc.source
        if not paper.evidence or not review_paper(paper).approved:
            excluded.append(src.id)
            continue
        if doc.truncated or doc.ocr_pages:
            partial.append(src.id)
        passages = [(e, terms(e.quote)) for e in paper.evidence]
        fields, score = {}, 0
        for dimension, options in queries.items():
            _, label, wanted, e, words = max(
                ((len(words & wanted) / len(wanted), label, wanted, e, words)
                 for label, wanted in options for e, words in passages), key=lambda x: x[0])
            overlap = sorted(words & wanted)
            score += len(overlap) / len(wanted)
            fields[dimension] = dict(matched_query=label, id=e.id, page=e.page, quote=e.quote, terms=overlap) if overlap else None
        if score:
            arxiv = recognized_arxiv_identifier(src.uri)
            ranked.append((score, src, re.sub(r"v[0-9]+$", "", arxiv) if arxiv else None, fields))
    papers, hashes, identifiers = [], set(), set()
    for _, src, identifier, fields in sorted(ranked, key=lambda row: (-row[0], row[1].id)):
        if src.sha256 in hashes or (identifier and identifier in identifiers):
            continue
        hashes.add(src.sha256)
        if identifier:
            identifiers.add(identifier)
        papers.append(dict(source_id=src.id, title=src.title, fields=fields))
    usable = len(run.papers) - len(excluded)
    return dict(run_id=run.id, snapshot=source_hash(run), searched_at=datetime.now(timezone.utc),
                proposal=proposal, novelty="unverified", status="matches" if papers else
                ("no_match" if usable else "insufficient"), searched=usable, excluded=excluded,
                partial=partial, duplicates=len(ranked)-len(papers), total=len(papers), papers=papers[:10])


class Annotation(Contract):
    proposal: Proposal
    snapshot: str = Field(pattern=r"^[a-f0-9]{64}$")
    source_id: str
    evidence_id: str
    field: Literal["problem", "method", "dataset", "metric", "conditions"]
    verdict: Literal["overlap", "difference", "counterexample", "uncertain"]
    note: str = Field(min_length=1, max_length=2000)


def _database(store):
    db = sqlite3.connect(store.root / "novelty.sqlite3", timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS notes(run_id TEXT NOT NULL, data TEXT NOT NULL)")
    return db


def save_annotation(store, run_id, annotation):
    run = store.load(run_id)
    report = review(run, annotation.proposal)
    if report["snapshot"] != annotation.snapshot:
        raise ValueError("Sources changed. Search again before saving.")
    paper = next((p for p in report["papers"] if p["source_id"] == annotation.source_id), None)
    hit = paper and paper["fields"].get(annotation.field)
    if not hit or hit["id"] != annotation.evidence_id:
        raise ValueError("Passage does not match this comparison.")
    record = dict(**annotation.model_dump(), passage=hit, title=paper["title"],
                  saved_at=report["searched_at"].isoformat(), searched=report["searched"],
                  total=report["total"], excluded=report["excluded"], partial=report["partial"])
    with closing(_database(store)) as db, db:
        db.execute("INSERT INTO notes VALUES(?,?)", (run_id, json.dumps(record, ensure_ascii=False)))
    return record


def history(store, run_id):
    snapshot = source_hash(store.load(run_id))
    with closing(_database(store)) as db:
        rows = db.execute("SELECT data FROM notes WHERE run_id=? ORDER BY rowid DESC LIMIT 50", (run_id,))
        return [dict(item, stale=item["snapshot"] != snapshot) for item in map(lambda r: json.loads(r[0]), rows)]


DIRECTIONS = {
    "insufficient": "Add readable full texts and verify their quotations before comparing.",
    "no_match": "Try alternative terms and search other databases. A missing match is not a research gap.",
    "needs_review": "Read the matched passages and record whether the proposed contribution differs.",
    "uncertain": "Check the full methods and assumptions before deciding whether these studies are comparable.",
    "overlap": "Cite the earlier work and narrow the contribution to a specific change or replication.",
    "hypothesis": "Test the proposed difference against the cited baseline under the same conditions.",
    "conflict": "Reconcile the overlap and difference notes. Separate changes in scope from changes in method.",
    "counterexample": "Check the counterexample first. Restrict or withdraw the claim if the same conditions apply.",
}


def _assessment(verdicts, matched, searched):
    if not searched:
        return "insufficient"
    if not matched:
        return "no_match"
    if "counterexample" in verdicts:
        return "counterexample"
    if {"overlap", "difference"} <= verdicts:
        return "conflict"
    if "overlap" in verdicts:
        return "overlap"
    if "uncertain" in verdicts:
        return "uncertain"
    return "hypothesis" if "difference" in verdicts else "needs_review"


def gap_report(store, run_id, proposal):
    """Only use notes that still bind to the exact proposal and displayed passage."""
    report = review(store.load(run_id), proposal)
    fields = {k: v for k, v in proposal.model_dump(exclude={"aliases"}).items() if v}
    matches = {(paper["source_id"], key, hit["id"]): hit for paper in report["papers"]
               for key, hit in paper["fields"].items() if hit}
    refs = {k: [] for k in fields}
    with closing(_database(store)) as db:
        for (data,) in db.execute("SELECT data FROM notes WHERE run_id=? ORDER BY rowid DESC", (run_id,)):
            note = json.loads(data)
            if note["snapshot"] != report["snapshot"] or note["proposal"] != proposal.model_dump():
                continue
            key = note["source_id"], note["field"], note["evidence_id"]
            if key not in matches or matches[key] != note["passage"]:
                continue
            refs[note["field"]].append({k: note[k] for k in
                ("source_id", "evidence_id", "verdict", "note", "saved_at")})
    gaps = {}
    for field, value in fields.items():
        matched = sum(k == field for _, k, _ in matches)
        status = _assessment({r["verdict"] for r in refs[field]}, matched, report["searched"])
        gaps[field] = dict(proposed=value, status=status, direction=DIRECTIONS[status],
                           matched=matched, references=refs[field])
    return dict(report, gaps=gaps)
