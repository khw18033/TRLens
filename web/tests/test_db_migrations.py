"""Schema versions of the store (app/db.py: SCHEMA is version 0, MIGRATIONS the steps after it).

    web/.venv/Scripts/python -m pytest web/tests/test_db_migrations.py -q     (Windows)
    web/.venv/bin/python -m pytest web/tests/test_db_migrations.py -q         (macOS, Linux)
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(WEB))
from app import db  # noqa: E402

NEW_TABLES = {"users", "sessions", "audit_log"}
NEW_COLUMNS = {"cases": {"owner_id", "reviewer_id"}, "feedback": {"author_id"}}


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def version(path: Path) -> int:
    with connect(path) as con:
        return con.execute("PRAGMA user_version").fetchone()[0]


def tables(path: Path) -> set[str]:
    with connect(path) as con:
        return {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def columns(path: Path, table: str) -> set[str]:
    with connect(path) as con:
        return {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}


def version0_store(data_dir: Path) -> Path:
    """A store as TRLens wrote it before schema versions: the version 0 tables and one case with a
    document and a TTO note."""
    data_dir.mkdir(parents=True)
    path = data_dir / "trlens.db"
    con = sqlite3.connect(path)
    con.executescript(db.SCHEMA)
    con.execute("INSERT INTO cases (id, title, uploaded_by, created_at, updated_at, status, job_id, job)"
                " VALUES ('c1', 'Leak sensor', 'developer', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z',"
                " 'completed', 'j1', '{\"job_id\": \"j1\"}')")
    con.execute("INSERT INTO documents (case_ref, position, local_id, filename, title, source)"
                " VALUES ('c1', 0, 'P1', 'a.pdf', 'A', 'upload')")
    con.execute("INSERT INTO feedback (feedback_id, assessment_id, target_type, note, category, created_at,"
                " updated_at, review_status) VALUES ('f1', 'j1', 'case', 'check the site trial', 'other',"
                " '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z', 'new')")
    con.commit()
    con.close()
    assert version(path) == 0
    return path


def assert_latest(path: Path) -> None:
    assert version(path) == db.SCHEMA_VERSION
    assert NEW_TABLES <= tables(path)
    for table, cols in NEW_COLUMNS.items():
        assert cols <= columns(path, table)


def test_new_store_gets_the_latest_schema(tmp_path):
    db.init(tmp_path / "data")
    assert_latest(tmp_path / "data" / "trlens.db")


def test_version0_store_is_migrated_and_keeps_its_data(tmp_path):
    path = version0_store(tmp_path / "data")
    db.init(tmp_path / "data")
    assert_latest(path)
    case = db.get_case("c1")
    assert case["title"] == "Leak sensor" and case["uploaded_by"] == "developer"
    assert [d["filename"] for d in case["documents"]] == ["a.pdf"]
    assert [n["note"] for n in db.list_feedback("j1")] == ["check the site trial"]
    with connect(path) as con:
        row = con.execute("SELECT owner_id, reviewer_id FROM cases WHERE id = 'c1'").fetchone()
        assert (row["owner_id"], row["reviewer_id"]) == (None, None)
        assert con.execute("SELECT author_id FROM feedback").fetchone()["author_id"] is None


def test_migrated_and_new_stores_have_the_same_schema(tmp_path):
    db.init(tmp_path / "new")
    version0_store(tmp_path / "old")
    db.init(tmp_path / "old")

    def schema(path: Path) -> list[tuple]:
        with connect(path) as con:
            return sorted((r["type"], r["name"]) for r in con.execute("SELECT type, name FROM sqlite_master"))

    new, old = tmp_path / "new" / "trlens.db", tmp_path / "old" / "trlens.db"
    assert schema(new) == schema(old)
    for table in ("cases", "documents", "feedback", "users", "sessions", "audit_log"):
        assert columns(new, table) == columns(old, table)


def test_init_twice_changes_nothing(tmp_path):
    db.init(tmp_path / "data")
    db.init(tmp_path / "data")
    assert_latest(tmp_path / "data" / "trlens.db")


def test_store_of_a_newer_trlens_is_refused(tmp_path):
    db.init(tmp_path / "data")
    path = tmp_path / "data" / "trlens.db"
    with connect(path) as con:
        con.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
    with pytest.raises(RuntimeError, match="newer than this TRLens"):
        db.init(tmp_path / "data")
    assert version(path) == db.SCHEMA_VERSION + 1


def test_failed_step_leaves_the_store_unchanged(tmp_path, monkeypatch):
    path = version0_store(tmp_path / "data")
    broken = [("ALTER TABLE cases ADD COLUMN half_done TEXT", "THIS IS NOT SQL")]
    monkeypatch.setattr(db, "MIGRATIONS", broken)
    monkeypatch.setattr(db, "SCHEMA_VERSION", 1)
    with pytest.raises(sqlite3.OperationalError):
        db.init(tmp_path / "data")
    assert version(path) == 0
    assert "half_done" not in columns(path, "cases")
