"""Baseline for the original single-page text representation."""
import pytest

from tools.pdf_layout_baseline import PROBES, measure, run
from types import SimpleNamespace


@pytest.fixture(scope="module")
def rows():
    return {row["case"]: row for row in run()["cases"]}


def test_fixture_coverage_and_page_binding(rows):
    assert set(rows) == {f"{group}.{case}" for group in ("table", "formula", "caption", "continuation")
                         for case in ("normal", "ambiguous", "missing")}
    assert all(row["anchors_ok"] for row in rows.values())
    assert all(row["unknown_allowed"] for name, row in rows.items() if not name.endswith(".normal"))


def test_readable_spans_and_known_gaps(rows):
    for name in ("table.normal", "table.missing", "formula.normal", "caption.normal", "caption.ambiguous"):
        assert rows[name]["spans_ok"], name
    for name in ("formula.missing", "caption.missing", "continuation.missing"):
        assert rows[name]["spans_ok"] is None
    # An improvement may close one of these gaps; do not require failures.
    assert {name for name, row in rows.items() if row["spans_ok"] is False} <= {
        "table.ambiguous", "formula.ambiguous", "continuation.normal", "continuation.ambiguous"}


@pytest.mark.parametrize(("name", "expected"), [
    ("table", {1: "Model Score Alpha 83 Beta"}),
    ("formula", {1: "Energy E ="}),
    ("caption", {1: "Evaluation results"}),
    ("continuation", {1: "The final score was", 2: "References"}),
])
def test_missing_content_is_not_filled_in(rows, name, expected):
    assert rows[name + ".missing"]["pages"] == expected


def test_wrong_page_is_not_a_match():
    probe = next(p for p in PROBES if p.name == "continuation.normal")
    doc = SimpleNamespace(total_pages=2, truncated=False, pages=[
        SimpleNamespace(number=1, text="fell by 12 percent."),
        SimpleNamespace(number=2, text="The observed loss")])
    assert not measure(probe, doc)["anchors_ok"]
