"""TTO feedback notes: the checks of POST and PATCH (422 INVALID_FEEDBACK) and the export
files. A note is 23 fields, kept apart from the gateway's result and linked to it by
assessment_id (= the gateway job_id) and result_hash (db.py, table feedback).
"""
from __future__ import annotations

import csv
import io
import json
from typing import Any

from .checks import NOT_TEXT, _lone_surrogate

# What the screen sends with POST (14 fields); the backend fills the other 9.
SENT = ("assessment_id", "target_type", "target_id", "trl", "criterion_id", "evidence_id", "document_id",
        "page", "bbox_norm", "note", "category", "selected_text", "snapshot_path", "ui_version")
# The 23 fields in the order of API_v3.md (responses and export files).
FIELDS = ("feedback_id", "assessment_id", "result_hash", "target_type", "target_id", "trl", "criterion_id",
          "evidence_id", "document_id", "document_sha256", "page", "bbox_norm", "note", "category",
          "selected_text", "snapshot_path", "model_package_sha256", "ui_version", "created_at", "updated_at",
          "review_status", "reviewed_at", "reviewer_note")
TARGET_TYPES = ("trl_result", "level", "rationale", "criterion", "evidence", "pdf_region")
CATEGORIES = ("evidence_mismatch", "wrong_status", "wrong_trl", "missing_evidence", "crop_location",
              "clarification_request", "other")
EDITABLE = ("note", "category")                         # PATCH changes these only
TEXT_FIELDS = ("target_id", "criterion_id", "evidence_id", "selected_text", "snapshot_path", "ui_version")
SQLITE_INT_MAX = 2 ** 63 - 1                            # an INTEGER column holds no more


def _int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _note_and_category(body: dict) -> list[str]:
    out = []
    if "note" in body:
        note = body["note"]
        if not (isinstance(note, str) and note.strip()):
            out.append("note: a non-blank string")
        elif _lone_surrogate(note):
            out.append(f"note: {NOT_TEXT}")
    if "category" in body and body["category"] not in CATEGORIES:
        out.append("category: one of " + ", ".join(CATEGORIES))
    return out


def post_problems(note: dict) -> list[str]:
    """Why a POST body (the 14 fields, absent ones as null) is not a note; [] when it is. The case
    checks (finished assessment, document_id of that case) come after, in db.insert_feedback().

    API_v3.md: note, target_type, category, bbox_norm. 12/9 decision (API_v3.md 28): the shape of the
    other fields too, so that every stored and exported note has the same field types."""
    out = _note_and_category(note)
    if note["target_type"] not in TARGET_TYPES:
        out.append("target_type: one of " + ", ".join(TARGET_TYPES))
    for key in TEXT_FIELDS + ("document_id",):
        v = note[key]
        if v is not None and not isinstance(v, str):
            out.append(f"{key}: a string or null")
        elif _lone_surrogate(v):
            out.append(f"{key}: {NOT_TEXT}")
    trl = note["trl"]
    if trl is not None and not (_int(trl) and 1 <= trl <= 9):
        out.append("trl: an integer from 1 to 9, or null")
    page = note["page"]
    if page is not None and not (_int(page) and 1 <= page <= SQLITE_INT_MAX):
        out.append("page: an integer from 1, or null")
    box = note["bbox_norm"]
    if note["target_type"] == "pdf_region":
        if not (isinstance(box, list) and len(box) == 4 and all(_number(v) and 0 <= v <= 1 for v in box)):
            out.append("bbox_norm: [x, y, w, h], four numbers from 0 to 1")
        if note["document_id"] is None:
            out.append("document_id: required for pdf_region")
        if page is None:
            out.append("page: required for pdf_region")
    elif box is not None:
        out.append("bbox_norm: null unless target_type is pdf_region")
    return out


def patch_problems(fields: dict) -> list[str]:
    """Why a PATCH body (note and/or category; other fields already dropped) cannot be applied."""
    return _note_and_category(fields)


def read_body(raw: bytes) -> Any:
    """The JSON value of a request body, or None when it is not UTF-8 JSON (the caller then answers
    422 "body: a JSON object"). Deep nesting raises RecursionError in the decoder: also None."""
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None


# ---------------------------------------------------------------- export (GET /api/feedback/export)

def export_json(notes: list[dict]) -> bytes:
    """A JSON array of notes, 23 fields each in API order."""
    return json.dumps(notes, ensure_ascii=False, indent=2).encode("utf-8")


def _cell(key: str, v: Any) -> str:
    if v is None:
        return ""
    if key == "bbox_norm":
        return json.dumps(v, separators=(",", ":"))      # as JSON.stringify in the screen
    return str(v)


def export_csv(notes: list[dict]) -> bytes:
    """UTF-8 with BOM, first row the field names, CRLF line ends, null as an empty cell, bbox_norm as
    a JSON array string."""
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(FIELDS)
    for n in notes:
        w.writerow([_cell(k, n[k]) for k in FIELDS])
    return ("﻿" + buf.getvalue()).encode("utf-8")
