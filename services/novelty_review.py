"""Offline lexical screening of proposed contributions against saved quotations."""
from datetime import datetime, timezone
import re
from typing import Annotated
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
    queries = {k: terms(v) for k, v in proposal.model_dump().items() if v}
    if not queries or not all(queries.values()):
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
        for dimension, wanted in queries.items():
            e, words = max(passages, key=lambda pair: len(pair[1] & wanted))
            overlap = sorted(words & wanted)
            score += len(overlap) / len(wanted)
            fields[dimension] = dict(id=e.id, page=e.page, quote=e.quote, terms=overlap) if overlap else None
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
