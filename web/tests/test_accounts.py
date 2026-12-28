"""Accounts: the settings keys and who is asking (app/accounts.py). Sign-in itself is a later step, so the
sessions here are written into the store directly.

    web/.venv/Scripts/python -m pytest web/tests/test_accounts.py -q     (Windows)
    web/.venv/bin/python -m pytest web/tests/test_accounts.py -q         (macOS, Linux)
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
FIX = WEB.parent / "samples"
sys.path.insert(0, str(WEB))
from app import accounts, db  # noqa: E402
from app.accounts import LOCAL, User  # noqa: E402
from app.models import load_config  # noqa: E402

NOW = dt.datetime(2026, 12, 28, 9, 0, 0, tzinfo=dt.timezone.utc)


def write_config(tmp_path, monkeypatch, **keys):
    (tmp_path / "config.json").write_text(json.dumps({"data_dir": str(tmp_path / "data"), **keys}), encoding="utf-8")
    monkeypatch.setenv("TRLENS_SETTINGS", str(tmp_path / "config.json"))
    monkeypatch.delenv("TRLENS_SAMPLES", raising=False)


# ---------------------------------------------------------------- settings

def test_accounts_are_off_by_default(tmp_path, monkeypatch):
    write_config(tmp_path, monkeypatch)
    cfg = load_config()
    assert (cfg.accounts, cfg.session_hours, cfg.allow_signup) == ("off", 12, True)


def test_server_settings_are_read(tmp_path, monkeypatch):
    write_config(tmp_path, monkeypatch, accounts="server", session_hours=4, allow_signup=False)
    cfg = load_config()
    assert (cfg.accounts, cfg.session_hours, cfg.allow_signup) == ("server", 4, False)


@pytest.mark.parametrize("keys", [{"accounts": "on"}, {"accounts": True}, {"session_hours": 0},
                                  {"session_hours": 169}, {"acounts": "server"}])
def test_bad_settings_are_refused(tmp_path, monkeypatch, keys):
    write_config(tmp_path, monkeypatch, **keys)
    with pytest.raises(RuntimeError):
        load_config()


def test_server_mode_refuses_sample_mode_from_the_file(tmp_path, monkeypatch):
    write_config(tmp_path, monkeypatch, accounts="server", samples=True)
    with pytest.raises(RuntimeError, match="sample mode"):
        load_config()


def test_server_mode_refuses_sample_mode_from_the_environment(tmp_path, monkeypatch):
    write_config(tmp_path, monkeypatch, accounts="server")
    monkeypatch.setenv("TRLENS_SAMPLES", "1")
    with pytest.raises(RuntimeError, match="sample mode"):
        load_config()


@pytest.mark.parametrize("mode", ["off", "server"])
def test_settings_route_tells_the_screen_the_mode(tmp_path, monkeypatch, mode):
    from app import assess
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    write_config(tmp_path, monkeypatch, accounts=mode, reports_dir=str(tmp_path / "reports"), fixtures_dir=str(FIX))
    from app.main import app
    with TestClient(app) as c:
        assert c.get("/api/settings").json()["accounts"] == mode


# ---------------------------------------------------------------- users

def test_roles():
    assert LOCAL.local and LOCAL.is_tto and LOCAL.is_admin
    assert not User("u1", "developer").is_tto and not User("u1", "developer").is_admin
    assert User("u2", "tto").is_tto and not User("u2", "tto").is_admin
    assert User("u3", "admin").is_tto and User("u3", "admin").is_admin
    assert not User("u3", "admin").local


# ---------------------------------------------------------------- sessions

@pytest.fixture()
def store(tmp_path):
    db.init(tmp_path / "data")
    return tmp_path / "data" / "trlens.db"


def add_user(store: Path, uid="u1", role="developer", disabled=False) -> None:
    with sqlite3.connect(store) as con:
        con.execute("INSERT INTO users (id, email, display_name, password_hash, role, requested_role, tto_status,"
                    " disabled, created_at, updated_at) VALUES (?, ?, ?, 'x', ?, ?, 'none', ?, ?, ?)",
                    (uid, f"{uid}@example.org", f"User {uid}", role, role if role != "admin" else "developer",
                     int(disabled), accounts.stamp(NOW), accounts.stamp(NOW)))


def add_session(store: Path, cookie="cookie-1", uid="u1", created=NOW, last_seen=NOW,
                expires=NOW + dt.timedelta(days=accounts.ABSOLUTE_DAYS)) -> None:
    with sqlite3.connect(store) as con:
        con.execute("INSERT INTO sessions (token_hash, user_id, csrf_token, created_at, expires_at, last_seen_at)"
                    " VALUES (?, ?, 'csrf-1', ?, ?, ?)",
                    (accounts.token_hash(cookie), uid, accounts.stamp(created), accounts.stamp(expires),
                     accounts.stamp(last_seen)))


def sessions(store: Path) -> list[tuple]:
    with sqlite3.connect(store) as con:
        return con.execute("SELECT user_id, last_seen_at FROM sessions").fetchall()


def test_valid_session_gives_its_account(store):
    add_user(store, role="tto")
    add_session(store)
    u = accounts.session_user("cookie-1", 12, NOW + dt.timedelta(hours=1))
    assert u == User(id="u1", role="tto", email="u1@example.org", display_name="User u1", tto_status="none",
                     csrf_token="csrf-1")


def test_only_the_hash_of_the_cookie_is_stored(store):
    add_user(store)
    add_session(store)
    with sqlite3.connect(store) as con:
        (stored,) = con.execute("SELECT token_hash FROM sessions").fetchone()
    assert stored != "cookie-1" and len(stored) == 64
    assert accounts.session_user(stored, 12, NOW) is None


@pytest.mark.parametrize("cookie", [None, "", "no-such-cookie"])
def test_no_or_unknown_cookie_gives_nobody(store, cookie):
    add_user(store)
    add_session(store)
    assert accounts.session_user(cookie, 12, NOW) is None
    assert len(sessions(store)) == 1


def test_session_ends_after_its_absolute_lifetime(store):
    add_user(store)
    add_session(store, expires=NOW + dt.timedelta(hours=2))
    assert accounts.session_user("cookie-1", 12, NOW + dt.timedelta(hours=1)) is not None
    assert accounts.session_user("cookie-1", 12, NOW + dt.timedelta(hours=2)) is None
    assert sessions(store) == []


def test_session_ends_when_unused_for_session_hours(store):
    add_user(store)
    add_session(store)
    assert accounts.session_user("cookie-1", 12, NOW + dt.timedelta(hours=12, seconds=1)) is None
    assert sessions(store) == []


def test_using_a_session_keeps_it_alive(store):
    add_user(store)
    add_session(store)
    t = NOW
    for _ in range(5):   # 5 x 10 h: past 12 h of the first use, but never 12 h unused
        t += dt.timedelta(hours=10)
        assert accounts.session_user("cookie-1", 12, t) is not None
    assert sessions(store) == [("u1", accounts.stamp(t))]


def test_last_seen_is_written_at_most_once_a_minute(store):
    add_user(store)
    add_session(store)
    accounts.session_user("cookie-1", 12, NOW + dt.timedelta(seconds=30))
    assert sessions(store) == [("u1", accounts.stamp(NOW))]
    accounts.session_user("cookie-1", 12, NOW + dt.timedelta(seconds=90))
    assert sessions(store) == [("u1", accounts.stamp(NOW + dt.timedelta(seconds=90)))]


def test_disabled_account_has_no_session(store):
    add_user(store, disabled=True)
    add_session(store)
    assert accounts.session_user("cookie-1", 12, NOW) is None
    assert sessions(store) == []


# ---------------------------------------------------------------- the user of a request

def probe_app(mode: str) -> TestClient:
    """A small app with the account dependencies, and main.py's answer to AuthError."""
    from app.main import auth_error
    app = FastAPI()
    app.state.cfg = SimpleNamespace(accounts=mode, session_hours=12)
    app.add_exception_handler(accounts.AuthError, auth_error)

    @app.get("/who")
    def who(user: User | None = Depends(accounts.current_user)):
        return {"user": None if user is None else {"id": user.id, "role": user.role}}

    @app.get("/user")
    def user_only(user: User = Depends(accounts.require_user)):
        return {"id": user.id}

    @app.get("/tto")
    def tto_only(user: User = Depends(accounts.require_tto)):
        return {"id": user.id}

    @app.get("/admin")
    def admin_only(user: User = Depends(accounts.require_admin)):
        return {"id": user.id}

    return TestClient(app)


def test_accounts_off_every_request_is_local(store):
    c = probe_app("off")
    assert c.get("/who").json() == {"user": {"id": None, "role": "local"}}
    for path in ("/user", "/tto", "/admin"):
        assert c.get(path).status_code == 200


def test_accounts_off_ignores_a_session_cookie(store):
    add_user(store)
    add_session(store, last_seen=dt.datetime.now(dt.timezone.utc))
    c = probe_app("off")
    c.cookies.set(accounts.COOKIE, "cookie-1")
    assert c.get("/who").json()["user"]["role"] == "local"


def test_server_mode_without_a_session(store):
    c = probe_app("server")
    assert c.get("/who").json() == {"user": None}
    r = c.get("/user")
    assert r.status_code == 401 and r.json() == {"code": "SIGN_IN_REQUIRED", "message": "Sign in to use TRLens."}
    assert c.get("/tto").status_code == 401 and c.get("/admin").status_code == 401


@pytest.mark.parametrize("role, tto, admin", [("developer", 403, 403), ("tto", 200, 403), ("admin", 200, 200)])
def test_server_mode_roles(store, role, tto, admin):
    now = dt.datetime.now(dt.timezone.utc)
    add_user(store, role=role)
    add_session(store, created=now, last_seen=now, expires=now + dt.timedelta(days=7))
    c = probe_app("server")
    c.cookies.set(accounts.COOKIE, "cookie-1")
    assert c.get("/who").json() == {"user": {"id": "u1", "role": role}}
    assert c.get("/user").status_code == 200
    assert c.get("/tto").status_code == tto
    r = c.get("/admin")
    assert r.status_code == admin
    if admin == 403:
        assert r.json()["code"] == "ADMIN_ONLY"
