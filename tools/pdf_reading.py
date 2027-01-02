"""Offline PDF reading candidates; raw text remains the only quotation source."""
import re

from tools import pdf_captions, pdf_formulas, pdf_tables
from tools.pdf_sidecar import cli, inspect_pdf, point


def page_edges(page, number):
    origins, fragments = [], []
    unsafe = bool(page.rotation)

    def visit(op, args, cm, tm):
        nonlocal unsafe
        if op in (b"Do", b"'", b'"', b"Ts"):
            unsafe = True
        if op in (b"Tj", b"TJ"):
            if cm[1] or cm[2] or tm[1] or tm[2]:
                unsafe = True
            origins.append(point(cm, *tm[4:6]))
            if len(origins) > 10000:
                raise ValueError("Text operation limit exceeded")

    def capture(text, cm, tm, font, size):
        if text.strip():
            fragments.append((text.strip(), size*cm[3]*tm[3]))

    raw = page.extract_text(visitor_operand_before=visit, visitor_text=capture) or ""
    result = dict(page=number, text=raw, head=None, foot=None, skipped_header=None)
    if unsafe or not fragments or len(origins) != len(fragments):
        return result
    box = page.cropbox
    height = float(box.height)
    blocks = []
    offset = 0
    for (text, size), (x, y) in zip(fragments, origins):
        start = raw.find(text, offset)
        if (start < 0 or raw[offset:start].strip() or size <= 0 or "\n" in text
                or not (box.left <= x < box.right and box.bottom <= y <= box.top)
                or (blocks and blocks[-1]["origin"][1] <= y)):
            return result
        offset = start + len(text)
        blocks.append(dict(page=number, text=text, start=start, end=offset, origin=[x, y], size=size))
    if raw[offset:].strip():
        return result
    first, last = blocks[0], blocks[-1]
    if (first["origin"][1] >= float(box.top)-height*.08
            and re.fullmatch(rf"(?:[^|]{{1,60}}\|\s*)?{number}", first["text"])):
        result["skipped_header"] = first
        first = blocks[1] if len(blocks) > 1 else None
    if first and first["origin"][1] >= float(box.top)-height*.18:
        result["head"] = first
    if last["origin"][1] <= float(box.bottom)+height*.15:
        result["foot"] = last
    return result


def join(left, right):
    if not left or not right or right["page"] != left["page"] + 1:
        return None
    size = left["size"]
    if abs(left["origin"][0]-right["origin"][0]) > size or abs(size-right["size"]) > size*.1:
        return None
    a, b = left["text"], right["text"]
    if not re.match(r"[a-z]", b) or re.match(r"(references|bibliography|appendix|acknowledgments)\b", b):
        return None
    if re.match(r"(figure|fig\.|table|section)\s*\d", a, re.I):
        return None
    if re.search(r"[a-z]{2,}-$", a):
        alternatives = [a[:-1]+b, a+b]
    elif re.search(r"[a-z],?$", a):
        alternatives = [a+" "+b]
    else:
        return None
    return dict(status="ambiguous" if len(alternatives)>1 else "candidate",
                fragments=[left, right], alternatives=alternatives)


def extract_page(page, number):
    result = page_edges(page, number)
    for name, module in (("tables", pdf_tables), ("formulas", pdf_formulas), ("graphics", pdf_captions)):
        data = module.extract_page(page, number)
        if data.pop("text") != result["text"]:
            raise ValueError("Inconsistent page text")
        result[name] = data
    return result


def finalize(pages):
    pdf_captions.associate([p["graphics"] for p in pages])
    for i, page in enumerate(pages):
        next_head = pages[i+1]["head"] if i+1 < len(pages) else None
        page["continuation"] = join(page["foot"], next_head)
    for page in pages:
        del page["head"], page["foot"]


def inspect_reading(data):
    return inspect_pdf(data, "tools.pdf_reading")


if __name__ == "__main__":
    cli("tools.pdf_reading", extract_page, finalize)
