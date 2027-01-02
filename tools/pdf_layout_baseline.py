"""Offline, synthetic PDF layout probes. No project data, retrieval or model calls."""
from dataclasses import dataclass
from io import BytesIO
import json

import pypdf
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from services.paper_processing import PaperProcessor


@dataclass(frozen=True)
class Probe:
    name: str
    pages: tuple  # One sequence of (x, y, font size, literal) per page.
    targets: tuple[str, ...]  # Literal spans expected on a single page.
    unknown: str = ""
    drawing: str = ""


def line(text, y=700):
    return (48, y, 12, text)


GRID = "40 620 260 90 re 40 650 m 300 650 l 40 680 m 300 680 l 170 620 m 170 710 l S"
CHART = "48 540 200 100 re 60 555 m 110 610 l 160 570 l 220 625 l S"
HEADER = (line("Model"), (190, 700, 12, "Score"))
A = (line("Alpha", 660), (190, 660, 12, "83"))
B = (line("Beta", 630), (190, 630, 12, "71"))

PROBES = (
    Probe("table.normal", (HEADER + A + B,), ("Alpha 83", "Beta 71"), drawing=GRID),
    # Same visible grid, content stream emitted column by column.
    Probe("table.ambiguous", (HEADER[:1] + A[:1] + B[:1] + HEADER[1:] + A[1:] + B[1:],),
          ("Alpha 83", "Beta 71"), "cell pairing if geometry is lost", GRID),
    Probe("table.missing", (HEADER + A + B[:1],), ("Alpha 83",), "Beta score", GRID),
    Probe("formula.normal", ((line("Energy E = x^2 + 3"),),), ("E = x^2 + 3",)),
    Probe("formula.ambiguous", ((line("E = x"), (76, 708, 8, "2"), (84, 700, 12, "+ 3")),),
          ("E = x^2 + 3",), "exponent if baseline is lost"),
    Probe("formula.missing", ((line("Energy E ="),),), (), "right-hand side"),
    Probe("caption.normal", ((line("Figure 1. Validation loss.", 520),),),
          ("Figure 1. Validation loss.",), drawing=CHART),
    Probe("caption.ambiguous", ((line("Figure 2. Error.", 520), (320, 520, 12, "Figure 2. Gain.")),),
          ("Figure 2. Error.", "Figure 2. Gain."), "unique figure reference",
          CHART + " q 1 0 0 1 272 0 cm " + CHART + " Q"),
    Probe("caption.missing", ((line("Evaluation results"),),), (), "caption", CHART),
    Probe("continuation.normal", ((line("The observed loss", 40),), (line("fell by 12 percent."),)),
          ("The observed loss fell by 12 percent.",)),
    Probe("continuation.ambiguous", ((line("The model improves general-", 40),),
                                     (line("Results | 2", 760), line("ization under shift."))),
          ("The model improves generalization under shift.",), "join across running header"),
    Probe("continuation.missing", ((line("The final score was", 40),), (line("References"),)),
          (), "sentence ending"),
)


def render(probe):
    writer = pypdf.PdfWriter()
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")}))
    for blocks in probe.pages:
        page = writer.add_blank_page(width=600, height=800)
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        commands = [probe.drawing]
        for x, y, size, text in blocks:
            literal = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            commands.append(f"BT /F1 {size} Tf {x} {y} Td ({literal}) Tj ET")
        stream = DecodedStreamObject()
        stream.set_data("\n".join(commands).encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(stream)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def measure(probe, document):
    pages = {page.number: " ".join(page.text.split()) for page in document.pages}
    missing = [(n, text) for n, blocks in enumerate(probe.pages, 1)
               for _, _, _, text in blocks if text not in pages.get(n, "")]
    intact = (document.total_pages == len(probe.pages) == len(document.pages)
              and set(pages) == set(range(1, len(probe.pages)+1)) and not document.truncated)
    absent = [target for target in probe.targets if not any(target in page for page in pages.values())]
    return dict(case=probe.name, pages=pages, anchors_ok=intact and not missing, missing=missing,
                absent_spans=absent, unknown_allowed=probe.unknown or None,
                spans_ok=not absent if probe.targets else None)


def run():
    processor = PaperProcessor()
    rows = [measure(p, processor.parse_bytes(render(p), p.name, f"upload:{p.name}.pdf")) for p in PROBES]
    return dict(pypdf=pypdf.__version__, anchors=sum(r["anchors_ok"] for r in rows),
                matched=sum(r["spans_ok"] is True for r in rows),
                eligible=sum(r["spans_ok"] is not None for r in rows), cases=rows)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
