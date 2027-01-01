"""Exercise the live-check entry point without network access."""
import sqlite3

import pytest
from evaluation import check_live_research as probe
from schemas.multi_source_search import SearchHit
from services.multi_source_search import multi_search
from services.research_supplement import supplement


def test_default_never_searches(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "supplement", lambda *a: pytest.fail("unexpected network"))
    assert probe.check(tmp_path) == {"stage": "offline", "initial": "incomplete"}


@pytest.mark.parametrize("scenario", ["timeout", "wrong_id", "wrong_title", "ok"])
def test_probe(tmp_path, monkeypatch, scenario):
    calls = []

    def adapter(provider, query, limit):
        calls.append(provider)
        assert query == probe.QUERY and limit == 5
        if scenario == "timeout":
            from requests import Timeout
            raise Timeout("private details")
        return [SearchHit(source=provider, source_id="paper", rank=1,
                          title="Unrelated" if scenario == "wrong_title" else probe.TITLE,
                          pdf_url="https://arxiv.org/pdf/" + ("1706.03763" if scenario == "wrong_id" else "1706.03762v7"))]

    def search(*args):
        return supplement(*args, search=lambda r, q: multi_search(r, q, adapter))

    def download(*args):
        calls.append("download")
        from types import SimpleNamespace
        return [SimpleNamespace(status="failed")]

    monkeypatch.setattr(probe, "supplement", search)
    monkeypatch.setattr(probe, "acquire", download)
    result = probe.check(tmp_path, approved=True)
    assert "private" not in str(result)
    assert calls == (["arxiv", "download"] if scenario == "ok" else ["arxiv"])
    assert result["stage"] == ("download" if scenario == "ok" else "search")


@pytest.mark.parametrize("module", ["search_history", "paper_acquisition"])
def test_database_releases_handle_even_after_failure(tmp_path, module):
    from importlib import import_module
    database = import_module("services." + module).database
    store = probe.ResearchStore(tmp_path)
    with database(store) as db:
        db.execute("CREATE TABLE sample(value TEXT)")
    with pytest.raises(sqlite3.ProgrammingError):
        db.execute("SELECT 1")
    with pytest.raises(RuntimeError):
        with database(store) as failed:
            failed.execute("INSERT INTO sample VALUES('rollback')")
            raise RuntimeError
    with pytest.raises(sqlite3.ProgrammingError):
        failed.execute("SELECT 1")
    with database(store) as check:
        assert check.execute("SELECT * FROM sample").fetchall() == []

def test_offline_transport_through_replan(tmp_path, monkeypatch):
    from pathlib import Path
    from services.paper_acquisition import acquire
    from test_paper_acquisition import Response

    monkeypatch.setattr(probe, "QUERY", "algorithm")
    hit = SearchHit(source="arxiv", source_id="paper", rank=1, title=probe.TITLE,
                    pdf_url="https://arxiv.org/pdf/1706.03762v7")
    pdf = Path("tests/fixtures/evidence/normal.pdf").read_bytes()

    def search(*args):
        return supplement(*args, search=lambda r, q: multi_search(r, q, lambda *a: [hit]))

    def download(*args):
        return acquire(*args, transport=lambda *a, **kw: Response(pdf))

    monkeypatch.setattr(probe, "supplement", search)
    monkeypatch.setattr(probe, "acquire", download)
    result = probe.check(tmp_path, approved=True)
    assert result["verified"] and result["stage"] == "replan"
    assert result["citations"] > 0
