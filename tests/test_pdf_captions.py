from io import BytesIO

import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject

from services.paper_processing import PaperProcessor
from tools.pdf_captions import inspect_captions
from tools.pdf_layout_baseline import CHART, PROBES, Probe, line, render


@pytest.mark.parametrize("probe", PROBES, ids=lambda p: p.name)
def test_original_pages_and_association(probe):
    data = render(probe)
    result = inspect_captions(data)
    doc = PaperProcessor().parse_bytes(data, "Synthetic", "upload:caption.pdf")
    assert result["sha256"] == doc.source.sha256
    assert [(p["page"], p["text"]) for p in result["pages"]] == [(p.number, p.text) for p in doc.pages]
    page = result["pages"][0]
    if probe.name == "caption.normal":
        assert page["captions"][0]["figure"] == 0
        assert page["figures"][0]["bbox"] == [48, 540, 248, 640]
    else:
        assert all(p["status"] == "unknown" for p in result["pages"])
    if probe.name == "caption.ambiguous":
        assert [c["status"] for c in page["captions"]] == ["duplicate_label"] * 2
    if probe.name == "caption.missing":
        assert page["figures"] and not page["captions"]


def test_reversed_caption_order():
    drawing = CHART + " q 1 0 0 1 272 0 cm " + CHART + " Q"
    blocks = ((320, 520, 12, "Fig. 2: Right"), line("Figure 1. Left", 520))
    data = render(Probe("reverse", (blocks,), (), drawing=drawing))
    captions = inspect_captions(data)["pages"][0]["captions"]
    assert [(c["label"], c["figure"]) for c in captions] == [(2, 1), (1, 0)]


def test_repeated_number_across_pages():
    pages = ((line("Figure 1. First", 520),), (line("Fig. 01: Second", 520),))
    result = inspect_captions(render(Probe("dup", pages, (), drawing=CHART)))
    assert all(p["captions"][0]["status"] == "duplicate_label" for p in result["pages"])


@pytest.mark.parametrize("blocks,drawing", [
    ((line("Figure 1 shows a trend.", 520),), CHART),
    ((line("Figure 1. Distant", 400),), CHART),
    ((line("Figure 1. Missing", 520),), ""),
    ((line("Figure 1. Overlap", 520),), CHART + " 40 530 220 150 re S"),
    ((line("Figure 1. First", 520), line("Figure 2. Second", 504)), CHART),
])
def test_no_forced_match(blocks, drawing):
    page = inspect_captions(render(Probe("negative", (blocks,), (), drawing=drawing)))["pages"][0]
    assert page["status"] == "unknown"
    assert all(c["figure"] is None for c in page["captions"])


def test_raster_xobject():
    data = render(Probe("raster", ((line("Figure 3. Pixels", 520),),), (),
                        drawing="q 200 0 0 100 48 540 cm /Pixels Do Q"))
    writer = PdfWriter(clone_from=PdfReader(BytesIO(data)))
    image = DecodedStreamObject()
    image.set_data(bytes([0, 255, 255, 0]))
    image.update({NameObject("/Type"): NameObject("/XObject"), NameObject("/Subtype"): NameObject("/Image"),
                  NameObject("/Width"): NumberObject(2), NameObject("/Height"): NumberObject(2),
                  NameObject("/BitsPerComponent"): NumberObject(8), NameObject("/ColorSpace"): NameObject("/DeviceGray")})
    writer.pages[0]["/Resources"][NameObject("/XObject")] = DictionaryObject({
        NameObject("/Pixels"): writer._add_object(image)})
    out = BytesIO()
    writer.write(out)
    page = inspect_captions(out.getvalue())["pages"][0]
    assert page["figures"] == [dict(kind="image", bbox=[48, 540, 248, 640])]
    assert page["captions"][0]["figure"] == 0


def test_single_caption_below_adjacent_panels_is_not_assigned_to_one():
    drawing = CHART + " q 1 0 0 1 205 0 cm " + CHART + " Q"
    data = render(Probe("panels", ((line("Figure 2. Both panels.", 520),),), (), drawing=drawing))
    caption, = inspect_captions(data)["pages"][0]["captions"]
    assert caption["status"] == "ambiguous" and caption["figure"] is None


def test_split_text_operations_and_centered_image():
    drawing = CHART + " BT /F1 12 Tf 25 520 Td (Figure 3. ) Tj (Accuracy.) Tj ET"
    data = render(Probe("split", ((),), (), drawing=drawing))
    caption, = inspect_captions(data)["pages"][0]["captions"]
    assert caption["origin"] == [25, 520]
    assert caption["figure"] == 0


def test_caption_too_far_left_is_unknown():
    data = render(Probe("offset", (((5, 520, 12, "Figure 2. Offset."),),), (), drawing=CHART))
    assert inspect_captions(data)["pages"][0]["status"] == "unknown"
