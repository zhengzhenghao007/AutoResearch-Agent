"""Opt-in P7 check. Only public demo metadata and one matching arXiv PDF."""
import argparse
import json
from tempfile import TemporaryDirectory

from schemas.paper_acquisition import AcquisitionRequest
from schemas.research_tasks import ResearchTaskCreate
from services.arxiv_identity import recognized_arxiv_identifier
from services.paper_acquisition import acquire, import_acquired
from services.research_store import ResearchStore
from services.research_supplement import SupplementRequest, supplement
from services.research_tasks import ResearchTaskExecutor
from workflow.evidence_workflow import EvidenceWorkflow

TITLE = "Attention Is All You Need"
QUERY = f'ti:"{TITLE}"'


def check(root, *, approved=False):
    flow = EvidenceWorkflow(store=ResearchStore(root))
    rid = flow.create(QUERY).id
    ex = ResearchTaskExecutor(flow.store)
    task = ex.create(rid, ResearchTaskCreate(question=QUERY, subquestions=[QUERY]))
    for _ in task.steps:
        task = ex.next(rid, task.id)
    result = dict(stage="offline", initial=task.status)
    if task.status != "incomplete" or not approved:
        return result
    request = SupplementRequest(approved=approved, source_sha256=task.source_sha256,
                                query=QUERY, sources=["arxiv"], limit=5)
    batch = supplement(flow.store, rid, task.id, request)
    source = batch.sources[0]
    hit = next((h for h in source.hits if h.title.casefold().strip() == TITLE.casefold()
                and (recognized_arxiv_identifier(h.pdf_url) or "").split("v")[0] == "1706.03762"), None)
    result.update(stage="search", provider=source.status, candidates=len(source.hits), matched=hit is not None)
    if hit is None:
        return result
    selection = AcquisitionRequest(selections=[dict(batch_id=batch.id, source="arxiv", source_id=hit.source_id)])
    item = acquire(flow.store, rid, selection)[0]
    result.update(stage="download", download=item.status)
    if item.status != "downloaded":
        return result
    run = import_acquired(flow, rid, item.id)
    paper = run.papers[0]
    ids = {e.id for e in paper.evidence}
    result.update(stage="import", pages=len(paper.document.pages), extracts=len(ids))
    preview = ex.preview_replan(rid, task.id)
    if not preview.questions:
        return result
    child = ex.apply_replan(rid, task.id, preview.token)
    for _ in child.steps:
        child = ex.next(rid, child.id)
    used = {eid for step in child.steps if step.result for eid in step.result.evidence_ids}
    result.update(stage="replan", status=child.status, citations=len(used),
                  verified=bool(used) and used <= ids and child.status == "completed"
                  and ex.get(rid, task.id).status == "stale")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-arxiv", action="store_true", help="Authorize one search and at most one matching PDF")
    args = parser.parse_args()
    with TemporaryDirectory() as root:
        result = check(root, approved=args.allow_arxiv)
    print(json.dumps(result))
    return 0 if (result.get("verified") if args.allow_arxiv else result["initial"] == "incomplete") else 1


if __name__ == "__main__":
    raise SystemExit(main())
