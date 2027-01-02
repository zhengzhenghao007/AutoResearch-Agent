from dataclasses import replace
from hashlib import sha256

import pytest

from services.paper_processing import PaperProcessor
from tools.pdf_layout_baseline import GRID, PROBES, line, render
from tools.pdf_tables import inspect_tables


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.name)
def test_table_candidates(probe):
    data = render(probe)
    result = inspect_tables(data)
    original = PaperProcessor().parse_bytes(data, "Synthetic", "upload:test.pdf")
    assert result["sha256"] == sha256(data).hexdigest()
    assert not result["truncated"]
    assert [(p["page"], p["text"]) for p in result["pages"]] == [
        (p.number, p.text) for p in original.pages]
    if not probe.name.startswith("table."):
        assert all(p["status"] == "unknown" and p["table"] is None for p in result["pages"])
        return
    page = result["pages"][0]
    assert page["status"] == "candidate"
    table = page["table"]
    assert table["x_edges"] == [40, 170, 300]
    assert table["y_edges"] == [710, 680, 650, 620]
    assert table["rows"][1][1]["origin"] == [190, 660]
    assert [[c["text"] if c else None for c in row] for row in table["rows"]] == [
        ["Model", "Score"], ["Alpha", "83"], ["Beta", None if probe.name.endswith("missing") else "71"]]


@pytest.mark.parametrize("drawing,extra", [
    ("", ()), (GRID + " 50 650 m 70 670 l S", ()),
    (GRID, ((170, 660, 12, "boundary"),)), (GRID, (line("duplicate", 665),)),
    (GRID + " 400 400 10 10 re S", ()), (GRID.replace("170 710", "170 680"), ()),
])
def test_ambiguous_layout_abstains(drawing, extra):
    probe = replace(PROBES[0], drawing=drawing, pages=(PROBES[0].pages[0]+extra,))
    assert inspect_tables(render(probe))["pages"][0]["table"] is None


def test_translated_grid():
    probe = replace(PROBES[0], drawing="1 0 0 1 10 -20 cm " + GRID)
    table = inspect_tables(render(probe))["pages"][0]["table"]
    assert table["x_edges"] == [50, 180, 310]
    assert table["rows"][1][1] == dict(text="83", origin=[200, 640])

def horizontal_rules(x, top):
    return " ".join(f"{x} {y} m {x+175} {y} l S" for y in (top, top-12, top-48))


def test_numeric_groups_across_columns_and_adjacent_tables():
    from tools.pdf_layout_baseline import Probe
    blocks, drawings = [], []
    for x, top, label in [(45, 720, "7"), (45, 636, "8"), (315, 720, "9")]:
        drawings.append(horizontal_rules(x, top))
        blocks.extend([(x+5, top-8, 8, "Method     Rate    Count"),
                       (x+5, top-22, 8, "Model A 0.750 1,200"),
                       (x+5, top-37, 8, "Model B 0.900 2,100"),
                       (x-5, top-63, 8, f"Table {label}. Results")])
    data = render(Probe("multiple", (tuple(blocks),), (), drawing=" ".join(drawings)))
    page = inspect_tables(data)["pages"][0]
    assert sorted(g["caption_id"] for g in page["numeric_groups"]) == ["7", "8", "9"]
    for group in page["numeric_groups"]:
        a, b = group["rows"]
        columns = group["header_candidate"]["columns"]
        assert [page["text"][c["start"]:c["end"]] for c in columns] == ["Rate", "Count"]
        assert [page["text"][lo:hi] for lo, hi in a["value_offsets"]] == a["values"]
        assert a["label"] == "Model A" and a["values"] == ["0.750", "1,200"]
        assert page["text"][b["start"]:b["end"]] == "Model B 0.900 2,100"


@pytest.mark.parametrize("caption,second", [
    ("TABLE III", "Beta 95.1/100 82.3/92.1"),
    ("", "Beta 95.1/100 82.3/92.1"),
    ("TABLE III", "Beta 95.1/100"),
])
def test_numeric_groups_need_label_and_consistent_width(caption, second):
    from tools.pdf_layout_baseline import Probe
    blocks = (line(caption, 740), line("Alpha 44.1/50 89.3/90", 698), line(second, 683))
    data = render(Probe("pairs", (blocks,), (), drawing=horizontal_rules(45, 720)))
    groups = inspect_tables(data)["pages"][0]["numeric_groups"]
    if caption and "82.3" in second:
        assert groups[0]["caption_id"] == "III"
        assert groups[0]["rows"][1]["values"] == ["95.1/100", "82.3/92.1"]
    else:
        assert not groups

def test_duplicate_numeric_table_labels_are_not_resolved():
    from tools.pdf_layout_baseline import Probe
    blocks = (line("Table 1. First", 740), line("Alpha 12 34", 698),
              line("Beta 56 78", 683), line("Table 1. Second", 660))
    data = render(Probe("duplicate", (blocks,), (), drawing=horizontal_rules(45, 720)))
    assert not inspect_tables(data)["pages"][0]["numeric_groups"]


@pytest.mark.parametrize("header,expected", [
    ("Method   Seen Sources   New Sources", ["Seen Sources", "New Sources"]),
    ("Method   Score   Score", None),
    ("Method   Precision   Recall   Accuracy", None),
    ("Method Score Count", None),
    ("Method   Score", None),
    ("Method   2020   2021", None),
])
def test_header_candidates_preserve_uncertainty(header, expected):
    from tools.pdf_layout_baseline import Probe
    blocks = (line("Table 2. Scores", 740), line(header, 713),
              line("Alpha 0.45 91%", 698), line("Beta 0.55 92%", 683))
    data = render(Probe("heading", (blocks,), (), drawing=horizontal_rules(45, 720)))
    group, = inspect_tables(data)["pages"][0]["numeric_groups"]
    candidate = group["header_candidate"]
    assert (candidate and [c["text"] for c in candidate["columns"]]) == expected
    assert group["rows"][1]["values"] == ["0.55", "92%"]


def test_split_pdf_glyphs_keep_multiword_headers():
    from tools.pdf_tables import header_parts
    assert header_parts(b"TJ", [[b"Method", -2100, b"New", -250, b"Sour", 18, b"ces",
                                 -1300, b"Rate"]]) == ["Method", "NewSources", "Rate"]


@pytest.mark.parametrize("extra", ["Seen sources", "Training   Test", "Units   ms   s", "2023   2024"])
def test_extra_header_layer_prevents_flat_binding(extra):
    from tools.pdf_layout_baseline import Probe
    blocks = (line("Table 2. Results", 745), line(extra, 724), line("Method   Time   Rate", 713),
              line("Alpha 12 34", 698), line("Beta 56 78", 683))
    rules = "45 730 m 220 730 l S 45 708 m 220 708 l S 45 672 m 220 672 l S"
    data = render(Probe("layers", (blocks,), (), drawing=rules))
    group, = inspect_tables(data)["pages"][0]["numeric_groups"]
    assert group["header_candidate"] is None
    assert group["rows"][0]["values"] == ["12", "34"]


@pytest.mark.parametrize("suffix,unit", [("(ms)", "ms"), ("[%]", "%"), ("(avg)", None), ("(MS)", None)])
def test_only_explicit_known_units_have_offsets(suffix, unit):
    from tools.pdf_layout_baseline import Probe
    blocks = (line("Table 2. Results", 740), line(f"Method   Time {suffix}   Rate", 713),
              line("Alpha 12 34", 698), line("Beta 56 78", 683))
    data = render(Probe("units", (blocks,), (), drawing=horizontal_rules(45, 720)))
    page, = inspect_tables(data)["pages"]
    a, b = page["numeric_groups"][0]["header_candidate"]["columns"]
    assert a["text"] == f"Time {suffix}"
    assert "unit" not in b
    if unit:
        ref = a["unit"]
        assert page["text"][ref["start"]:ref["end"]] == ref["text"] == unit
    else:
        assert "unit" not in a


@pytest.mark.parametrize("case", ["complete", "missing", "split", "duplicate", "shifted"])
def test_group_requires_matching_segments_and_unique_title(case):
    from tools.pdf_layout_baseline import Probe
    blocks = [line("Table 3. Results", 745), line("Method", 715),
              (145, 723, 8, "Videos")]
    if case == "split":
        blocks.append((187, 723, 8, "Audio"))
    if case == "duplicate":
        blocks[1] = line("Videos", 715)
    blocks.extend([(120, 710, 8, "Time   Rate"), line("Alpha 12 34", 695), line("Beta 56 78", 680)])
    rules = []
    for y in (730, 718, 705, 672):
        for x, end in [(45, 110), (110, 155), (155, 200)]:
            if y == 718 and (x == 45 or (case == "missing" and x == 155)):
                continue
            if case == "shifted" and y == 730 and x == 155:
                x += 4
            rules.append(f"{x} {y} m {end} {y} l S")
    data = render(Probe("group", (tuple(blocks),), (), drawing=" ".join(rules)))
    page, = inspect_tables(data)["pages"]
    group, = page["numeric_groups"]
    header = group["header_candidate"]
    if case == "complete":
        parent = header["group"]
        assert page["text"][parent["start"]:parent["end"]] == parent["text"] == "Videos"
        assert [c["text"] for c in header["columns"]] == ["Time", "Rate"]
    else:
        assert header is None
