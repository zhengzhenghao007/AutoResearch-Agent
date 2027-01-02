"""Read-only sidecar for simple ruled PDF tables. Never rewrites source text."""
from collections import defaultdict
import re

from tools.pdf_sidecar import cli, inspect_pdf, point


LABEL = re.compile(r"^Table\s+([0-9]{1,3}|[IVXLCDM]+)(?:[.:]|$)", re.I)
VALUE = re.compile(r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:/\d+(?:\.\d+)?)?%?")


def header_parts(op, args):
    """Split large layout gaps, never ordinary spaces inside a heading."""
    parts = [""]
    items = args[0] if op == b"TJ" else args
    for token in items:
        if isinstance(token, (int, float)):
            if token < -1000:
                parts.append("")
        elif isinstance(token, bytes) and token.isascii():
            parts[-1] += token.decode("ascii")
        else:
            return []
    if len(parts) == 1:
        parts = re.split(r" {2,}", parts[0].strip())
    return [re.sub(r"\s+", "", part) for part in parts]


def header_column(text, start, end):
    column = dict(text=text, start=start, end=end)
    suffix = re.search(r"[(]([^()]+)[)]$|\[([^\[\]]+)\]$", text)
    if suffix and any(c.isalpha() for c in text[:suffix.start()]):
        unit = suffix[1] or suffix[2]
        if unit in {"%", "ms", "s", "min", "MB", "GB", "Hz", "fps"}:
            offset = start + suffix.start() + 1
            column["unit"] = dict(text=unit, start=offset, end=offset+len(unit))
    return column


def spanning_heading(raw, anchors, lines, shows, span, floor, ceiling, x, y, size, start):
    """Require the same contiguous metric cells on all three horizontal rules."""
    bands = defaultdict(list)
    for (u, v), (w, z) in lines:
        if abs(v-z) < .2 and floor <= v <= ceiling and abs(u-w) > 1:
            bands[v].append(sorted((u, w)))
    edges = [span[1]]
    for left, right in sorted(bands[floor]):
        if abs(left-edges[-1]) <= 1:
            edges.append(right)
    if len(edges) != size+1 or not edges[0] <= x < edges[1]:
        return None
    def matches(level):
        return all(sum(abs(a-l) <= 1 and abs(b-r) <= 1 for a, b in bands[level]) == 1
                   for l, r in zip(edges, edges[1:]))
    dividers = [h for h in bands if floor < h < ceiling and matches(h)]
    if len(dividers) != 1 or dividers[0] <= y or not matches(ceiling):
        return None
    inside = [(u, v, parts) for (u, v), parts in shows
              if edges[0] <= u < edges[-1] and floor < v < ceiling]
    upper = [(u, v, parts) for u, v, parts in inside if v > dividers[0]]
    if len(inside) != 2 or len(upper) != 1:
        return None
    u, v, parts = upper[0]
    if len(parts) != 1 or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", parts[0]):
        return None
    # The decoder may merge the row stub and the spanning title on one line.
    starts = [k for k, (a, b) in anchors.items() if span[0]-2 <= a < edges[-1]
              and floor < b < ceiling and k < start]
    if not starts or start-min(starts) > 160:
        return None
    hits = list(re.finditer(r"(?<!\S)" + re.escape(parts[0]) + r"(?!\S)", raw[min(starts):start]))
    if len(hits) != 1:
        return None
    offset = min(starts) + hits[0].start()
    return dict(text=parts[0], start=offset, end=offset+len(parts[0]), origin=[u, v])


def bind_headers(raw, anchors, gaps, run, span, levels, lines, shows):
    first_x, first_y = run[0]["origin"]
    size = len(run[0]["values"])
    candidates = []
    for start, (x, y) in anchors.items():
        if not (span[0]-2 <= x <= span[1]+24 and 0 < y-first_y <= 25):
            continue
        if not any(first_y < level < y for level in levels):
            continue
        # Do not flatten a group label or a separate unit line into leaf headers.
        ceiling = min((h for h in levels if h > y), default=first_y+36)
        parent = None
        if any(other != start and span[0]-2 <= u < span[1] and first_y < v < ceiling
               for other, (u, v) in anchors.items()):
            floor = max(h for h in levels if first_y < h < y)
            parent = spanning_heading(raw, anchors, lines, shows, span, floor, ceiling, x, y, size, start)
            if not parent:
                continue
        parts = gaps.get((x, y))
        if parent and parts and len(parts) != size:
            continue
        if not parts or not size <= len(parts) <= size+2:
            continue
        # Two leading fields can also mean a missing first metric.
        # Require an explicit secondary descriptor before dropping that field.
        if len(parts) == size+2 and parts[1].casefold() not in {
                "name", "type", "category", "level", "detectionlevel", "dataset", "method"}:
            continue
        if len(parts) == size and x <= first_x+8:
            continue
        if any(not part or len(part)>80 for part in parts):
            continue
        end = raw.find("\n", start)
        text = raw[start:end if end >= 0 else len(raw)].rstrip()
        positions = [i for i, char in enumerate(text) if not char.isspace()]
        if "".join(text[i] for i in positions) != "".join(parts):
            continue
        columns = []
        index = 0
        for part in parts:
            a, b = positions[index], positions[index+len(part)-1]+1
            columns.append(header_column(text[a:b], start+a, start+b))
            index += len(part)
        names = parts[-size:]
        if len(set(name.casefold() for name in names)) != size or not all(
                any(c.isalpha() for c in name) for name in names):
            continue
        candidate = dict(origin=[x, y], columns=columns[-size:])
        if parent:
            candidate["group"] = parent
        candidates.append(candidate)
    return candidates[0] if len(candidates) == 1 else None


def numeric_groups(raw, blocks, lines, gaps, shows):
    """Locate runs of aligned numeric rows without assigning column meanings."""
    rules = defaultdict(set)
    for (x, y), (u, v) in lines:
        if abs(y-v) < .2 and abs(x-u) >= 60:
            rules[round(min(x, u)), round(max(x, u))].add(y)
    if not rules or len(rules) > 100:
        return []
    anchors = {}
    offset = 0
    for text, origin in blocks:
        start = raw.find(text, offset)
        if start < 0:
            return []
        anchors[start] = origin
        offset = start + len(text)
    labels, rows = [], defaultdict(list)
    for match in re.finditer(r"[^\r\n]+", raw):
        text = match.group().strip()
        start = match.start() + len(match.group()) - len(match.group().lstrip())
        if start not in anchors or len(text) > 300:
            continue
        x, y = anchors[start]
        label = LABEL.match(text)
        if label:
            labels.append((label[1], x, y))
            continue
        parts = text.split()
        values = []
        while parts and VALUE.fullmatch(parts[-1]):
            values.append(parts.pop())
        if not parts or len(values) < 2 or not any(c.isalpha() for c in parts[0]):
            continue
        spans = [span for span, levels in rules.items()
                 if span[0] <= x < span[1] and min(levels) < y < max(levels)]
        if len(spans) != 1:
            continue
        tokens = list(re.finditer(r"\S+", text))[-len(values):]
        offsets = [[start+t.start(), start+t.end()] for t in tokens]
        rows[spans[0]].append(dict(text=text, start=start, end=start+len(text), value_offsets=offsets,
                                    origin=[x, y], label=" ".join(parts), values=values[::-1]))
    proposals = []
    for span, items in rows.items():
        runs = []
        for row in sorted(items, key=lambda r: -r["origin"][1]):
            if not runs or runs[-1][-1]["origin"][1]-row["origin"][1] > 24:
                runs.append([])
            runs[-1].append(row)
        for run in runs:
            # A year-only heading can look like a data row above the first divider.
            if len(run) >= 3 and run[0]["label"].casefold() in {"method", "model", "dataset"}:
                top, second = (r["origin"][1] for r in run[:2])
                if (all(re.fullmatch(r"(?:19|20)[0-9]{2}", v) for v in run[0]["values"])
                        and any(second < h < top for h in rules[span])):
                    run = run[1:]
            if len(run) < 2 or len({len(r["values"]) for r in run}) != 1:
                continue
            xs, ys = zip(*(r["origin"] for r in run))
            if max(xs)-min(xs) > 8 or len(set(ys)) != len(run):
                continue
            levels = rules[span]
            if not (any(0 < h-max(ys) <= 32 for h in levels)
                    and any(0 < min(ys)-h <= 20 for h in levels)):
                continue
            nearby = [(min(abs(y-max(ys)), abs(y-min(ys))), name) for name, x, y in labels if span[0]-48 <= x <= span[1]+48
                      and (0 < y-max(ys) <= 65 or 0 < min(ys)-y <= 32)]
            if nearby:
                proposals.append((run, sorted(nearby), span))
    # A caption between stacked tables may fall within both search windows.
    # Exclude it from a runner-up only if another group has no alternative.
    reserved = {choices[0][1] for _, choices, _ in proposals if len(choices) == 1}
    groups = []
    for run, choices, span in proposals:
        distance, name = choices[0]
        if any(d-distance < 20 and other not in reserved for d, other in choices[1:]):
            continue
        if sum(label == name for label, _, _ in labels) != 1:
            continue
        if sum(options[0][1] == name for _, options, _ in proposals) != 1:
            continue
        header = bind_headers(raw, anchors, gaps, run, span, rules[span], lines, shows)
        groups.append(dict(caption_id=name, rows=run, header_candidate=header))
    return groups


def extract_page(page, number):
    frames, lines, words, path = [], [], [], []
    origins, blocks = [], []
    gaps = {}
    shows = []
    last = None
    unsupported = False

    def draw(op, args, cm, tm):
        nonlocal last, unsupported
        # Text callbacks sometimes point at a synthetic leading space.
        # Bind decoded blocks to the actual text-show operations instead.
        if op in (b"Tj", b"TJ"):
            if cm[1] or cm[2] or tm[1] or tm[2]:
                unsupported = True
            origins.append(point(cm, *tm[4:6]))
            if not (tm[1] or tm[2] or cm[1] or cm[2]):
                parts = header_parts(op, args)
                shows.append((origins[-1], parts))
                if len(parts) >= 2:
                    xy = origins[-1]
                    gaps[xy] = parts if xy not in gaps else None
            if len(origins) > 10000:
                raise ValueError("Text operation limit exceeded")
        elif op in (b"re", b"m", b"l"):
            if cm[1] or cm[2]:
                unsupported = True
                return
            x, y = map(float, args[:2])
            pos = point(cm, x, y)
            if op == b"re":
                w, h = map(float, args[2:])
                path.append(("frame", pos, point(cm, x+w, y+h)))
            elif op == b"l" and last is not None:
                path.append(("line", last, pos))
            last = pos
        elif op in (b"S", b"s", b"B", b"B*", b"b", b"b*", b"f", b"F", b"f*", b"n"):
            if op not in (b"f", b"F", b"f*", b"n"):
                for kind, start, end in path:
                    (frames if kind == "frame" else lines).append((start, end))
            path.clear()
            last = None
        if len(path) + len(lines) + len(frames) > 5000:
            raise ValueError("Drawing limit exceeded")

    def capture(text, cm, tm, font, size):
        nonlocal unsupported
        text = text.strip()
        if not text:
            return
        if cm[1] or cm[2] or tm[1] or tm[2] or "\n" in text:
            unsupported = True
        blocks.append((text, point(cm, *tm[4:6])))
        words.append(text)
        if len(words) > 10000:
            raise ValueError("Text block limit exceeded")

    raw = page.extract_text(visitor_operand_before=draw, visitor_text=capture) or ""
    groups = numeric_groups(raw, blocks, lines, gaps, shows) if not page.rotation else []
    result = dict(page=number, text=raw, status="candidate" if groups else "unknown", table=None, numeric_groups=groups)
    if unsupported or len(origins) != len(words) or page.rotation or len(frames) != 1:
        return result
    (x1, y1), (x2, y2) = frames[0]
    left, right = sorted((x1, x2))
    bottom, top = sorted((y1, y2))
    xs, ys = {left, right}, {bottom, top}
    for (x, y), (u, v) in lines:
        if max(x, u) <= left or min(x, u) >= right or max(y, v) <= bottom or min(y, v) >= top:
            continue
        if x == u and sorted((y, v)) == [bottom, top]:
            xs.add(x)
        elif y == v and sorted((x, u)) == [left, right]:
            ys.add(y)
        else:
            return result
    if not (3 <= len(xs) <= 51 and 3 <= len(ys) <= 201):
        return result
    xs, ys = sorted(xs), sorted(ys, reverse=True)
    rows = [[None] * (len(xs)-1) for _ in range(len(ys)-1)]
    for (x, y), text in zip(origins, words, strict=True):
        if not (left <= x <= right and bottom <= y <= top):
            continue
        if x in xs or y in ys:
            return result
        col = sum(edge < x for edge in xs)-1
        row = sum(edge > y for edge in ys)-1
        if rows[row][col] is not None:
            return result
        rows[row][col] = dict(text=text, origin=[x, y])
    if any(cell is None for cell in rows[0]) or not any(any(row) for row in rows[1:]):
        return result
    return dict(result, status="candidate", numeric_groups=[], table=dict(x_edges=xs, y_edges=ys, rows=rows))


def inspect_tables(data):
    return inspect_pdf(data, "tools.pdf_tables")


if __name__ == "__main__":
    cli("tools.pdf_tables", extract_page)
