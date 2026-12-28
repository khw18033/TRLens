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


# ---------------------------------------------------------------- passwords

def test_password_hash_round_trip():
    h = accounts.hash_password("correct horse battery")
    assert h.startswith("scrypt$15$8$1$") and "correct" not in h
    assert accounts.verify_password("correct horse battery", h)
    assert not accounts.verify_password("correct horse batterY", h)
    assert accounts.hash_password("correct horse battery") != h          # a new salt every time


def test_stored_parameters_are_used_to_verify(monkeypatch):
    monkeypatch.setattr(accounts, "SCRYPT_LOG_N", 10)
    h = accounts.hash_password("a long password")
    monkeypatch.setattr(accounts, "SCRYPT_LOG_N", 12)
    assert h.startswith("scrypt$10$") and accounts.verify_password("a long password", h)


@pytest.mark.parametrize("stored", ["", "x", "bcrypt$1$2$3$4$5", "scrypt$15$8$1$!!!$!!!", "scrypt$a$8$1$AA==$AA=="])
def test_unreadable_hash_never_matches(stored):
    assert not accounts.verify_password("whatever password", stored)


def test_attempts_block_after_the_limit_and_age_out():
    a = accounts.Attempts()
    for i in range(a.LIMIT - 1):
        a.fail(["k"], now=100 + i)
    assert not a.blocked(["k"], now=200)
    a.fail(["k"], now=200)
    assert a.blocked(["k"], now=201) and a.blocked(["other", "k"], now=201) and not a.blocked(["other"], now=201)
    assert not a.blocked(["k"], now=100 + a.WINDOW)                      # the first failure aged out
    a.clear("k")
    assert not a.blocked(["k"], now=201)


# ---------------------------------------------------------------- sign-up, sign-in, sign-out (routes)

PASSWORD = "a long password 1"


@pytest.fixture()
def server(tmp_path, monkeypatch):
    """The app with accounts "server", over HTTPS (the session cookie is Secure). Cheap scrypt for speed."""
    from app import assess, main
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    monkeypatch.setattr(accounts, "SCRYPT_LOG_N", 10)
    monkeypatch.setattr(accounts, "_DUMMY_HASH", None)
    monkeypatch.setattr(main, "ATTEMPTS", accounts.Attempts())
    keys = {"accounts": "server", "reports_dir": str(tmp_path / "reports"), "fixtures_dir": str(FIX)}
    write_config(tmp_path, monkeypatch, **keys)

    def client(**more) -> TestClient:
        write_config(tmp_path, monkeypatch, **keys, **more)
        return TestClient(main.app, base_url="https://testserver")

    with client() as c:
        yield SimpleNamespace(c=c, client=client, store=tmp_path / "data" / "trlens.db")


def signup(c, email="dev@example.org", kind="developer", **more):
    body = {"email": email, "display_name": "Dev One", "organization": "Hanbat", "password": PASSWORD,
            "account_type": kind, **more}
    return c.post("/api/auth/signup", json=body)


def login(c, email="dev@example.org", password=PASSWORD):
    return c.post("/api/auth/login", json={"email": email, "password": password})


def audit_actions(store: Path) -> list[str]:
    with sqlite3.connect(store) as con:
        return [r[0] for r in con.execute("SELECT action FROM audit_log ORDER BY seq")]


@pytest.mark.parametrize("method, path", [("post", "/api/auth/signup"), ("post", "/api/auth/login"),
                                          ("post", "/api/auth/logout")])
def test_accounts_off_has_no_sign_in(tmp_path, monkeypatch, method, path):
    from app import assess
    from app.main import app
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    write_config(tmp_path, monkeypatch, reports_dir=str(tmp_path / "reports"), fixtures_dir=str(FIX))
    with TestClient(app) as c:
        r = getattr(c, method)(path, json={})
        assert r.status_code == 404 and r.json()["code"] == "ACCOUNTS_OFF"
        assert c.get("/api/me").json() == {"accounts": "off", "user": {
            "id": None, "role": "local", "email": "", "display_name": "", "tto_status": "none", "csrf_token": ""}}


def test_signup_signs_in_as_a_developer(server):
    r = signup(server.c)
    assert r.status_code == 201
    user = r.json()["user"]
    assert (user["role"], user["tto_status"], user["email"], user["display_name"]) == ("developer", "none",
                                                                                      "dev@example.org", "Dev One")
    cookie = r.headers["set-cookie"].lower()
    assert all(k in cookie for k in ("trlens_session=", "httponly", "secure", "samesite=lax", "path=/"))
    me = server.c.get("/api/me").json()["user"]
    assert me["id"] == user["id"] and me["csrf_token"] == user["csrf_token"] and len(me["csrf_token"]) > 30
    with sqlite3.connect(server.store) as con:
        (stored,) = con.execute("SELECT password_hash FROM users").fetchone()
    assert stored.startswith("scrypt$") and PASSWORD not in stored


def test_tto_signup_waits_for_approval(server):
    user = signup(server.c, kind="tto").json()["user"]
    assert (user["role"], user["tto_status"]) == ("developer", "pending")
    with sqlite3.connect(server.store) as con:
        assert con.execute("SELECT requested_role FROM users").fetchone() == ("tto",)


@pytest.mark.parametrize("more", [{"email": "not-an-address"}, {"display_name": "  "}, {"password": "short"},
                                  {"password": "dev@example.org"}, {"account_type": "admin"},
                                  {"organization": 5}])
def test_bad_signup_is_refused(server, more):
    r = signup(server.c, **more)
    assert r.status_code == 422 and r.json()["code"] == "INVALID_SIGNUP"
    assert "set-cookie" not in r.headers


def test_signup_needs_json(server):
    r = server.c.post("/api/auth/signup", data={"email": "dev@example.org"})
    assert r.status_code == 415 and r.json()["code"] == "JSON_REQUIRED"


def test_an_address_signs_up_once(server):
    assert signup(server.c).status_code == 201
    r = signup(server.c, email="DEV@Example.org")
    assert r.status_code == 409 and r.json()["code"] == "EMAIL_TAKEN"


def test_closed_signup(server):
    with server.client(allow_signup=False) as c:
        r = signup(c)
        assert r.status_code == 403 and r.json()["code"] == "SIGNUP_CLOSED"


def test_login_and_a_new_cookie_each_time(server):
    first = signup(server.c).cookies[accounts.COOKIE]
    server.c.cookies.clear()
    assert server.c.get("/api/me").status_code == 401
    r = login(server.c, email="Dev@Example.org")
    assert r.status_code == 200 and r.json()["user"]["email"] == "dev@example.org"
    assert r.cookies[accounts.COOKIE] != first
    assert server.c.get("/api/me").json()["user"]["role"] == "developer"


def test_wrong_password_unknown_address_and_disabled_account_answer_the_same(server):
    signup(server.c)
    server.c.cookies.clear()
    wrong = login(server.c, password="not the password")
    unknown = login(server.c, email="nobody@example.org")
    with sqlite3.connect(server.store) as con:
        con.execute("UPDATE users SET disabled = 1")
    disabled = login(server.c)
    for r in (wrong, unknown, disabled):
        assert r.status_code == 401 and r.json() == wrong.json() and "set-cookie" not in r.headers
    assert wrong.json()["code"] == "BAD_CREDENTIALS"


def test_too_many_failures_block_even_the_right_password(server):
    signup(server.c)
    server.c.cookies.clear()
    for _ in range(accounts.Attempts.LIMIT):
        assert login(server.c, password="not the password").status_code == 401
    r = login(server.c)
    assert r.status_code == 429 and r.json()["code"] == "TOO_MANY_ATTEMPTS"


def test_logout_needs_the_csrf_token(server):
    csrf = signup(server.c).json()["user"]["csrf_token"]
    r = server.c.post("/api/auth/logout")
    assert r.status_code == 403 and r.json()["code"] == "CSRF_FAILED"
    r = server.c.post("/api/auth/logout", headers={accounts.CSRF_HEADER: "wrong"})
    assert r.status_code == 403
    assert server.c.get("/api/me").status_code == 200                      # still signed in
    r = server.c.post("/api/auth/logout", headers={accounts.CSRF_HEADER: csrf})
    assert r.status_code == 204 and "trlens_session=" in r.headers["set-cookie"]
    assert server.c.get("/api/me").status_code == 401
    assert sessions(server.store) == []


def test_logout_without_a_session(server):
    assert server.c.post("/api/auth/logout").status_code == 204


def test_sign_ins_are_audited(server):
    csrf = signup(server.c).json()["user"]["csrf_token"]
    server.c.post("/api/auth/logout", headers={accounts.CSRF_HEADER: csrf})
    login(server.c, password="not the password")
    login(server.c, email="nobody@example.org")
    login(server.c)
    assert audit_actions(server.store) == ["user.signup", "logout", "login_failed", "login_failed", "login"]
    with sqlite3.connect(server.store) as con:
        rows = con.execute("SELECT user_id, detail FROM audit_log WHERE action = 'login_failed'").fetchall()
    assert rows == [("u1", '{"email": "dev@example.org"}'), (None, '{"email": "nobody@example.org"}')]


# ---------------------------------------------------------------- the first administrator (command line)

def run_cli(monkeypatch, capsys, password, *args):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO(password + "\n"))
    code = accounts.main(["create-admin", *args, "--password-stdin"])
    return code, capsys.readouterr()


def test_create_admin_then_sign_in(server, monkeypatch, capsys):
    code, out = run_cli(monkeypatch, capsys, PASSWORD, "--email", "admin@example.org", "--name", "Admin")
    assert code == 0 and "Administrator u1" in out.out
    r = login(server.c, email="admin@example.org")
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    assert audit_actions(server.store) == ["user.create_admin", "login"]


@pytest.mark.parametrize("password, args, message", [
    ("short", ["--email", "a@example.org", "--name", "A"], "password"),
    (PASSWORD, ["--email", "nope", "--name", "A"], "email"),
    (PASSWORD, ["--email", "a@example.org", "--name", " "], "name"),
])
def test_create_admin_refuses_bad_input(server, monkeypatch, capsys, password, args, message):
    code, out = run_cli(monkeypatch, capsys, password, *args)
    assert code == 1 and message in out.err


def test_create_admin_refuses_a_taken_address(server, monkeypatch, capsys):
    signup(server.c, email="admin@example.org")
    code, out = run_cli(monkeypatch, capsys, PASSWORD, "--email", "ADMIN@example.org", "--name", "Admin")
    assert code == 1 and "exists already" in out.err
