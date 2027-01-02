"""Conservative page-local image and caption candidates for native PDFs."""
from collections import Counter
import re

from tools.pdf_sidecar import cli, inspect_pdf, point

LABEL = re.compile(r"^(?:Fig(?:ure)?\.?|图)\s*([0-9]{1,4})[.:：、]\s*\S", re.I)


def extract_page(page, number):
    figures, origins, texts, boxes = [], [], [], []
    resources = page.get("/Resources")
    objects = resources.get_object().get("/XObject") if resources else None
    objects = objects.get_object() if objects else {}
    unsupported = bool(page.rotation)

    def add(kind, corners):
        (x, y), (u, v) = corners
        if abs(x-u) >= 36 and abs(y-v) >= 36:
            figures.append(dict(kind=kind, bbox=[min(x, u), min(y, v), max(x, u), max(y, v)]))

    def visit(op, args, cm, tm):
        nonlocal unsupported
        if op in (b"Tj", b"TJ"):
            if tm[1] or tm[2] or cm[1] or cm[2]:
                unsupported = True
            origins.append(point(cm, *tm[4:6]))
        elif op == b"Do":
            obj = objects.get(args[0])
            if not obj or obj.get_object().get("/Subtype") != "/Image" or cm[1] or cm[2]:
                unsupported = True
            else:
                add("image", (point(cm, 0, 0), point(cm, 1, 1)))
        elif op == b"re" and not (cm[1] or cm[2]):
            x, y, w, h = map(float, args)
            boxes.append((point(cm, x, y), point(cm, x+w, y+h)))
        elif op in (b"S", b"s", b"B", b"B*", b"b", b"b*", b"f", b"F", b"f*", b"n"):
            if op not in (b"f", b"F", b"f*", b"n"):
                for box in boxes:
                    add("frame", box)
            boxes.clear()
        if len(origins) > 10000 or len(boxes) > 5000 or len(figures) > 200:
            raise ValueError("Page layout limits exceeded")

    def capture(text, cm, tm, *_):
        if text.strip():
            texts.append((text.strip(), point(cm, *tm[4:6])))

    raw = page.extract_text(visitor_operand_before=visit, visitor_text=capture) or ""
    valid = not unsupported and len(origins) == len(texts)
    positions = set(origins)
    captions = []
    for i, (text, anchor) in enumerate(texts):
        match = LABEL.match(text)
        if not match:
            continue
        origin = origins[i] if valid else None
        # PDF producers often split a line across several text-show operations.
        # Only use the decoded line anchor when a drawing operation confirms it.
        if not valid and not unsupported and anchor in positions and anchor != (0, 0):
            origin = anchor
        options = []
        if origin and "\n" not in text:
            x, y = origin
            for j, figure in enumerate(figures):
                left, bottom, right, _ = figure["bbox"]
                margin = min(40, (right-left)*.15)
                if left-margin <= x < right and 0 < bottom-y <= 48:
                    options.append(j)
        captions.append(dict(label=int(match[1]), text=text, origin=origin, options=options))
    return dict(page=number, text=raw, figures=figures, captions=captions)


def unlabelled_neighbor(figures, index, uses):
    """An adjacent panel without its own caption may share this caption."""
    left, bottom, right, _ = figures[index]["bbox"]
    for j, other in enumerate(figures):
        if j == index or uses[j]:
            continue
        x, y, u, _ = other["bbox"]
        gap = max(x-right, left-u)
        if abs(bottom-y) <= 6 and 0 <= gap <= 24:
            return True
    return False


def associate(pages):
    counts = Counter(c["label"] for page in pages for c in page["captions"])
    for page in pages:
        captions = page["captions"]
        uses = Counter(j for c in captions for j in c["options"])
        for caption in captions:
            choices = caption.pop("options")
            caption["figure"] = None
            if counts[caption["label"]] > 1:
                caption["status"] = "duplicate_label"
            elif not choices:
                caption["status"] = "unknown"
            elif (len(choices) != 1 or uses[choices[0]] > 1
                  or unlabelled_neighbor(page["figures"], choices[0], uses)):
                caption["status"] = "ambiguous"
            else:
                caption.update(status="candidate", figure=choices[0])
        page["status"] = "candidate" if any(c["figure"] is not None for c in captions) else "unknown"


def inspect_captions(data):
    return inspect_pdf(data, "tools.pdf_captions")


if __name__ == "__main__":
    cli("tools.pdf_captions", extract_page, associate)
