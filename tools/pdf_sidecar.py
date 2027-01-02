"""Bounded subprocess for local PDF layout inspection."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

LIMIT = 20 * 1024 * 1024


def point(matrix, x, y):
    a, b, c, d, e, f = matrix
    return (round(a*x + c*y + e, 3), round(b*x + d*y + f, 3))


def worker(extract_page, finalize=None):
    from services.parser_limits import apply_parser_limits
    apply_parser_limits()
    from io import BytesIO
    from pypdf import PdfReader

    data = sys.stdin.buffer.read(LIMIT+1)
    if len(data) > LIMIT:
        raise ValueError("PDF too large")
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise ValueError("Encrypted PDF")
    pages, chars = [], 0
    for i in range(min(50, len(reader.pages))):
        item = extract_page(reader.pages[i], i+1)
        chars += len(item["text"])
        if chars > 1_000_000:
            raise ValueError("Text limit exceeded")
        pages.append(item)
    if finalize:
        finalize(pages)
    sys.stdout.buffer.write(json.dumps(dict(sha256=hashlib.sha256(data).hexdigest(),
        truncated=len(reader.pages)>50, pages=pages), allow_nan=False).encode())


def inspect_pdf(data, module):
    if len(data) > LIMIT or not data.startswith(b"%PDF-"):
        raise ValueError("Expected a PDF up to 20 MiB")
    proc = subprocess.run([sys.executable, "-m", module, "--worker"],
                          cwd=Path(__file__).resolve().parents[1], input=data, capture_output=True, timeout=45)
    if proc.returncode:
        raise ValueError("Unable to inspect PDF layout")
    return json.loads(proc.stdout)


def cli(module, extract_page, finalize=None):
    if sys.argv[1:] == ["--worker"]:
        worker(extract_page, finalize)
    elif len(sys.argv) == 2:
        with Path(sys.argv[1]).open("rb") as stream:
            print(json.dumps(inspect_pdf(stream.read(LIMIT+1), module), indent=2))
    else:
        sys.exit(f"Usage: python -m {module} PATH.pdf")
