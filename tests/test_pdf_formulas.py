from hashlib import sha256

import pytest

from services.paper_processing import PaperProcessor
from tools.pdf_formulas import inspect_formulas
from tools.pdf_layout_baseline import PROBES, Probe, line, render


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.name)
def test_formula_baseline(probe):
    data = render(probe)
    result = inspect_formulas(data)
    original = PaperProcessor().parse_bytes(data, "Synthetic", "upload:formula.pdf")
    assert result["sha256"] == sha256(data).hexdigest()
    assert [(p["page"], p["text"]) for p in result["pages"]] == [
        (p.number, p.text) for p in original.pages]
    if probe.name not in ("formula.normal", "formula.ambiguous"):
        assert all(p["status"] == "unknown" and not p["formulas"] for p in result["pages"])
        return
    formula, = result["pages"][0]["formulas"]
    assert formula["expression"] == "E = x^2 + 3"
    if probe.name == "formula.normal":
        assert formula["kind"] == "literal"
    else:
        assert formula["kind"] == "superscript"
        assert formula["blocks"][1] == dict(text="2", origin=[76, 708], size=8)


def test_subscript_and_translation():
    probe = Probe("low", ((line("E = x"), (76, 695, 8, "12")),), (),
                  drawing="1 0 0 1 10 -20 cm")
    formula, = inspect_formulas(render(probe))["pages"][0]["formulas"]
    assert formula["kind"] == "subscript" and formula["expression"] == "E = x_12"
    assert formula["blocks"][1]["origin"] == [86, 675]


@pytest.mark.parametrize("mark", [
    (76, 700, 8, "2"), (76, 701, 8, "2"), (76, 708, 12, "2"),
    (76, 724, 8, "2"), (200, 708, 8, "2"), (76, 708, 8, "a"),
])
def test_unreliable_script_abstains(mark):
    data = render(Probe("control", ((line("E = x"), mark),), ()))
    assert inspect_formulas(data)["pages"][0]["status"] == "unknown"
