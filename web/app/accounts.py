"""Who is asking: the account behind a request (docs/DESIGN_F2_F3_ko.md, sections 2, 4 and 5).

accounts "off" (the default): there are no accounts. Every request is the LOCAL user, who may do
everything, as before accounts existed; the screen still switches to TTO mode with the demo PIN.

accounts "server": a request is signed in when its trlens_session cookie names a valid session
(db.sessions holds only the sha256 of the cookie value). Sessions are created at sign-in (later step).

Routes take the user with FastAPI's Depends:

    async def route(user: User = Depends(require_user)): ...

so a route's code is the same in both modes: it asks user.is_tto, user.is_admin, and never the mode.
"""
from __future__ import annotations

import datetime as dt
import hashlib
from dataclasses import dataclass

from fastapi import Request

from . import db

COOKIE = "trlens_session"
ABSOLUTE_DAYS = 7          # a session ends this long after sign-in, however often it is used
TOUCH_MINUTES = 1          # last_seen_at is renewed at most this often
STAMP = "%Y-%m-%dT%H:%M:%SZ"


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
    user = current_user(request)
    if user is None:
        raise AuthError(401, "SIGN_IN_REQUIRED", "Sign in to use TRLens.")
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
