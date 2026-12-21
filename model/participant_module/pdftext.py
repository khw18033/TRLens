"""PDF text extraction (pypdfium2) and splitting into page-anchored passages."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?;])\s+(?=[\"'(\[A-Z0-9])")
_DOT_LEADER = re.compile(r"\.\s?\.\s?\.\s?\.")
_REFERENCE_HINT = re.compile(
    r"(doi\.org|https?://|\bv\.\s?\d+|\bp\.\s?\d+|\b(?:19|20)\d\d[a-z]?,\s)", re.IGNORECASE
)
_BOILERPLATE = (
    "any use of trade, firm, or product names",
    "although this information product",
    "for more information on the usgs",
    "to order usgs information products",
    "u.s. department of the interior",
    "suggested citation",
    "permission must be secured from the copyright owner",
)


# v7 (page_filter): entries of a reference list ("Hazel, J.E., Jr., ..., 2008, Monitoring ...").
# In-text citations are written "(Hazel and others, 2008)" and do not match.
_REF_INITIALS = re.compile(r"\b[A-Z][a-zA-Z'\-]+,\s+(?:[A-Z]\.\s?){1,3}(?:,|\sand\b|\s?Jr\.)")
_REF_YEAR = re.compile(r"\b(?:19|20)\d\d[a-z]?,\s+[A-Z\[“\"]")


def is_reference_passage(text: str) -> bool:
    """True for a passage that reads like reference-list entries."""
    initials = len(_REF_INITIALS.findall(text))
    return initials >= 2 or (initials >= 1 and len(_REF_YEAR.findall(text)) >= 1)


# v8 (back_filter): back matter that the v7 filter misses: reference entries without author
# initials (agency authors: "Geological Survey Techniques and Methods, book 11, chap. D1, 102 p.")
# and the last pages (back cover, "For more information ... contact Director", "Publishing
# support"). Web addresses alone do not count: report text often points to data and web maps.
_BACK_HINT = re.compile(
    r"(ISSN|\bchap\.\s?[A-Z0-9]|\b\d+\s?p\.(?!\s?m\.)|\bbook\s\d+|\[Also available|"
    r"\baccessed\s(?:on\s)?(?:January|February|March|April|May|June|July|August|September|"
    r"October|November|December)|Publishing support|For more information (?:about|concerning|on)|"
    r"contact:?\s+Director|Manuscript approved|"
    r"(?:Investigations|Open-File|Data|Water-Resources|Professional|Techniques and Methods|Fact)"
    r"\s(?:Report|Series|Paper|Sheet|Map)\s\d{4}[–-])",
    re.IGNORECASE,
)


def is_back_matter(text: str) -> bool:
    """True for a passage with two different kinds of reference or back-cover hints."""
    kinds = {re.search(r"[a-z\[]+", m.group(0).lower()).group() for m in _BACK_HINT.finditer(text)}
    return len(kinds) >= 2


def is_back_cover(text: str) -> bool:
    """True for a last page that is the report's back cover (series, ISSN, doi)."""
    flat = re.sub(r"\s+", " ", text)
    return len(flat) < 1500 and ("ISSN" in flat or "doi.org/" in flat)


# v8 (span_mode sentence): sentence ends for quoting. Unlike _SENTENCE_SPLIT it does not split
# after ";" or after abbreviations and initials ("Joseph E. Hazel", "chap. D1", "U.S. Army"),
# so a quote built from neighbouring sentences is always one piece of the page text.
_SENTENCE_END = re.compile(r"[.!?][\"”'’)\]]?(?=\s+[\"“'‘(\[A-Z0-9])")
_ABBREVIATION = re.compile(
    r"^(?:[A-Z]\.|(?:[A-Z]\.){2,3}|al\.|chap\.|figs?\.|eqs?\.|nos?\.|pp?\.|v\.|vol\.|sec\.|"
    r"approx\.|ca\.|cf\.|vs\.|Jr\.|Sr\.|Dr\.|Mr\.|Ms\.|St\.|Mt\.|Inc\.|Co\.|Corp\.|Ltd\.|"
    r"e\.g\.|i\.e\.|U\.S\.)$"
)


def sentence_bounds(text: str) -> list[tuple[int, int]]:
    """(start, end) of each sentence of text; text[start:end] is always a slice of the input."""
    bounds: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_END.finditer(text):
        token = text[start : match.start() + 1].split()[-1].lstrip("([“\"'‘") if text[start : match.start() + 1].split() else ""
        if _ABBREVIATION.match(token):
            continue
        end = match.end()
        if text[start:end].strip():
            bounds.append((start, end))
        start = end
        while start < len(text) and text[start].isspace():
            start += 1
    if text[start:].strip():
        bounds.append((start, len(text.rstrip())))
    return bounds


@dataclass(frozen=True)
class Passage:
    index: int
    document_id: str
    page: int  # 1-based page number in the document
    text: str


def extract_pages(pdf_path: str, max_pages: int) -> list[str]:
    """Return the text of every page (index 0 = page 1). Unreadable pages give ''."""
    import pypdfium2 as pdfium

    pages: list[str] = []
    document = pdfium.PdfDocument(pdf_path)
    try:
        count = min(len(document), max_pages)
        for number in range(count):
            text = ""
            try:
                page = document[number]
                textpage = page.get_textpage()
                text = textpage.get_text_bounded() or ""
                textpage.close()
                page.close()
            except Exception:  # noqa: BLE001 - one bad page must not stop the case
                text = ""
            pages.append(text)
    finally:
        document.close()
    return pages


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " ")
    text = text.replace("￾", "").replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)  # join words hyphenated across lines
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _is_noise(text: str) -> bool:
    lowered = text.lower()
    if len(text) < 60:
        return True
    letters = sum(ch.isalpha() for ch in text)
    if letters / max(len(text), 1) < 0.55:
        return True  # tables of numbers, axis labels
    if len(_DOT_LEADER.findall(text)) >= 2:
        return True  # table of contents
    if len(_REFERENCE_HINT.findall(text)) >= 3:
        return True  # bibliography entries
    return any(phrase in lowered for phrase in _BOILERPLATE)


def split_passages(
    document_id: str,
    pages: list[str],
    start_index: int = 0,
    min_chars: int = 220,
    max_chars: int = 520,
) -> list[Passage]:
    """Group consecutive sentences of one page into passages of about min..max characters."""
    passages: list[Passage] = []
    index = start_index
    for page_number, raw in enumerate(pages, start=1):
        text = _clean(raw)
        if not text:
            continue
        sentences = [s.strip() for s in _SENTENCE_SPLIT.split(text) if s.strip()]
        buffer: list[str] = []
        length = 0

        def flush() -> None:
            nonlocal index, buffer, length
            chunk = " ".join(buffer).strip()
            buffer, length = [], 0
            if chunk and not _is_noise(chunk):
                passages.append(Passage(index, document_id, page_number, chunk[: max_chars + 200]))
                index += 1

        for sentence in sentences:
            if len(sentence) > max_chars:  # very long "sentence" (lists, run-on text)
                if buffer:
                    flush()
                for cut in range(0, len(sentence), max_chars):
                    buffer, length = [sentence[cut : cut + max_chars]], max_chars
                    flush()
                continue
            buffer.append(sentence)
            length += len(sentence) + 1
            if length >= min_chars:
                flush()
        if buffer:
            flush()
    return passages
