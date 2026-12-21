"""Upload checks of POST /api/cases: the limits of the gateway contract (Config:
max_documents 3, max_document_bytes 50 MiB, max_total_pages 300) and the total size of one request
(80 MiB in total; the gateway answers 413 above it). The bytes of each file are checked
as the screen does (static/js/upload.js inspect()): extension, size, %PDF- signature, %%EOF near the
end, /Encrypt. Pages are counted with pypdf in a separate process with a 60 s limit, so a slow or
broken PDF cannot hold the server. The gateway checks everything again.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

MAX_DOCS = 3
MAX_FILE_BYTES = 52_428_800               # 50 MiB, contract max_document_bytes
MAX_PAGES = 300                           # contract max_total_pages
MAX_TOTAL_BYTES = 83_886_080              # 80 MiB, the PDFs of one request together
MAX_BODY = 3 * MAX_FILE_BYTES + 1_048_576  # larger bodies are not read (413)
COUNT_TIMEOUT_S = 60.0

# upload.js: /\/Encrypt\s/ over the bytes decoded as latin1. JavaScript's \s matches, among the
# 256 latin1 characters, tab, LF, VT, FF, CR, space and no-break space (0xA0).
ENCRYPT = re.compile(rb"/Encrypt[\t\n\x0b\x0c\r \xa0]")


def _lone_surrogate(v: Any) -> bool:
    """A string with a lone surrogate (JSON "\\ud800"): Python reads it, but it is not UTF-8 text and
    it is refused."""
    if not isinstance(v, str):
        return False
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


NOT_TEXT = "text without lone surrogates (\\ud800-\\udfff)"


def file_reason(filename: str | None, data: bytes) -> str | None:
    """The screen's reason key for one file before its pages are counted, or None."""
    if not filename or not filename.lower().endswith(".pdf"):
        return "err.type"
    if not data:
        return "err.empty"
    if len(data) > MAX_FILE_BYTES:
        return "err.size"
    if not data.startswith(b"%PDF-") or b"%%EOF" not in data[-2048:]:
        return "err.corrupt"
    if ENCRYPT.search(data):
        return "err.encrypted"
    return None


# Run with "python -I -c": pypdf's page count for each file argument,
# printed as one JSON list (null = cannot be opened as a readable PDF).
_COUNTER = r"""
import json, sys
def count_pages(path):
    try:
        from pypdf import PdfReader
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        pages = len(reader.pages)
    except Exception:
        return None
    return pages if pages >= 1 else None
print(json.dumps([count_pages(p) for p in sys.argv[1:]]))
"""


def count_pages(files: list[Path]) -> list[int | None]:
    """Pages of each file as pypdf counts them, all in one separate process limited to 60 s (A file that
    cannot be opened, or every file when the counter fails or runs out of time, is None: its pages
    are not checked here and the gateway decides."""
    if not files:
        return []
    try:
        proc = subprocess.run([sys.executable, "-I", "-c", _COUNTER, *map(str, files)],
                              capture_output=True, timeout=COUNT_TIMEOUT_S, check=False)
        value = json.loads(proc.stdout) if proc.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        value = None
    if not isinstance(value, list) or len(value) != len(files):
        return [None] * len(files)
    return [v if isinstance(v, int) and not isinstance(v, bool) and v >= 1 else None for v in value]

