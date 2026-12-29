"""SQLite store of the TRLens web server: cases, their PDFs, the gateway's job as received, the TTO
review and feedback notes.

One file, <data_dir>/trlens.db; uploaded PDFs are files in <data_dir>/pdfs/<case>/. Every change
is one transaction. The gateway is called by the browser (gateway contract, Bearer token); this
store keeps what the browser hands over, unchanged: the PublicJob is stored as the exact JSON text
the gateway sent, so reports can carry the original result.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .feedback import FIELDS as FEEDBACK_FIELDS

log = logging.getLogger("trlens")

# Schema version 0: the tables as they were before PRAGMA user_version was used. Do not change it: a
# change of the schema is a new step in MIGRATIONS below, so a new store and an old one end up the same.
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (
    seq             INTEGER PRIMARY KEY AUTOINCREMENT,   -- creation order; id is "c<seq>"
    id              TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    uploaded_by     TEXT NOT NULL,                       -- developer | tto
    sample          TEXT,                                -- sample job name, or NULL for a live case
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    status          TEXT NOT NULL,                       -- see STATUSES
    idempotency_key TEXT,
    job_location    TEXT,
    job_id          TEXT,                                -- the gateway job_id; a sample: sample-<id>-<fixture job_id>
    job             TEXT,                                -- PublicJob JSON text exactly as received
    result_hash     TEXT,                                -- sha256 of the result object (canonical JSON)
    link_error      TEXT,                                -- JSON {code, message, http, retryable} or NULL
    review          TEXT,                                -- JSON, the TTO review
    review_state    TEXT NOT NULL DEFAULT 'none',        -- none | in_progress | done
    reviewed_at     TEXT
);
CREATE TABLE IF NOT EXISTS documents (
    case_ref      TEXT NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    position      INTEGER NOT NULL,                      -- 0-based upload order (= order of the parts sent)
    local_id      TEXT NOT NULL,                         -- P1, P2, P3
    document_id   TEXT,                                  -- the gateway's id, set when the job arrives
    filename      TEXT NOT NULL,
    title         TEXT NOT NULL,
    size_bytes    INTEGER,
    page_count    INTEGER,
    sha256        TEXT,
    source        TEXT NOT NULL,                         -- upload | fixture | missing
    source_name   TEXT,
    PRIMARY KEY (case_ref, position)
);
CREATE TABLE IF NOT EXISTS feedback (      -- not linked to cases(id): a note outlives its case
    seq                  INTEGER PRIMARY KEY AUTOINCREMENT,
    feedback_id          TEXT NOT NULL UNIQUE,
    assessment_id        TEXT NOT NULL,                  -- the gateway job_id
    result_hash          TEXT,
    target_type          TEXT NOT NULL,
    target_id            TEXT,
    trl                  INTEGER,
    criterion_id         TEXT,
    evidence_id          TEXT,
    document_id          TEXT,
    document_sha256      TEXT,
    page                 INTEGER,
    bbox_norm            TEXT,
    note                 TEXT NOT NULL,
    category             TEXT NOT NULL,
    selected_text        TEXT,
    snapshot_path        TEXT,
    model_package_sha256 TEXT,
    ui_version           TEXT,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL,
    review_status        TEXT NOT NULL,
    reviewed_at          TEXT,
    reviewer_note        TEXT
);
CREATE INDEX IF NOT EXISTS feedback_assessment ON feedback (assessment_id);
"""

# Schema steps after version 0, in order: MIGRATIONS[n - 1] takes a store from version n - 1 to n
# (PRAGMA user_version). Each step runs in one transaction with the version change, so a store is never
# left half migrated. Append new steps; never edit one that was released.
MIGRATIONS: list[tuple[str, ...]] = [
    # 1: accounts (docs/DESIGN_F2_F3_ko.md, section 3). The tables exist in every run mode and stay empty
    # while accounts are off, so switching accounts on later needs no other schema.
    (
        """CREATE TABLE users (
            seq            INTEGER PRIMARY KEY AUTOINCREMENT,
            id             TEXT NOT NULL UNIQUE,                -- "u<seq>"
            email          TEXT NOT NULL UNIQUE COLLATE NOCASE,
            display_name   TEXT NOT NULL,
            organization   TEXT,
            password_hash  TEXT NOT NULL,
            role           TEXT NOT NULL,                       -- developer | tto | admin (held)
            requested_role TEXT NOT NULL,                       -- developer | tto (chosen at sign-up)
            tto_status     TEXT NOT NULL DEFAULT 'none',        -- none | pending | approved | rejected
            disabled       INTEGER NOT NULL DEFAULT 0,
            created_at     TEXT NOT NULL,
            updated_at     TEXT NOT NULL,
            last_login_at  TEXT
        )""",
        """CREATE TABLE sessions (
            token_hash   TEXT PRIMARY KEY,                      -- sha256 of the cookie value
            user_id      TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf_token   TEXT NOT NULL,
            created_at   TEXT NOT NULL,
            expires_at   TEXT NOT NULL,
            last_seen_at TEXT NOT NULL
        )""",
        "CREATE INDEX sessions_user ON sessions (user_id)",
        """CREATE TABLE audit_log (
            seq      INTEGER PRIMARY KEY AUTOINCREMENT,
            at       TEXT NOT NULL,
            user_id  TEXT,                                      -- NULL: no account (a failed sign-in)
            action   TEXT NOT NULL,
            case_ref TEXT,
            detail   TEXT                                       -- JSON or NULL
        )""",
        "CREATE INDEX audit_user ON audit_log (user_id, seq)",
        "CREATE INDEX audit_case ON audit_log (case_ref, seq)",
        # Accounts are disabled, not deleted, so these carry no foreign key: NULL while accounts are off.
        "ALTER TABLE cases ADD COLUMN owner_id TEXT",  # the account that uploaded the case
        "ALTER TABLE cases ADD COLUMN reviewer_id TEXT",  # the TTO account that last saved the review
        "ALTER TABLE feedback ADD COLUMN author_id TEXT",  # the TTO account that wrote the note
        "CREATE INDEX cases_owner ON cases (owner_id)",
    ),
]
SCHEMA_VERSION = len(MIGRATIONS)

# submitting: stored here, being sent to the gateway; not_sent: the gateway refused it or could not be
# reached (link_error); queued/running: the gateway's job status; completed/abstained/failed: finished
# with that result.assessment_status; error: the gateway's terminal error state.
STATUSES = ("submitting", "not_sent", "queued", "running", "completed", "abstained", "failed", "error")
REVIEW_STATES = ("none", "in_progress", "done")

_db_path: Path | None = None


def init(data_dir: Path) -> None:
    global _db_path
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "pdfs").mkdir(exist_ok=True)
    ignore = data_dir / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n", encoding="utf-8")
    _db_path = data_dir / "trlens.db"
    with tx() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
    migrate(_db_path)


def migrate(path: Path) -> None:
    """Brings the store at path to SCHEMA_VERSION, one step per transaction. A store written by a newer
    TRLens is refused: this version does not know its tables and could damage them."""
    con = sqlite3.connect(path, timeout=30, isolation_level=None)   # transactions are begun here
    try:
        while True:
            # IMMEDIATE: a second server starting on the same store waits here, then sees the new version
            con.execute("BEGIN IMMEDIATE")
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                con.execute("ROLLBACK")
                raise RuntimeError(f"{path}: schema version {version} is newer than this TRLens "
                                   f"(version {SCHEMA_VERSION}); update TRLens")
            if version == SCHEMA_VERSION:
                con.execute("COMMIT")
                return
            try:
                for statement in MIGRATIONS[version]:
                    con.execute(statement)
                con.execute(f"PRAGMA user_version = {version + 1}")
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
            log.info("TRLens: store %s migrated to schema version %d", path, version + 1)
    finally:
        con.close()


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    if _db_path is None:
        raise RuntimeError("db.init() was not called")
    con = sqlite3.connect(_db_path, timeout=30)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        with con:
            yield con
    finally:
        con.close()


def _loads(text: str | None) -> Any:
    return None if text is None else json.loads(text)


def result_hash(job: dict) -> str | None:
    r = job.get("result")
    if r is None:
        return None
    return hashlib.sha256(json.dumps(r, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def status_of(job: dict) -> str:
    s = job.get("status")
    if s == "finished":
        a = (job.get("result") or {}).get("assessment_status")
        return a if a in ("completed", "abstained", "failed") else "failed"
    return s if s in ("queued", "running", "error") else "running"


def _documents(con: sqlite3.Connection, case_ref: str) -> list[dict]:
    rows = con.execute("SELECT * FROM documents WHERE case_ref = ? ORDER BY position", (case_ref,))
    return [{"position": r["position"], "local_id": r["local_id"], "document_id": r["document_id"],
             "filename": r["filename"], "title": r["title"], "size_bytes": r["size_bytes"],
             "page_count": r["page_count"], "sha256": r["sha256"], "source": r["source"],
             "available": r["source"] != "missing"} for r in rows]


def _user_name(con: sqlite3.Connection, user_id: str | None) -> str | None:
    """The display name of an account, shown as who uploaded a case (None while accounts are off)."""
    if user_id is None:
        return None
    u = con.execute("SELECT display_name FROM users WHERE id = ?", (user_id,)).fetchone()
    return u["display_name"] if u else None


def to_case(con: sqlite3.Connection, r: sqlite3.Row) -> dict:
    return {
        "id": r["id"], "title": r["title"], "uploaded_by": r["uploaded_by"], "sample": r["sample"],
        "created_at": r["created_at"], "updated_at": r["updated_at"], "status": r["status"],
        "idempotency_key": r["idempotency_key"], "job_location": r["job_location"], "job_id": r["job_id"],
        "job": _loads(r["job"]), "result_hash": r["result_hash"], "link_error": _loads(r["link_error"]),
        "review": _loads(r["review"]), "review_state": r["review_state"], "reviewed_at": r["reviewed_at"],
        "owner_id": r["owner_id"], "owner_name": _user_name(con, r["owner_id"]), "reviewer_id": r["reviewer_id"],
        "documents": _documents(con, r["id"]),
    }


def list_cases() -> list[dict]:
    with tx() as con:
        return [to_case(con, r) for r in con.execute("SELECT * FROM cases ORDER BY seq").fetchall()]


def get_case(case_ref: str) -> dict | None:
    with tx() as con:
        r = con.execute("SELECT * FROM cases WHERE id = ?", (case_ref,)).fetchone()
        return to_case(con, r) if r else None


def job_text(case_ref: str) -> str | None:
    with tx() as con:
        r = con.execute("SELECT job FROM cases WHERE id = ?", (case_ref,)).fetchone()
        return r["job"] if r else None


def insert_case(title: str, uploaded_by: str, sample: str | None, now: str, docs: list[dict],
                idempotency_key: str | None = None, job_raw: str | None = None, place_files=None,
                owner_id: str | None = None) -> dict:
    """Stores a new case with its documents in one transaction. job_raw: the PublicJob text of a
    sample case (stored as it is). place_files(case_ref) moves uploaded PDFs into place. owner_id: the
    account that uploaded it (None while accounts are off)."""
    job = json.loads(job_raw) if job_raw is not None else None
    status = status_of(job) if job else "submitting"
    with tx() as con:
        cur = con.execute(
            "INSERT INTO cases (id, title, uploaded_by, sample, created_at, updated_at, status, idempotency_key,"
            " job_id, job, result_hash, owner_id) VALUES ('', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title, uploaded_by, sample, now, now, status, idempotency_key,
             job.get("job_id") if job else None, job_raw, result_hash(job) if job else None, owner_id))
        case_ref = f"c{cur.lastrowid}"
        con.execute("UPDATE cases SET id = ? WHERE seq = ?", (case_ref, cur.lastrowid))
        if sample and job:
            # The fixture's job text stays unchanged, but every opening of a fixture shares its job_id. The
            # job_id column is the assessment_id that TTO notes are linked by, so a sample gets its own:
            # sample-<case id>-<fixture job_id>. Otherwise notes of one opening show on another.
            con.execute("UPDATE cases SET job_id = ? WHERE seq = ?",
                        (f"sample-{case_ref}-{job.get('job_id')}", cur.lastrowid))
        con.executemany(
            "INSERT INTO documents (case_ref, position, local_id, document_id, filename, title, size_bytes,"
            " page_count, sha256, source, source_name) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [(case_ref, i, f"P{i + 1}", d.get("document_id"), d["filename"], d["title"], d.get("size_bytes"),
              d.get("page_count"), d.get("sha256"), d["source"], d.get("source_name")) for i, d in enumerate(docs)])
        if place_files:
            place_files(case_ref)
        return to_case(con, con.execute("SELECT * FROM cases WHERE id = ?", (case_ref,)).fetchone())


def update_case(case_ref: str, now: str, *, job_raw: str | None = None, job_location: str | None = None,
                link_error: dict | None = None, clear_error: bool = False, idempotency_key: str | None = None,
                status: str | None = None) -> dict | None:
    """PATCH /api/cases/{id}: what the browser learned from the gateway. A job sets status, job_id,
    result_hash and the gateway document ids (by position when the counts match)."""
    with tx() as con:
        r = con.execute("SELECT * FROM cases WHERE id = ?", (case_ref,)).fetchone()
        if r is None:
            return None
        sets: dict[str, Any] = {"updated_at": now}
        if idempotency_key is not None:
            sets["idempotency_key"] = idempotency_key
        if job_location is not None:
            sets["job_location"] = job_location
            if r["status"] in ("submitting", "not_sent"):
                sets["status"] = "queued"
        if clear_error:
            sets["link_error"] = None
        if link_error is not None:
            sets["link_error"] = json.dumps(link_error, ensure_ascii=False)
            # no final job yet (being sent, or waiting at the gateway): the case was not assessed
            if r["status"] in ("submitting", "running", "queued") and r["job"] is None and job_raw is None:
                sets["status"] = "not_sent"
        if status is not None:
            sets["status"] = status
        if job_raw is not None:
            job = json.loads(job_raw)
            # /stage2/v1/assess answers the job; a job_id is expected, the case's own id stands in otherwise
            sets.update(job=job_raw, job_id=job.get("job_id") or r["job_id"] or f"assess-{case_ref}",
                        status=status_of(job), result_hash=result_hash(job))
            docs = job.get("documents") or []
            n = con.execute("SELECT COUNT(*) FROM documents WHERE case_ref = ?", (case_ref,)).fetchone()[0]
            if len(docs) == n:
                for i, d in enumerate(docs):
                    con.execute("UPDATE documents SET document_id = ? WHERE case_ref = ? AND position = ?",
                                (d["document_id"], case_ref, i))
        con.execute(f"UPDATE cases SET {', '.join(k + ' = ?' for k in sets)} WHERE id = ?", (*sets.values(), case_ref))
        return to_case(con, con.execute("SELECT * FROM cases WHERE id = ?", (case_ref,)).fetchone())


def set_status(case_ref: str, status: str, now: str) -> None:
    """The sending state of a case (assess.py): submitting before, running while the gateway works."""
    with tx() as con:
        con.execute("UPDATE cases SET status = ?, updated_at = ? WHERE id = ? AND job IS NULL", (status, now, case_ref))


def set_review(case_ref: str, review: dict, state: str, now: str, reviewer_id: str | None = None) -> dict | None:
    with tx() as con:
        cur = con.execute("UPDATE cases SET review = ?, review_state = ?, reviewed_at = ?, updated_at = ?,"
                          " reviewer_id = ? WHERE id = ?",
                          (json.dumps(review, ensure_ascii=False), state, now if state == "done" else None, now,
                           reviewer_id, case_ref))
        if cur.rowcount != 1:
            return None
        return to_case(con, con.execute("SELECT * FROM cases WHERE id = ?", (case_ref,)).fetchone())


def delete_case(case_ref: str) -> bool:
    with tx() as con:
        return con.execute("DELETE FROM cases WHERE id = ?", (case_ref,)).rowcount == 1


def document(case_ref: str, doc: str) -> dict | None:
    """A document of a case by its gateway id or its local id (P1..)."""
    with tx() as con:
        r = con.execute("SELECT * FROM documents WHERE case_ref = ? AND (document_id = ? OR local_id = ?)"
                        " ORDER BY position LIMIT 1", (case_ref, doc, doc)).fetchone()
        return dict(r) if r else None


# ---------------------------------------------------------------- TTO feedback notes

def _note(r: sqlite3.Row) -> dict:
    note = {k: r[k] for k in FEEDBACK_FIELDS}
    note["bbox_norm"] = _loads(note["bbox_norm"])
    return note


def case_of_job(job_id: str) -> dict | None:
    """The case a TTO note of this assessment belongs to (as insert_feedback finds it): {id, owner_id}."""
    with tx() as con:
        r = con.execute("SELECT id, owner_id FROM cases WHERE job_id = ? AND job IS NOT NULL"
                        " ORDER BY seq DESC LIMIT 1", (job_id,)).fetchone()
        return None if r is None else {"id": r["id"], "owner_id": r["owner_id"]}


def insert_feedback(sent: dict, problems: list[str], now: str, new_id, author_id: str | None = None) -> tuple[str, Any]:
    """("ok", note), ("NOT_FOUND", None) when no case has this job, or ("INVALID", problems). author_id:
    the TTO account writing it (None while accounts are off); stored, not part of the note's fields."""
    with tx() as con:
        c = con.execute("SELECT id, job, result_hash FROM cases WHERE job_id = ? AND job IS NOT NULL"
                        " ORDER BY seq DESC LIMIT 1", (sent["assessment_id"],)).fetchone()
        if c is None:
            return "NOT_FOUND", None
        doc_sha = None
        if isinstance(sent["document_id"], str):
            d = con.execute("SELECT sha256 FROM documents WHERE case_ref = ? AND (document_id = ? OR local_id = ?)",
                            (c["id"], sent["document_id"], sent["document_id"])).fetchone()
            if d is None:
                problems = problems + ["document_id: not a document of this case"]
            else:
                doc_sha = d["sha256"]
        if problems:
            return "INVALID", problems
        job = _loads(c["job"]) or {}
        note = dict(sent, result_hash=c["result_hash"], document_sha256=doc_sha,
                    model_package_sha256=job.get("service_version"), created_at=now, updated_at=now,
                    review_status="new", reviewed_at=None, reviewer_note=None)
        note["bbox_norm"] = None if sent["bbox_norm"] is None else json.dumps(sent["bbox_norm"])
        for _ in range(10):
            note["feedback_id"] = new_id()
            try:
                cur = con.execute(f"INSERT INTO feedback ({', '.join(FEEDBACK_FIELDS)})"
                                  f" VALUES ({', '.join('?' * len(FEEDBACK_FIELDS))})",
                                  [note[k] for k in FEEDBACK_FIELDS])
                break
            except sqlite3.IntegrityError:
                continue
        else:
            raise RuntimeError("no free feedback_id")
        con.execute("UPDATE feedback SET author_id = ? WHERE seq = ?", (author_id, cur.lastrowid))
        return "ok", _note(con.execute("SELECT * FROM feedback WHERE seq = ?", (cur.lastrowid,)).fetchone())


def list_feedback(assessment_id: str | None, author_id: str | None = None) -> list[dict]:
    """The TTO notes, of one assessment and/or by one account (author_id; None: by anyone)."""
    where, args = [], []
    if assessment_id:
        where.append("assessment_id = ?"); args.append(assessment_id)
    if author_id:
        where.append("author_id = ?"); args.append(author_id)
    sql = "SELECT * FROM feedback" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY seq"
    with tx() as con:
        return [_note(r) for r in con.execute(sql, args)]


def feedback_author(feedback_id: str) -> tuple[bool, str | None]:
    """(whether the note exists, the account that wrote it)."""
    with tx() as con:
        r = con.execute("SELECT author_id FROM feedback WHERE feedback_id = ?", (feedback_id,)).fetchone()
        return (False, None) if r is None else (True, r["author_id"])


def update_feedback(feedback_id: str, fields: dict, now: str) -> dict | None:
    with tx() as con:
        sets = [f"{k} = ?" for k in fields] + ["updated_at = ?"]
        cur = con.execute(f"UPDATE feedback SET {', '.join(sets)} WHERE feedback_id = ?",
                          (*fields.values(), now, feedback_id))
        if cur.rowcount != 1:
            return None
        return _note(con.execute("SELECT * FROM feedback WHERE feedback_id = ?", (feedback_id,)).fetchone())


def delete_feedback(feedback_id: str) -> bool:
    with tx() as con:
        return con.execute("DELETE FROM feedback WHERE feedback_id = ?", (feedback_id,)).rowcount == 1


# ---------------------------------------------------------------- accounts (accounts "server" only)

def session_user(token_hash: str, now: str, idle_since: str, touch_before: str) -> dict | None:
    """The account of a session that is still valid: not past expires_at, used after idle_since, and the
    account not disabled. A session found invalid is deleted. last_seen_at is renewed only when it is
    older than touch_before, so reading the screen does not write the store on every request. The times
    are UTC stamps as main.now_utc writes them, which compare as text."""
    with tx() as con:
        r = con.execute(
            "SELECT u.id, u.email, u.display_name, u.role, u.tto_status, u.disabled, s.csrf_token,"
            " s.expires_at, s.last_seen_at FROM sessions s JOIN users u ON u.id = s.user_id"
            " WHERE s.token_hash = ?", (token_hash,)).fetchone()
        if r is None:
            return None
        if r["disabled"] or r["expires_at"] <= now or r["last_seen_at"] <= idle_since:
            con.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
        if r["last_seen_at"] < touch_before:
            con.execute("UPDATE sessions SET last_seen_at = ? WHERE token_hash = ?", (now, token_hash))
        return {k: r[k] for k in ("id", "email", "display_name", "role", "tto_status", "csrf_token")}


USER_FIELDS = ("id", "email", "display_name", "organization", "role", "requested_role", "tto_status", "disabled",
               "created_at", "updated_at", "last_login_at")


def create_user(email: str, display_name: str, organization: str | None, password_hash: str, role: str,
                requested_role: str, tto_status: str, now: str) -> dict | None:
    """The new account, or None when the e-mail address is taken (compared without case)."""
    with tx() as con:
        try:
            cur = con.execute(
                "INSERT INTO users (id, email, display_name, organization, password_hash, role, requested_role,"
                " tto_status, created_at, updated_at) VALUES ('', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (email, display_name, organization, password_hash, role, requested_role, tto_status, now, now))
        except sqlite3.IntegrityError:
            return None
        con.execute("UPDATE users SET id = ? WHERE seq = ?", (f"u{cur.lastrowid}", cur.lastrowid))
        r = con.execute("SELECT * FROM users WHERE seq = ?", (cur.lastrowid,)).fetchone()
        return {k: r[k] for k in USER_FIELDS}


def user_for_login(email: str) -> dict | None:
    """The account of an e-mail address with its password hash (sign-in only)."""
    with tx() as con:
        r = con.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return None if r is None else {**{k: r[k] for k in USER_FIELDS}, "password_hash": r["password_hash"]}


def create_session(token_hash: str, user_id: str, csrf_token: str, now: str, expires_at: str) -> None:
    with tx() as con:
        con.execute("INSERT INTO sessions (token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at)"
                    " VALUES (?, ?, ?, ?, ?, ?)", (token_hash, user_id, csrf_token, now, expires_at, now))
        con.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user_id))
        con.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))   # tidy up ended sessions


def delete_session(token_hash: str) -> None:
    with tx() as con:
        con.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))


def audit(now: str, user_id: str | None, action: str, case_ref: str | None = None, detail: dict | None = None) -> None:
    with tx() as con:
        con.execute("INSERT INTO audit_log (at, user_id, action, case_ref, detail) VALUES (?, ?, ?, ?, ?)",
                    (now, user_id, action, case_ref, None if detail is None else json.dumps(detail, ensure_ascii=False)))


def activity(user_id: str, limit: int) -> list[dict]:
    """An account's own audit entries, newest first. case.view is left out: the list writes one per case
    seen, which would hide what the account did."""
    with tx() as con:
        rows = con.execute("SELECT at, action, case_ref, detail FROM audit_log WHERE user_id = ? AND action != 'case.view'"
                           " ORDER BY seq DESC LIMIT ?", (user_id, limit))
        return [{"at": r["at"], "action": r["action"], "case_ref": r["case_ref"], "detail": _loads(r["detail"])}
                for r in rows]


def list_users() -> list[dict]:
    with tx() as con:
        return [{k: r[k] for k in USER_FIELDS} for r in con.execute("SELECT * FROM users ORDER BY seq")]


def get_user(user_id: str) -> dict | None:
    with tx() as con:
        r = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return None if r is None else {k: r[k] for k in USER_FIELDS}


def update_user(user_id: str, fields: dict, now: str, end_sessions: bool = False) -> dict | None:
    """Changes an account (role, tto_status, disabled, password_hash). end_sessions: sign it out everywhere."""
    with tx() as con:
        sets = [f"{k} = ?" for k in fields] + ["updated_at = ?"]
        cur = con.execute(f"UPDATE users SET {', '.join(sets)} WHERE id = ?", (*fields.values(), now, user_id))
        if cur.rowcount != 1:
            return None
        if end_sessions:
            con.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        r = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return {k: r[k] for k in USER_FIELDS}
