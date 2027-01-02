"""Conservative numeric script candidates for simple equations in native PDF text."""
import re

from tools.pdf_sidecar import cli, inspect_pdf, point

BASE = re.compile(r"(?<!\w)[A-Za-z] *= *[A-Za-z]$")
TAIL = re.compile(r"[+\-*/] *[0-9]+(?:\.[0-9]+)?")
EXPLICIT = re.compile(r"(?<!\w)[A-Za-z] *= *[A-Za-z][\^_][0-9]+(?: *[+\-*/] *[0-9]+(?:\.[0-9]+)?)?$")


def candidates(blocks):
    for i, base in enumerate(blocks):
        text = base["text"]
        explicit = EXPLICIT.search(text)
        if explicit:
            yield dict(expression=explicit.group(), kind="literal", blocks=[base])
            continue
        match = BASE.search(text)
        if not match or i + 1 == len(blocks):
            continue
        mark = blocks[i+1]
        if not re.fullmatch(r"[0-9]{1,3}", mark["text"]):
            continue
        x, y = base["origin"]
        mx, my = mark["origin"]
        size = base["size"]
        # Only infer attachment for a short standalone equation with a nearby smaller digit.
        if match.start() or not 0.4 <= mark["size"]/size <= 0.85:
            continue
        if not 0.22 <= abs(my-y)/size <= 0.85:
            continue
        width = sum(0.28 if c == " " else 0.58 for c in text) * size
        if abs(mx-x-width) > size * 0.55:
            continue
        upper = my > y
        expression = text + ("^" if upper else "_") + mark["text"]
        used = [base, mark]
        if i+2 < len(blocks):
            tail = blocks[i+2]
            tx, ty = tail["origin"]
            if abs(ty-y) < size:
                if not (0 < tx-mx <= 2*size and abs(ty-y) <= size*.1
                        and tail["size"] == size and TAIL.fullmatch(tail["text"])):
                    continue
                expression += " " + tail["text"]
                used.append(tail)
        yield dict(expression=expression, kind="superscript" if upper else "subscript", blocks=used)


def extract_page(page, number):
    positions, texts = [], []
    unsafe = bool(page.rotation)

    def before(op, args, cm, tm):
        nonlocal unsafe
        if op in (b"Ts", b"Do", b"'", b'"'):
            unsafe = True
        if op not in (b"Tj", b"TJ"):
            return
        if cm[1] or cm[2] or tm[1] or tm[2] or min(cm[0], cm[3], tm[0], tm[3]) <= 0:
            unsafe = True
        positions.append((point(cm, *tm[4:6]), cm[3]*tm[3]))
        if len(positions) > 10000:
            raise ValueError("Text operation limit exceeded")

    def capture(text, cm, tm, font, size):
        nonlocal unsafe
        if text.strip():
            if size <= 0 or "\n" in text.strip():
                unsafe = True
            texts.append((text.strip(), size))

    raw = page.extract_text(visitor_operand_before=before, visitor_text=capture) or ""
    found = []
    if not unsafe and len(positions) == len(texts):
        blocks = [dict(text=text, origin=xy, size=size*scale)
                  for (xy, scale), (text, size) in zip(positions, texts)]
        found = list(candidates(blocks))
    return dict(page=number, text=raw, status="candidate" if found else "unknown", formulas=found)


def inspect_formulas(data):
    return inspect_pdf(data, "tools.pdf_formulas")


if __name__ == "__main__":
    cli("tools.pdf_formulas", extract_page)
