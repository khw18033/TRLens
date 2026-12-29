"""Accounts: who is asking, passwords, sessions (docs/DESIGN_F2_F3_ko.md, sections 2, 4 and 5).

accounts "off" (the default): there are no accounts. Every request is the LOCAL user, who may do
everything, as before accounts existed; the screen still switches to TTO mode with the demo PIN.

accounts "server": a request is signed in when its trlens_session cookie names a valid session
(db.sessions holds only the sha256 of the cookie value). A request that changes something must also
carry the session's CSRF token in the X-TRLens-CSRF header (the screen reads it from GET /api/me).

Routes take the user with FastAPI's Depends:

    async def route(user: User = Depends(require_user)): ...

so a route's code is the same in both modes: it asks user.is_tto, user.is_admin, and never the mode.

The first administrator is made on the server's computer, never from the screen:

    cd web
    python -m app.accounts create-admin --email admin@example.org --name "Admin"
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import hashlib
import hmac
import re
import secrets
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass

from fastapi import Request

from . import db

COOKIE = "trlens_session"
CSRF_HEADER = "X-TRLens-CSRF"
ABSOLUTE_DAYS = 7          # a session ends this long after sign-in, however often it is used
TOUCH_MINUTES = 1          # last_seen_at is renewed at most this often
STAMP = "%Y-%m-%dT%H:%M:%SZ"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

# ---------------------------------------------------------------- who is asking


@dataclass(frozen=True)
class User:
    id: str | None             # "u<seq>"; None for LOCAL
    role: str                  # developer | tto | admin; "local" when accounts are off
    email: str = ""
    display_name: str = ""
    tto_status: str = "none"   # none | pending | approved | rejected
    csrf_token: str = ""

    @property
    def local(self) -> bool:
        return self.role == "local"

    @property
    def is_admin(self) -> bool:
        return self.role in ("admin", "local")

    @property
    def is_tto(self) -> bool:
        """TTO functions: review, reviewed report, feedback. An admin holds them too (design 5.1)."""
        return self.role in ("tto", "admin", "local")

    def public(self) -> dict:
        """What GET /api/me answers. The CSRF token goes to the screen; the session cookie never does."""
        return {"id": self.id, "role": self.role, "email": self.email, "display_name": self.display_name,
                "tto_status": self.tto_status, "csrf_token": self.csrf_token}


LOCAL = User(id=None, role="local")


class AuthError(Exception):
    """Answered by main.py as {code, message} with this HTTP status."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def stamp(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime(STAMP)


def session_user(cookie: str | None, session_hours: int, now: dt.datetime) -> User | None:
    """The signed-in account of a cookie value, or None (no cookie, unknown, expired, idle, disabled)."""
    if not cookie:
        return None
    row = db.session_user(token_hash(cookie), now=stamp(now),
                          idle_since=stamp(now - dt.timedelta(hours=session_hours)),
                          touch_before=stamp(now - dt.timedelta(minutes=TOUCH_MINUTES)))
    return None if row is None else User(**row)


def current_user(request: Request) -> User | None:
    """The user of this request: LOCAL when accounts are off, else the signed-in account or None.
    Worked out once per request."""
    if hasattr(request.state, "user"):
        return request.state.user
    cfg = request.app.state.cfg
    if cfg.accounts == "off":
        user: User | None = LOCAL
    else:
        user = session_user(request.cookies.get(COOKIE), cfg.session_hours, dt.datetime.now(dt.timezone.utc))
    request.state.user = user
    return user


def require_user(request: Request) -> User:
    """A signed-in user. A request that changes something must also send the session's CSRF token: a page
    of another site can make the browser send the cookie, but cannot read the token."""
    user = current_user(request)
    if user is None:
        raise AuthError(401, "SIGN_IN_REQUIRED", "Sign in to use TRLens.")
    if not user.local and request.method not in SAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not hmac.compare_digest(sent.encode(), user.csrf_token.encode()):
            raise AuthError(403, "CSRF_FAILED", "The request did not come from the TRLens screen. Reload the page.")
    return user


def require_tto(request: Request) -> User:
    user = require_user(request)
    if not user.is_tto:
        raise AuthError(403, "TTO_ONLY", "Only an approved TTO officer can do this.")
    return user


def require_admin(request: Request) -> User:
    user = require_user(request)
    if not user.is_admin:
        raise AuthError(403, "ADMIN_ONLY", "Only an administrator can do this.")
    return user


# ---------------------------------------------------------------- what a user may do with a case (design 5.2)

# Until F4 (review requests) a TTO officer sees every case, as on the shared screen before accounts: the
# team chose this for now (design 11, item 5). F4 narrows it to the cases sent to the officer for review.
TTO_SEES_ALL_CASES = True


def sees_all_cases(user: User) -> bool:
    return user.is_admin or (user.is_tto and TTO_SEES_ALL_CASES)


def can_view(user: User, case: dict) -> bool:
    """Read a case: its result, PDFs, reports, review and TTO notes. A case without an owner (stored while
    accounts were off) is seen by those who see all cases."""
    return sees_all_cases(user) or (user.id is not None and case.get("owner_id") == user.id)


def can_change(user: User, case: dict) -> bool:
    """Send again, update from the gateway, delete: the owner (an admin may too)."""
    return user.is_admin or (user.id is not None and case.get("owner_id") == user.id)


class ViewLog:
    """Writes "case.view" to the audit log at most once per user and case in WINDOW seconds: the screen
    reads a case again and again while it is open (design 5.4)."""
    WINDOW = 10 * 60

    def __init__(self):
        self._last: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def due(self, user_id: str, case_ref: str, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            last = self._last.get((user_id, case_ref))
            if last is not None and now - last < self.WINDOW:
                return False
            self._last[(user_id, case_ref)] = now
            if len(self._last) > 10_000:          # forget old entries, keep memory bounded
                self._last = {k: t for k, t in self._last.items() if now - t < self.WINDOW}
            return True


# ---------------------------------------------------------------- passwords

# scrypt from the standard library (design 4: no new dependency). The parameters are stored in each hash,
# so they can be raised later without breaking stored passwords. About 0.1 s per hash.
SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P = 15, 8, 1
MIN_PASSWORD, MAX_PASSWORD = 10, 256


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** log_n, r=r, p=p, maxmem=256 * 2 ** 20, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = _scrypt(password, salt, SCRYPT_LOG_N, SCRYPT_R, SCRYPT_P)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${SCRYPT_LOG_N}${SCRYPT_R}${SCRYPT_P}${b64(salt)}${b64(key)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        kind, log_n, r, p, salt, key = stored.split("$")
        if kind != "scrypt":
            return False
        got = _scrypt(password, base64.b64decode(salt), int(log_n), int(r), int(p))
        return hmac.compare_digest(got, base64.b64decode(key))
    except (ValueError, TypeError):
        return False


_DUMMY_HASH: str | None = None


def burn_password_time(password: str) -> None:
    """Spends the time of one password check, so an unknown address takes as long as a wrong password
    (the time must not tell whether an account exists)."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_urlsafe(16))
    verify_password(password, _DUMMY_HASH)


# ---------------------------------------------------------------- sign-up input

EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]+$")
ACCOUNT_TYPES = ("developer", "tto")


def signup_problems(body: dict) -> list[str]:
    out = []
    email = body.get("email")
    if not (isinstance(email, str) and len(email) <= 254 and EMAIL.match(email.strip())):
        out.append("email: an e-mail address")
    name = body.get("display_name")
    if not (isinstance(name, str) and 1 <= len(name.strip()) <= 100):
        out.append("display_name: 1-100 characters")
    org = body.get("organization")
    if org is not None and not (isinstance(org, str) and len(org) <= 200):
        out.append("organization: up to 200 characters, or null")
    if body.get("account_type") not in ACCOUNT_TYPES:
        out.append("account_type: developer or tto")
    out += password_problems(body.get("password"), email if isinstance(email, str) else "")
    return out


def password_problems(password, email: str = "") -> list[str]:
    if not isinstance(password, str) or not MIN_PASSWORD <= len(password) <= MAX_PASSWORD:
        return [f"password: {MIN_PASSWORD}-{MAX_PASSWORD} characters"]
    if email and password.strip().lower() == email.strip().lower():
        return ["password: must not be the e-mail address"]
    return []


# ---------------------------------------------------------------- sign-in attempts

class Attempts:
    """Failed sign-ins per key (an e-mail address, a client address), kept in memory: one server process
    is assumed, and a restart clearing the count is accepted (design 4). A key with LIMIT failures in the
    last WINDOW seconds is refused until the oldest of them is WINDOW old."""
    LIMIT = 10
    WINDOW = 15 * 60

    def __init__(self):
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        q = self._fails.setdefault(key, deque())
        while q and q[0] <= now - self.WINDOW:
            q.popleft()
        return q

    def blocked(self, keys: list[str], now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        with self._lock:
            return any(len(self._recent(k, now)) >= self.LIMIT for k in keys)

    def fail(self, keys: list[str], now: float | None = None) -> None:
        now = time.monotonic() if now is None else now
        with self._lock:
            for k in keys:
                self._recent(k, now).append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


def attempt_keys(email: str, request: Request) -> list[str]:
    # Behind a proxy on the same computer (design 7), uvicorn takes the client from X-Forwarded-For.
    host = request.client.host if request.client else "?"
    return [f"email:{email.strip().lower()}", f"ip:{host}"]


# ---------------------------------------------------------------- sessions

def start_session(user_id: str, now: dt.datetime) -> tuple[str, str]:
    """A new session: (cookie value, CSRF token). Only the cookie's hash is stored."""
    cookie, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.create_session(token_hash(cookie), user_id, csrf, stamp(now), stamp(now + dt.timedelta(days=ABSOLUTE_DAYS)))
    return cookie, csrf


def end_session(cookie: str | None) -> None:
    if cookie:
        db.delete_session(token_hash(cookie))


def set_cookie(response, cookie: str) -> None:
    # Secure: the browser sends it over HTTPS only (and to http://localhost), so server mode needs HTTPS (design 7)
    response.set_cookie(COOKIE, cookie, max_age=ABSOLUTE_DAYS * 86400, path="/", httponly=True, secure=True,
                        samesite="lax")


def clear_cookie(response) -> None:
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=True, samesite="lax")


# ---------------------------------------------------------------- the first administrator

def create_admin(email: str, name: str, organization: str | None, password: str) -> dict:
    problems = password_problems(password, email)
    if not EMAIL.match(email.strip()):
        problems.insert(0, "email: an e-mail address")
    if not 1 <= len(name.strip()) <= 100:
        problems.append("name: 1-100 characters")
    if problems:
        raise ValueError("; ".join(problems))
    now = stamp(dt.datetime.now(dt.timezone.utc))
    user = db.create_user(email.strip(), name.strip(), organization, hash_password(password), "admin",
                          "developer", "none", now)
    if user is None:
        raise ValueError(f"an account with {email.strip()} exists already")
    db.audit(now, user["id"], "user.create_admin", detail={"by": "command line"})
    return user


def main(argv: list[str] | None = None) -> int:
    from .models import load_config
    ap = argparse.ArgumentParser(prog="python -m app.accounts", description="TRLens accounts (server mode).")
    sub = ap.add_subparsers(dest="command", required=True)
    ca = sub.add_parser("create-admin", help="create an administrator account")
    ca.add_argument("--email", required=True)
    ca.add_argument("--name", required=True)
    ca.add_argument("--organization")
    ca.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    args = ap.parse_args(argv)

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Password again: ") != password:
            print("The passwords differ.", file=sys.stderr)
            return 1
    cfg = load_config()
    db.init(cfg.data_dir)
    try:
        user = create_admin(args.email, args.name, args.organization, password)
    except ValueError as exc:
        print(f"Not created: {exc}", file=sys.stderr)
        return 1
    print(f"Administrator {user['id']} ({user['email']}) created in {cfg.data_dir}.")
    if cfg.accounts != "server":
        print('Note: accounts are "off" in the settings; sign-in is used only with accounts "server".')
    return 0


if __name__ == "__main__":
    sys.exit(main())
