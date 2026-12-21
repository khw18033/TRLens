"""Make the test PDFs. Standard library only, except encrypted.pdf (pypdf).

    python web/tests/make_test_pdfs.py                 # small files, committed
    python web/tests/make_test_pdfs.py --large         # + too_large.pdf (51 MiB, not committed)
    python web/tests/make_test_pdfs.py --long          # + long_300.pdf (300 heavy pages, not committed)

Every file, its purpose and the expected behaviour are listed in web/tests/pdfs/README.md.
span_hard.expected.json holds the spans a module could return for span_hard.pdf, with the
difficulty each one tests (for tests that locate evidence on a page).
"""

from __future__ import annotations

import argparse
import json
import sys
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent / "pdfs"
PAGE_W, PAGE_H = 612, 792


# ---------------------------------------------------------------- minimal PDF writer

class Pdf:
    """Objects are added in order; object 1 is the catalog, object 2 the page tree."""

    def __init__(self) -> None:
        self.objects: list[bytes | None] = [None, None]
        self.pages: list[int] = []
        self.fonts: dict[str, int] = {}

    def add(self, body: bytes) -> int:
        self.objects.append(body)
        return len(self.objects)

    def stream(self, data: bytes, extra: str = "", compress: bool = True) -> int:
        if compress:
            data = zlib.compress(data)
            extra += " /Filter /FlateDecode"
        head = f"<< /Length {len(data)}{extra} >>\nstream\n".encode()
        return self.add(head + data + b"\nendstream")

    def helvetica(self) -> int:
        if "F1" not in self.fonts:
            self.fonts["F1"] = self.add(
                b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        return self.fonts["F1"]

    def korean(self) -> int:
        if "K1" not in self.fonts:
            desc = self.add(
                b"<< /Type /FontDescriptor /FontName /HYSMyeongJo-Medium /Flags 6 "
                b"/FontBBox [-28 -148 1001 880] /ItalicAngle 0 /Ascent 880 /Descent -148 "
                b"/CapHeight 880 /StemV 60 >>")
            cid = self.add(
                f"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /HYSMyeongJo-Medium "
                f"/CIDSystemInfo << /Registry (Adobe) /Ordering (Korea1) /Supplement 1 >> "
                f"/FontDescriptor {desc} 0 R /DW 1000 >>".encode())
            self.fonts["K1"] = self.add(
                f"<< /Type /Font /Subtype /Type0 /BaseFont /HYSMyeongJo-Medium "
                f"/Encoding /UniKS-UCS2-H /DescendantFonts [{cid} 0 R] >>".encode())
        return self.fonts["K1"]

    def page(self, content: str | bytes, images: dict[str, int] | None = None) -> None:
        data = content.encode("cp1252") if isinstance(content, str) else content
        contents = self.stream(data)
        fonts = " ".join(f"/{name} {num} 0 R" for name, num in self.fonts.items())
        xobj = ""
        if images:
            xobj = " /XObject << " + " ".join(f"/{n} {i} 0 R" for n, i in images.items()) + " >>"
        self.pages.append(self.add(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << {fonts} >>{xobj} >> /Contents {contents} 0 R >>".encode()))

    def bytes(self, title: str) -> bytes:
        kids = " ".join(f"{p} 0 R" for p in self.pages)
        self.objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
        self.objects[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(self.pages)} >>".encode()
        info = self.add(f"<< /Title ({esc(title)}) /Producer (TRLens make_test_pdfs.py) >>".encode())
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for n, body in enumerate(self.objects, start=1):
            offsets.append(len(out))
            out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(self.objects) + 1}\n0000000000 65535 f \n".encode()
        for off in offsets:
            out += f"{off:010d} 00000 n \n".encode()
        out += (f"trailer\n<< /Size {len(self.objects) + 1} /Root 1 0 R /Info {info} 0 R >>\n"
                f"startxref\n{xref}\n%%EOF\n").encode()
        return bytes(out)


def esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def lines_at(x: float, y: float, lines: list[str], size: float = 11, leading: float = 15) -> str:
    """One BT block: each line at x, going down from y."""
    parts = [f"BT /F1 {size} Tf {leading} TL {x} {y} Td"]
    for i, line in enumerate(lines):
        parts.append(("" if i == 0 else "T* ") + f"({esc(line)}) Tj")
    parts.append("ET")
    return "\n".join(parts) + "\n"


def wrap(text: str, width: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    if cur:
        lines.append(cur)
    return lines


def text_page(pdf: Pdf, heading: str, paragraphs: list[str], footer: str) -> None:
    pdf.helvetica()
    body: list[str] = []
    for para in paragraphs:
        body += wrap(para, 88) + [""]
    pdf.page(
        lines_at(72, 720, [heading], size=15)
        + lines_at(72, 690, body)
        + lines_at(72, 40, [footer], size=8))


def write(name: str, data: bytes) -> Path:
    path = OUT / name
    path.write_bytes(data)
    print(f"  {name:28s} {len(data):>12,d} bytes")
    return path


# ---------------------------------------------------------------- the documents

NOTE = "TRLens test fixture - synthetic document, not a real technical report."

OK_SHORT = [
    ("1. Concept", [
        "This synthetic report describes a groundwater recharge model for small coastal "
        "aquifers. The model couples a soil-water balance with a one-layer aquifer.",
        "The basic principle is that recharge equals infiltration minus evapotranspiration "
        "and runoff, computed on a daily time step for each grid cell.",
    ]),
    ("2. Laboratory test", [
        "The model was tested against a laboratory sand-tank experiment with controlled "
        "rainfall. Simulated water levels matched the measured levels within 3 centimetres.",
        "Measured results were compared with the acceptance criterion of 5 centimetres root "
        "mean square error defined before the test.",
    ]),
    ("3. Field application", [
        "A prototype of the model was run for one pilot catchment in a relevant environment, "
        "using observed rainfall and well levels from 2019 to 2023.",
        "The prototype has not been used in an operational forecasting system.",
    ]),
]

MULTI = {
    "multi_a.pdf": ("Document A - Method", [
        ("Method", ["The flood model solves the shallow-water equations on a 10-metre grid. "
                    "Its concept and intended application to urban drainage are described here."]),
        ("Assumptions", ["Infiltration is neglected during the first hour of each event."]),
    ]),
    "multi_b.pdf": ("Document B - Validation", [
        ("Validation", ["The model was validated against flood marks surveyed after the 2021 "
                        "event in a relevant environment. Peak depths agreed within 0.2 metres."]),
        ("Limits", ["Validation covered one river reach only."]),
    ]),
    "multi_c.pdf": ("Document C - Operations", [
        ("Operational use", ["The system model has been demonstrated in an operational "
                             "environment by the city water agency during the 2022 season."]),
        ("Next steps", ["Certification of the full system is planned."]),
    ]),
}


def make_ok_short() -> None:
    pdf = Pdf()
    for i, (heading, paras) in enumerate(OK_SHORT, start=1):
        text_page(pdf, heading, paras, f"{NOTE}  Page {i}")
    write("ok_short.pdf", pdf.bytes("Synthetic groundwater recharge model"))


def make_multi() -> None:
    for name, (title, sections) in MULTI.items():
        pdf = Pdf()
        for i, (heading, paras) in enumerate(sections, start=1):
            text_page(pdf, f"{title}: {heading}", paras, f"{NOTE}  Page {i}")
        write(name, pdf.bytes(title))


def make_too_many_pages() -> None:
    pdf = Pdf()
    pdf.helvetica()
    for i in range(1, 302):
        pdf.page(lines_at(72, 720, [f"Page {i} of 301 - limit test (the limit is 300 pages)."]))
    write("too_many_pages.pdf", pdf.bytes("301 pages"))


def make_objstm_301() -> None:
    """301 pages whose page objects sit in compressed object streams (PDF 1.5) with a cross-reference
    stream, as most current PDF tools write them. Searching the bytes for /Type /Page finds none:
    a regex page count gives 0, a PDF reader 301 (one over the limit)."""
    n = 301
    font, first_page = 3, 4
    content0 = first_page + n                      # content streams: content0 .. content0 + n - 1
    objstm, xref_no = content0 + n, content0 + n + 1
    inner = {1: b"<< /Type /Catalog /Pages 2 0 R >>",
             2: (f"<< /Type /Pages /Kids [{' '.join(f'{first_page + i} 0 R' for i in range(n))}] "
                 f"/Count {n} >>").encode(),
             font: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"}
    for i in range(n):
        inner[first_page + i] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
                                 f"/Resources << /Font << /F1 {font} 0 R >> >> /Contents {content0 + i} 0 R >>").encode()
    nums = sorted(inner)
    bodies, offs, pos = [], [], 0
    for num in nums:
        offs.append(pos)
        bodies.append(inner[num] + b"\n")
        pos += len(bodies[-1])
    head = " ".join(f"{num} {off}" for num, off in zip(nums, offs)).encode() + b"\n"
    packed = zlib.compress(head + b"".join(bodies))

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    where: dict[int, int] = {}
    for i in range(n):
        data = zlib.compress(lines_at(72, 720, [f"Page {i + 1} of {n} - object stream test "
                                                f"(pages are inside compressed object streams)."]).encode("cp1252"))
        where[content0 + i] = len(out)
        out += (f"{content0 + i} 0 obj\n<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode()
                + data + b"\nendstream\nendobj\n")
    where[objstm] = len(out)
    out += (f"{objstm} 0 obj\n<< /Type /ObjStm /N {len(nums)} /First {len(head)} /Length {len(packed)} "
            f"/Filter /FlateDecode >>\nstream\n").encode() + packed + b"\nendstream\nendobj\n"
    where[xref_no] = len(out)
    rows = bytearray()
    for num in range(xref_no + 1):                  # /W [1 4 2]
        if num == 0:
            rows += bytes([0]) + (0).to_bytes(4, "big") + (65535).to_bytes(2, "big")
        elif num in inner:
            rows += bytes([2]) + objstm.to_bytes(4, "big") + nums.index(num).to_bytes(2, "big")
        else:
            rows += bytes([1]) + where[num].to_bytes(4, "big") + (0).to_bytes(2, "big")
    xdata = zlib.compress(bytes(rows))
    out += (f"{xref_no} 0 obj\n<< /Type /XRef /Size {xref_no + 1} /W [1 4 2] /Root 1 0 R "
            f"/Length {len(xdata)} /Filter /FlateDecode >>\nstream\n").encode() + xdata + b"\nendstream\nendobj\n"
    out += f"startxref\n{where[xref_no]}\n%%EOF\n".encode()
    write("objstm_301.pdf", bytes(out))


def make_resaved_160() -> None:
    """160 pages saved, then saved again as an incremental update that rewrites every page object (as
    editors, signing and metadata tools do). The old objects stay in the file: a regex page count
    gives 320 (over the limit), a PDF reader 160."""
    n = 160
    pdf = Pdf()
    pdf.helvetica()
    for i in range(1, n + 1):
        pdf.page(lines_at(72, 720, [f"Page {i} of {n} - incremental update test (the file was saved twice)."]))
    base = pdf.bytes("Saved twice")
    prev = int(base.rsplit(b"startxref", 1)[1].split()[0])
    out = bytearray(base)
    entries = []
    for num in pdf.pages:
        body = pdf.objects[num - 1].replace(b"<< /Type /Page ", b"<< /Type /Page /Rotate 0 ", 1)
        entries.append((num, len(out)))
        out += f"{num} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 1\n0000000000 65535 f \n"      # free-list head, as editors write it
    for num, off in entries:                        # one subsection per object is valid
        out += f"{num} 1\n{off:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(pdf.objects) + 1} /Root 1 0 R /Prev {prev} >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    write("resaved_160.pdf", bytes(out))


def make_too_large() -> None:
    pdf = Pdf()
    text_page(pdf, "Size limit test", ["This file carries 51 MiB of padding (limit 50 MiB)."],
              NOTE)
    pdf.stream(b" " * (51 * 1024 * 1024), compress=False)  # unreferenced padding stream
    write("too_large.pdf", pdf.bytes("51 MiB"))


LONG_WORDS = ("model streamflow gauge calibration validation basin runoff precipitation sensor discharge "
              "station network daily period parameter uncertainty observed simulated efficiency error field "
              "laboratory prototype tested environment operational data record interval estimate regression "
              "survey water level aquifer recharge sediment channel flood drought reservoir release").split()


def long_text(page: int, n_lines: int) -> list[str]:
    """Deterministic filler text (a linear congruential sequence over LONG_WORDS)."""
    x, lines = page * 7919 + 13, []
    for _ in range(n_lines):
        words = []
        while sum(len(w) + 1 for w in words) < 92:
            x = (x * 1103515245 + 12345) % 2**31
            words.append(LONG_WORDS[x % len(LONG_WORDS)])
        lines.append(" ".join(words))
    return lines


def make_long() -> None:
    """300 pages (the limit) that are costly to draw: 2 columns of 8 pt text on every page, a
    vector chart of 4000 segments on every 5th page and a 1600 x 2000 grey photo-like image on every
    25th page. A quotation for the locator is on pages 150 and 300. For the low-spec check of step 5."""
    pdf = Pdf()
    pdf.helvetica()
    w, h = 1600, 2000
    x, rows = 1, bytearray()
    for r in range(h):
        for c in range(w):
            x = (x * 1103515245 + 12345) % 2**31
            rows.append(((r * 255 // h + c * 255 // w) // 2 + (x >> 24)) & 0xFF)
    img = pdf.stream(bytes(rows), extra=(f" /Type /XObject /Subtype /Image /Width {w} /Height {h} "
                                         "/ColorSpace /DeviceGray /BitsPerComponent 8"))
    for p in range(1, 301):
        text = long_text(p, 120)
        content = lines_at(54, 750, [f"Long report test - page {p} of 300"], size=12)
        content += lines_at(54, 730, [t[:46] for t in text[:80]], size=8, leading=8.6)
        content += lines_at(318, 730, [t[46:92] for t in text[:80]], size=8, leading=8.6)
        if p in (150, 300):
            content += lines_at(54, 30, ["The prototype gauge network was operated in the field for three "
                                         "full years without loss of record."], size=8)
        else:
            content += lines_at(54, 30, [f"{NOTE}  Page {p}"], size=8)
        images = None
        if p % 5 == 0:
            pts, y = [], 0.0
            for i in range(4000):
                x = (x * 1103515245 + 12345) % 2**31
                y = max(-1.0, min(1.0, y + ((x >> 16) % 201 - 100) / 1000))
                pts.append(f"{60 + i * 0.12:.2f} {300 + y * 60:.2f} {'m' if i == 0 else 'l'}")
            content += "q 0.4 w 0 0 0.6 RG\n" + "\n".join(pts) + "\nS Q\n"
        if p % 25 == 0:
            content += "q 240 0 0 300 186 60 cm /Im1 Do Q\n"
            images = {"Im1": img}
        pdf.page(content, images=images)
    write("long_300.pdf", pdf.bytes("300-page low-spec test"))


def make_truncated(ok: Path) -> None:
    data = ok.read_bytes()
    write("truncated.pdf", data[: len(data) // 2])


def make_fake() -> None:
    write("fake.pdf", b"This is a plain text file with a .pdf extension, not a PDF.\n")


def make_encrypted(ok: Path) -> None:
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        print("  encrypted.pdf                skipped (pypdf not installed)")
        return
    writer = PdfWriter(clone_from=PdfReader(ok))
    writer.encrypt(user_password="link", owner_password="link-owner", algorithm="RC4-128")
    path = OUT / "encrypted.pdf"
    with path.open("wb") as fh:
        writer.write(fh)
    print(f"  {'encrypted.pdf':28s} {path.stat().st_size:>12,d} bytes  (user password: link)")


# 5x7 bitmap font for the scanned page (upper case, digits, a few signs)
GLYPHS = {
    "A": "01110100011000111111100011000110001", "B": "11110100011111010001100011000111110",
    "C": "01110100011000010000100001000101110", "D": "11110100011000110001100011000111110",
    "E": "11111100001111010000100001000011111", "F": "11111100001111010000100001000010000",
    "G": "01110100011000010111100011000101111", "H": "10001100011111110001100011000110001",
    "I": "01110001000010000100001000010001110", "J": "00111000100001000010100101001001100",
    "K": "10001100101010011000101001001010001", "L": "10000100001000010000100001000011111",
    "M": "10001110111010110101100011000110001", "N": "10001110011010110011100011000110001",
    "O": "01110100011000110001100011000101110", "P": "11110100011000111110100001000010000",
    "Q": "01110100011000110001101011001001101", "R": "11110100011000111110101001001010001",
    "S": "01111100001000001110000010000111110", "T": "11111001000010000100001000010000100",
    "U": "10001100011000110001100011000101110", "V": "10001100011000110001100010101000100",
    "W": "10001100011000110101101011010101010", "X": "10001100010101000100010101000110001",
    "Y": "10001100010101000100001000010000100", "Z": "11111000010001000100010001000011111",
    "0": "01110100011001110101110011000101110", "1": "00100011000010000100001000010001110",
    "2": "01110100010000100010001000100011111", "3": "11111000100010000010000011000101110",
    "4": "00010001100101010010111110001000010", "5": "11111100001111000001000011000101110",
    "6": "00110010001000011110100011000101110", "7": "11111000010001000100010000100001000",
    "8": "01110100011000101110100011000101110", "9": "01110100011000101111000010001001100",
    ".": "00000000000000000000000000110001100", "-": "00000000000000011111000000000000000",
    ",": "00000000000000000000001100010001000", " ": "0" * 35,
}


def make_scanned() -> None:
    """One page that is only an image of text: no text layer at all."""
    text = ["SCANNED PAGE - NO TEXT LAYER.", "THE MODEL WAS TESTED IN A LABORATORY TANK.",
            "MEASURED LEVELS MATCHED WITHIN 3 CM.", "TRLens TEST FIXTURE - SYNTHETIC."]
    scale = 2
    w = max(len(line) for line in text) * 6 * scale + 20
    h = len(text) * 10 * scale + 20
    rows = [bytearray(b"\xff" * w) for _ in range(h)]
    for li, line in enumerate(text):
        for ci, ch in enumerate(line):
            bits = GLYPHS.get(ch, GLYPHS[" "])
            for r in range(7):
                for c in range(5):
                    if bits[r * 5 + c] == "1":
                        for dy in range(scale):
                            for dx in range(scale):
                                x = 10 + (ci * 6 + c) * scale + dx
                                y = 10 + (li * 10 + r) * scale + dy
                                if x < w:
                                    rows[y][x] = 0
    pdf = Pdf()
    img = pdf.stream(b"".join(rows), extra=(
        f" /Type /XObject /Subtype /Image /Width {w} /Height {h} "
        "/ColorSpace /DeviceGray /BitsPerComponent 8"))
    pdf.page(f"q {w} 0 0 {h} 46 {PAGE_H - 120 - h} cm /Im1 Do Q\n".encode(), images={"Im1": img})
    write("scanned.pdf", pdf.bytes("Scanned page"))


# span_hard: what a module may quote, and why it is hard to find on the page
SPAN_HARD = {
    "two_column": {
        "page": 1,
        "left": ["The calibrated model reproduced", "observed streamflow at all four",
                 "gauges with a Nash-Sutcliffe", "efficiency above 0.7 during the",
                 "validation period."],
        "right": ["Independent data from 2020 were", "withheld for testing and were not",
                  "used during calibration of the", "model parameters."],
    },
    "hyphenated": {
        "page": 2,
        "lines": ["Results of the demonstration show that the forecasting sys-",
                  "tem was operated by agency staff without developer assist-",
                  "ance for twelve consecutive months in the operational envi-",
                  "ronment of the regional water authority."],
    },
    "table": {"page": 3},
}


def make_span_hard() -> None:
    pdf = Pdf()
    pdf.helvetica()
    sh = SPAN_HARD
    # page 1: two columns; a reader that goes line by line across the page mixes them
    pdf.page(lines_at(72, 720, ["1. Validation results (two columns)"], size=15)
             + lines_at(72, 690, sh["two_column"]["left"])
             + lines_at(320, 690, sh["two_column"]["right"])
             + lines_at(72, 40, [f"{NOTE}  Page 1"], size=8))
    # page 2: words broken with a hyphen at the end of the line
    pdf.page(lines_at(72, 720, ["2. Demonstration (hyphenated line breaks)"], size=15)
             + lines_at(72, 690, sh["hyphenated"]["lines"])
             + lines_at(72, 40, [f"{NOTE}  Page 2"], size=8))
    # page 3: a table; one sentence wraps inside its cell
    grid = ("0.5 w 72 560 m 540 560 l S 72 610 m 540 610 l S 72 660 m 540 660 l S "
            "72 690 m 540 690 l S 72 560 m 72 690 l S 250 560 m 250 690 l S "
            "540 560 m 540 690 l S\n")
    cells = (lines_at(80, 675, ["Test"], size=10) + lines_at(258, 675, ["Result"], size=10)
             + lines_at(80, 645, ["Bench test, 2019"], size=10)
             + lines_at(258, 645, ["Pump efficiency met the 80 percent", "acceptance criterion."],
                        size=10, leading=12)
             + lines_at(80, 595, ["Field trial, 2021"], size=10)
             + lines_at(258, 595, ["Prototype operated for 400 hours", "in a relevant environment."],
                        size=10, leading=12))
    pdf.page(lines_at(72, 720, ["3. Test summary (table)"], size=15).encode() + grid.encode()
             + cells.encode() + lines_at(72, 40, [f"{NOTE}  Page 3"], size=8).encode())
    write("span_hard.pdf", pdf.bytes("Hard spans"))

    expected = [
        {"page": 1, "difficulty": "two_column",
         "span": "The calibrated model reproduced observed streamflow at all four gauges with a "
                 "Nash-Sutcliffe efficiency above 0.7 during the validation period.",
         "note": "left column only; line-by-line extraction interleaves the right column"},
        {"page": 1, "difficulty": "two_column",
         "span": "Independent data from 2020 were withheld for testing and were not used during "
                 "calibration of the model parameters.",
         "note": "right column only"},
        {"page": 2, "difficulty": "hyphenated",
         "span": "the forecasting system was operated by agency staff without developer "
                 "assistance for twelve consecutive months in the operational environment",
         "note": "module text with the hyphens removed ('sys-' + 'tem' = 'system')"},
        {"page": 2, "difficulty": "hyphenated_raw",
         "span": "the forecasting sys- tem was operated by agency staff without developer "
                 "assist- ance",
         "note": "module text that keeps the hyphen and the line break as a space"},
        {"page": 3, "difficulty": "table_cell",
         "span": "Pump efficiency met the 80 percent acceptance criterion.",
         "note": "sentence wraps inside one table cell"},
        {"page": 3, "difficulty": "table_row",
         "span": "Field trial, 2021 Prototype operated for 400 hours in a relevant environment.",
         "note": "crosses from the first column to the second in one row"},
        {"page": 2, "difficulty": "not_on_page",
         "span": "The system was certified by an independent laboratory.",
         "note": "not in the document: must end as 'location not found', never a wrong box"},
    ]
    (OUT / "span_hard.expected.json").write_text(
        json.dumps(expected, indent=2) + "\n", encoding="utf-8")
    print(f"  {'span_hard.expected.json':28s} {len(expected)} spans")


def make_korean() -> None:
    pdf = Pdf()
    pdf.korean()
    pdf.helvetica()
    korean = ["지하수 함양 모델 시험 보고서", "모델을 실험실 수조에서 시험하였다.",
              "측정 수위와 모의 수위의 차이는 3 센티미터 이내였다."]
    parts = ["BT /K1 14 Tf 18 TL 72 720 Td"]
    for i, line in enumerate(korean):
        hexs = line.encode("utf-16-be").hex().upper()
        parts.append(("" if i == 0 else "T* ") + f"<{hexs}> Tj")
    parts.append("ET")
    content = ("\n".join(parts) + "\n").encode() + lines_at(
        72, 40, [f"{NOTE} Korean text: only English documents are supported."], size=8
    ).encode()
    pdf.page(content)
    write("korean.pdf", pdf.bytes("Korean report"))


def make_non_english() -> None:
    """Latin-script text that is not English (French): the upload screen should warn."""
    paras = [
        "Le modèle de recharge des eaux souterraines a été testé dans un bassin de laboratoire. "
        "Les niveaux mesurés et simulés diffèrent de moins de trois centimètres pendant toute la durée de l'essai.",
        "Une campagne de mesures sur le terrain est prévue pour la saison prochaine. Les capteurs seront installés "
        "dans six puits d'observation situés le long de la rivière, à des distances croissantes de la berge.",
        "Les résultats préliminaires montrent que la méthode reste stable lorsque les pluies sont intenses. "
        "Toutefois, la calibration dépend fortement de la conductivité hydraulique, qui varie beaucoup selon le site.",
        "Prochaines étapes : valider le modèle complet avec des données indépendantes, rédiger le manuel "
        "d'utilisation et former les techniciens régionaux à son emploi quotidien.",
    ]
    pdf = Pdf()
    text_page(pdf, "Rapport d'essai du modèle de recharge", paras, f"{NOTE}  French text")
    write("non_english.pdf", pdf.bytes("Rapport d'essai"))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--large", action="store_true", help="also write too_large.pdf (51 MiB)")
    ap.add_argument("--long", action="store_true", help="also write long_300.pdf (300 heavy pages)")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    print(f"writing to {OUT}")
    make_ok_short()
    make_multi()
    make_too_many_pages()
    make_objstm_301()
    make_resaved_160()
    make_truncated(OUT / "ok_short.pdf")
    make_fake()
    make_encrypted(OUT / "ok_short.pdf")
    make_scanned()
    make_span_hard()
    make_korean()
    make_non_english()
    if args.large:
        make_too_large()
    if args.long:
        make_long()
    return 0


if __name__ == "__main__":
    sys.exit(main())
