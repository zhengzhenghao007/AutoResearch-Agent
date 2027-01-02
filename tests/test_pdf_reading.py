from hashlib import sha256

import pytest

from services.paper_processing import PaperProcessor
from tools.pdf_layout_baseline import PROBES, Probe, line, render
from tools.pdf_reading import inspect_reading


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.name)
def test_combined_reading(probe):
    data = render(probe)
    result = inspect_reading(data)
    assert result["sha256"] == sha256(data).hexdigest()
    pages = result["pages"]
    raw = PaperProcessor().parse_bytes(data, "Probe", "upload:test.pdf")
    assert [(p["page"], p["text"]) for p in pages] == [(p.number, p.text) for p in raw.pages]
    first = pages[0]
    assert (first["tables"]["status"] == "candidate") == probe.name.startswith("table.")
    assert bool(first["formulas"]["formulas"]) == (probe.name in ("formula.normal", "formula.ambiguous"))
    assert (first["graphics"]["status"] == "candidate") == (probe.name == "caption.normal")
    assert pages[-1]["continuation"] is None
    link = first["continuation"]
    if probe.name not in ("continuation.normal", "continuation.ambiguous"):
        assert link is None
        return
    assert probe.targets[0] in link["alternatives"]
    for n, fragment in enumerate(link["fragments"], 1):
        assert fragment["page"] == n
        assert pages[n-1]["text"][fragment["start"]:fragment["end"]] == fragment["text"]
    if probe.name == "continuation.ambiguous":
        assert pages[1]["skipped_header"]["text"] == "Results | 2"
        assert link["status"] == "ambiguous"
        assert any("general-ization" in s for s in link["alternatives"])
    else:
        assert link["status"] == "candidate"


@pytest.mark.parametrize("left,right", [
    (line("The trial ended.", 40), line("new material")),
    (line("Figure 3. Loss", 40), line("with baseline")),
    (line("The score", 40), line("references")),
    (line("The score", 40), line("improved", 340)),
    (line("The score", 40), (300, 700, 12, "improved")),
    (line("The score", 40), (48, 700, 8, "improved")),
    (line("The score", 300), line("improved")),
])
def test_unsafe_continuations(left, right):
    data = render(Probe("negative", ((left,), (right,)), ()))
    assert inspect_reading(data)["pages"][0]["continuation"] is None


def test_numbered_header_does_not_erase_source_or_merge_compounds():
    data = render(Probe("compound", ((line("A well-", 45),),
                                     (line("2", 765), line("known method."))), ()))
    first, second = inspect_reading(data)["pages"]
    assert first["continuation"]["status"] == "ambiguous"
    assert "A well-known method." in first["continuation"]["alternatives"]
    assert second["text"].startswith("2")
