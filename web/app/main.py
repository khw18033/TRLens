"""TRLens web server (TRL assessment review): serves the screen and keeps a local store.

    cd web
    python -m uvicorn app.main:app --host 127.0.0.1 --port 8090

The assessment comes from the assessment gateway: this server sends the stored PDFs to
POST <gateway_url>/stage2/v1/assess (no sign-in) and stores the job it answers, exactly as received
(assess.py). The browser only talks to this server: it reads the stored result and draws the PDFs from
the copies kept here. Also stored: the TTO review and feedback, and the reports (local-reports/).

Settings: web/config.json or the file named by TRLENS_SETTINGS (models.py; see config.example.json).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

import urllib.request

from . import accounts, checks, dashboard, db, feedback, reports
from .accounts import AuthError, User
from .assess import Sender, fetch_config
from .models import WEB_DIR, load_config
from .reports import REPORT_FILE, report_dir, report_json

log = logging.getLogger("trlens")

UI_VERSION = "0.2.0"
TEMPLATES = WEB_DIR / "templates"
STATIC = (WEB_DIR / "static").resolve()
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".json": "application/json", ".map": "application/json", ".svg": "image/svg+xml",
    ".pdf": "application/pdf", ".png": "image/png", ".ttf": "font/ttf",
}
OTHER_TYPE = "application/octet-stream"
DECISIONS = ("agree", "different", "withhold")
VERDICTS = ("confirmed", "insufficient", "mismatch")
CRIT_STATUSES = ("met", "not met", "insufficient evidence")
ROLES = ("developer", "tto")


def error(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
    body: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        body["details"] = details
    return JSONResponse(body, status_code=status)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    cfg = load_config()
    db.init(cfg.data_dir)
    app.state.cfg = cfg
    log.info("TRLens: gateway %s, data %s, reports %s, fixtures %s%s", cfg.gateway_url or "(not set)", cfg.data_dir,
             cfg.reports_dir, cfg.fixtures_dir, " | SAMPLE MODE (sample jobs, labelled Sample data)" if cfg.samples else "")
    if not cfg.gateway_url:
        log.warning("TRLens: gateway_url is not set. Write the assessment gateway address into web/config.json "
                    "(or set TRLENS_GATEWAY_URL).")
    if cfg.accounts == "server":
        log.info("TRLens: accounts \"server\": sign-in required; serve it over HTTPS (docs/DESIGN_F2_F3_ko.md, 7)")
    app.state.gw_config = {"config": None, "error": None}
    # every final answer gets its self-assessment report at once, even if nobody opens it (reports.py)
    app.state.sender = Sender(cfg.gateway_url, cfg.data_dir, on_final=lambda ref: reports.write_auto(cfg.reports_dir, ref))
    app.state.sender.resume()
    yield


# No /docs, /redoc or /openapi.json: the documentation page would load files from a CDN.
app = FastAPI(title="TRLens", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
templates = Jinja2Templates(directory=str(TEMPLATES))
templates.env.keep_trailing_newline = True


@app.exception_handler(404)
async def not_found(request: Request, exc: Exception) -> JSONResponse:
    return error(404, "NOT_FOUND", "No such route.")


@app.exception_handler(405)
async def method_not_allowed(request: Request, exc: Exception) -> JSONResponse:
    return error(404, "NOT_FOUND", "No such route.")


@app.exception_handler(AuthError)
async def auth_error(request: Request, exc: AuthError) -> JSONResponse:
    return error(exc.status, exc.code, exc.message)


@app.exception_handler(Exception)
async def internal_error(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unexpected error on %s %s", request.method, request.url.path)
    return error(500, "INTERNAL_ERROR", "Unexpected error in the TRLens server.")


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


# ---------------------------------------------------------------- pages and files

def _screen_version() -> str:
    """A fingerprint of the screen files (paths, sizes, times), taken at start."""
    h = hashlib.sha256()
    for f in sorted(p for p in STATIC.rglob("*") if p.is_file() and "vendor" not in p.parts):
        st = f.stat()
        h.update(f"{f.relative_to(STATIC)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
    return h.hexdigest()[:16]


SCREEN_VERSION = _screen_version()


@app.get("/")
async def index(request: Request) -> Response:
    resp = templates.TemplateResponse(request, "index.html", headers={"Cache-Control": "no-cache"})
    # A browser that last saw other screen files clears its cache once, so old cached modules (kept by
    # heuristic caching before the screen files were sent with no-cache) are never mixed with new ones.
    if request.cookies.get("trlens_ui") != SCREEN_VERSION:
        resp.headers["Clear-Site-Data"] = '"cache"'
        resp.set_cookie("trlens_ui", SCREEN_VERSION, httponly=True, samesite="strict")
    return resp


@app.get("/about")
async def about() -> Response:
    return HTMLResponse((TEMPLATES / "about.html").read_text(encoding="utf-8"))


@app.get("/licenses")
async def licenses(request: Request) -> Response:
    return templates.TemplateResponse(request, "licenses.html", {
        "license_text": read_text(WEB_DIR / "LICENSE"),
        "notices_text": read_text(WEB_DIR / "THIRD_PARTY_NOTICES.md"),
    })


@app.get("/static/{path:path}")
async def static_file(request: Request, path: str) -> Response:
    full = (STATIC / path).resolve()
    if not full.is_relative_to(STATIC) or not full.is_file():
        return error(404, "NOT_FOUND", "No such file.")
    # no-cache: the browser asks again each time (a 304 when unchanged), so an updated screen file is never
    # mixed with old cached modules (heuristic caching kept old i18n and session files after an update)
    st = full.stat()
    etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
    headers = {"Cache-Control": "no-cache", "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return FileResponse(full, media_type=CONTENT_TYPES.get(full.suffix.lower(), OTHER_TYPE), headers=headers)


def _gateway_live(url: str) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/health/live", timeout=4) as r:
            return 200 <= r.status < 300
    except Exception:
        return False


@app.get("/api/gateway")
async def gateway_status(request: Request) -> JSONResponse:
    """Is the assessment gateway reachable from this computer (GET /health/live)? When it is, its
    configuration (GET /stage2/v1/config: service and checklist versions, criteria, limits) is read again;
    the last one read is kept when it cannot be read now."""
    url = request.app.state.cfg.gateway_url
    live = bool(url) and await run_in_threadpool(_gateway_live, url)
    gc = request.app.state.gw_config
    if live:
        got = await run_in_threadpool(fetch_config, url)
        gc["error"] = got.get("error")
        if got["config"]:
            gc["config"] = got["config"]
    return JSONResponse({"gateway_url": url, "reachable": live, "config": gc["config"], "config_error": gc["error"]})


@app.get("/api/settings")
async def settings(request: Request) -> JSONResponse:
    """What the screen needs: the gateway address (no credentials), whether the server was started in
    sample mode (scripts/start_sample.sh), and the accounts mode (off: no sign-in; server: sign-in)."""
    cfg = request.app.state.cfg
    return JSONResponse({"gateway_url": cfg.gateway_url, "ui_version": UI_VERSION, "samples": cfg.samples,
                         "accounts": cfg.accounts, "allow_signup": cfg.accounts == "server" and cfg.allow_signup})


# ---------------------------------------------------------------- accounts (accounts "server")

ATTEMPTS = accounts.Attempts()


def _server_only(request: Request) -> Response | None:
    if request.app.state.cfg.accounts != "server":
        return error(404, "ACCOUNTS_OFF", 'Accounts are off on this server (settings: accounts "off").')
    return None


async def _json_object(request: Request, code: str) -> tuple[dict | None, Response | None]:
    """The JSON object of a sign-up or sign-in. application/json only: a form of another site cannot send
    it without the browser asking this server first (CORS), which it does not allow."""
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        return None, error(415, "JSON_REQUIRED", "Send the body as application/json.")
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except (BodyTooLarge, ValueError):
        return None, error(422, code, "body: a JSON object")
    if not isinstance(body, dict):
        return None, error(422, code, "body: a JSON object")
    return body, None


def _signed_in(row: dict, status: int = 200) -> Response:
    """Starts a session for the account (a new cookie at every sign-in) and answers as GET /api/me does."""
    cookie, csrf = accounts.start_session(row["id"], dt.datetime.now(dt.timezone.utc))
    user = User(id=row["id"], role=row["role"], email=row["email"], display_name=row["display_name"],
                tto_status=row["tto_status"], csrf_token=csrf)
    response = JSONResponse({"accounts": "server", "user": user.public()}, status_code=status)
    accounts.set_cookie(response, cookie)
    return response


@app.post("/api/auth/signup")
async def signup(request: Request) -> Response:
    """{email, display_name, organization, password, account_type: developer | tto}. A TTO account starts
    as a developer with tto_status pending: an administrator grants the TTO role (design 5.1)."""
    if (off := _server_only(request)) is not None:
        return off
    if not request.app.state.cfg.allow_signup:
        return error(403, "SIGNUP_CLOSED", "Sign-up is closed on this server. Ask an administrator for an account.")
    body, bad = await _json_object(request, "INVALID_SIGNUP")
    if bad is not None:
        return bad
    problems = accounts.signup_problems(body)
    if problems:
        return error(422, "INVALID_SIGNUP", "; ".join(problems))
    password_hash = await run_in_threadpool(accounts.hash_password, body["password"])
    now, kind = now_utc(), body["account_type"]
    row = db.create_user(body["email"].strip(), body["display_name"].strip(),
                         (body.get("organization") or "").strip() or None, password_hash, "developer", kind,
                         "pending" if kind == "tto" else "none", now)
    if row is None:
        return error(409, "EMAIL_TAKEN", "An account with this e-mail address exists already.")
    db.audit(now, row["id"], "user.signup", detail={"account_type": kind})
    return _signed_in(row, 201)


@app.post("/api/auth/login")
async def login(request: Request) -> Response:
    """{email, password}. One answer for an unknown address, a wrong password and a disabled account."""
    if (off := _server_only(request)) is not None:
        return off
    body, bad = await _json_object(request, "INVALID_LOGIN")
    if bad is not None:
        return bad
    email, password = body.get("email"), body.get("password")
    if not (isinstance(email, str) and isinstance(password, str) and len(email) <= 254
            and len(password) <= accounts.MAX_PASSWORD):
        return error(422, "INVALID_LOGIN", "email and password: strings")
    keys = accounts.attempt_keys(email, request)
    if ATTEMPTS.blocked(keys):
        db.audit(now_utc(), None, "login_blocked", detail={"email": email.strip()})
        return error(429, "TOO_MANY_ATTEMPTS", "Too many failed sign-ins. Try again in 15 minutes.")
    row = db.user_for_login(email.strip())
    if row is None:
        await run_in_threadpool(accounts.burn_password_time, password)
        ok = False
    else:
        ok = await run_in_threadpool(accounts.verify_password, password, row["password_hash"]) and not row["disabled"]
    if not ok:
        ATTEMPTS.fail(keys)
        db.audit(now_utc(), row["id"] if row else None, "login_failed", detail={"email": email.strip()})
        return error(401, "BAD_CREDENTIALS", "The e-mail address or the password is not right.")
    ATTEMPTS.clear(keys[0])
    db.audit(now_utc(), row["id"], "login")
    return _signed_in(row)


@app.post("/api/auth/logout")
async def logout(request: Request) -> Response:
    """Ends this session. Without a valid session there is nothing to end: the cookie is cleared all the same."""
    if (off := _server_only(request)) is not None:
        return off
    user = accounts.current_user(request)
    if user is not None:
        accounts.require_user(request)          # the CSRF token: another site must not sign the user out
        accounts.end_session(request.cookies.get(accounts.COOKIE))
        db.audit(now_utc(), user.id, "logout")
    response = Response(status_code=204)
    accounts.clear_cookie(response)
    return response


@app.get("/api/me")
async def me(request: Request, user: User = Depends(accounts.require_user)) -> JSONResponse:
    """The user of this screen and the CSRF token to send with every change. Accounts off: the LOCAL user."""
    return JSONResponse({"accounts": request.app.state.cfg.accounts, "user": user.public()})


# ---------------------------------------------------------------- account administration (admin only)

ADMIN_ACTIONS = ("approve_tto", "reject_tto", "disable", "enable")


@app.get("/api/admin/users")
async def admin_users(request: Request, user: User = Depends(accounts.require_admin)) -> Response:
    if (off := _server_only(request)) is not None:
        return off
    return JSONResponse({"users": db.list_users()})


@app.patch("/api/admin/users/{user_id}")
async def admin_update_user(request: Request, user_id: str, user: User = Depends(accounts.require_admin)) -> Response:
    """{action: approve_tto | reject_tto | disable | enable}. approve_tto gives the TTO role (design 5.1);
    reject_tto refuses a request or takes an approved TTO role back. A change takes effect at the
    account's next request: the role is read from the account, not from the session."""
    if (off := _server_only(request)) is not None:
        return off
    body, bad = await _json_object(request, "INVALID_ACTION")
    if bad is not None:
        return bad
    action = body.get("action")
    if action not in ADMIN_ACTIONS:
        return error(422, "INVALID_ACTION", "action: " + ", ".join(ADMIN_ACTIONS))
    target = db.get_user(user_id)
    if target is None:
        return error(404, "NOT_FOUND", "No such account.")
    if action in ("approve_tto", "reject_tto") and target["role"] == "admin":
        return error(409, "ADMIN_ACCOUNT", "An administrator holds the TTO functions already.")
    if action == "disable" and target["id"] == user.id:
        return error(409, "SELF", "You cannot disable your own account.")
    fields = {"approve_tto": {"role": "tto", "tto_status": "approved"},
              "reject_tto": {"role": "developer", "tto_status": "rejected"},
              "disable": {"disabled": 1}, "enable": {"disabled": 0}}[action]
    updated = db.update_user(user_id, fields, now_utc(), end_sessions=action == "disable")
    audit(user, f"user.{action}", None, {"user": user_id})
    return JSONResponse(updated)


@app.post("/api/admin/users/{user_id}/password")
async def admin_reset_password(request: Request, user_id: str, user: User = Depends(accounts.require_admin)) -> Response:
    """A temporary password for an account that lost its own (no e-mail is sent: design 4). It is shown to
    the administrator once and signs the account out everywhere."""
    if (off := _server_only(request)) is not None:
        return off
    if db.get_user(user_id) is None:
        return error(404, "NOT_FOUND", "No such account.")
    password = secrets.token_urlsafe(9)                     # 12 characters
    password_hash = await run_in_threadpool(accounts.hash_password, password)
    db.update_user(user_id, {"password_hash": password_hash}, now_utc(), end_sessions=True)
    audit(user, "user.reset_password", None, {"user": user_id})
    return JSONResponse({"password": password})


# ---------------------------------------------------------------- permissions of the routes (design 5.3)

VIEWS = accounts.ViewLog()
NO_CASE = "No such case."


def audit(user: User, action: str, case_ref: str | None = None, detail: dict | None = None) -> None:
    """The audit log is kept for accounts (accounts "server"); LOCAL use is not logged."""
    if not user.local:
        db.audit(now_utc(), user.id, action, case_ref, detail)


def visible_case(user: User, case_ref: str) -> dict | None:
    """The case if this user may see it. A case they may not see answers 404 like a missing one, so its id
    tells nothing."""
    c = db.get_case(case_ref)
    return c if c is not None and accounts.can_view(user, c) else None


def owner_only() -> JSONResponse:
    return error(403, "OWNER_ONLY", "Only the account that uploaded this case can do this.")


def role_refused(user: User, uploaded_by: str) -> JSONResponse | None:
    """uploaded_by is the screen the case was uploaded from: only a TTO account may say tto."""
    if uploaded_by == "tto" and not user.is_tto:
        return error(403, "TTO_ONLY", "Only an approved TTO officer can upload from the TTO screen.")
    return None


# ---------------------------------------------------------------- sample data (sample mode only)

FIXTURE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
SAMPLE_OFF = "Sample mode is off. Start the server with scripts/start_sample.sh (or TRLENS_SAMPLES=1)."


def _fixture_files(cfg) -> dict[str, Path]:
    d = cfg.fixtures_dir
    return {p.stem: p for p in sorted(d.glob("*.json"))} if d.is_dir() else {}


def _sample_docs(cfg, name: str, job: dict) -> list[dict]:
    """Where each document of a fixture comes from: a PDF of the same id next to the fixtures
    (solar-pump-report.pdf), else missing."""
    out = []
    for d in job.get("documents") or []:
        did = d["document_id"]
        fx = cfg.fixtures_dir / f"{did}.pdf"
        if FIXTURE_NAME.match(did) and fx.is_file():
            src, src_name, size = "fixture", fx.name, fx.stat().st_size
        else:
            src, src_name, size = "missing", None, None
        out.append({"document_id": did, "filename": f"{did}.pdf",
                    "title": d.get("title") or did, "size_bytes": size, "source": src, "source_name": src_name})
    return out


def _page_counts(docs: list[dict], cfg) -> None:
    paths = [cfg.fixtures_dir / d["source_name"] for d in docs if d["source"] != "missing"]
    counts = iter(checks.count_pages(paths) if paths else [])
    for d in docs:
        d["page_count"] = next(counts, None) if d["source"] != "missing" else None


@app.get("/api/samples")
async def list_samples(request: Request, user: User = Depends(accounts.require_user)) -> JSONResponse:
    cfg = request.app.state.cfg
    if not cfg.samples:
        return error(404, "SAMPLE_MODE_OFF", SAMPLE_OFF)
    out = []
    for name, path in _fixture_files(cfg).items():
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(job, dict) or "job_id" not in job:
            continue
        r = job.get("result") or {}
        out.append({"name": name, "status": job.get("status"), "assessment_status": r.get("assessment_status"),
                    "predicted_trl": r.get("predicted_trl"),
                    "documents": [{"document_id": d["document_id"], "title": d["title"], "available": d["source"] != "missing"}
                                  for d in _sample_docs(cfg, name, job)]})
    return JSONResponse({"samples": out})


@app.post("/api/samples/{name}")
async def open_sample(request: Request, name: str, user: User = Depends(accounts.require_user)) -> Response:
    """Stores an sample job as a sample case (the job text unchanged), so it can be reviewed and
    reported like a live case. The screen labels it Sample data everywhere."""
    cfg = request.app.state.cfg
    if not cfg.samples:
        return error(404, "SAMPLE_MODE_OFF", SAMPLE_OFF)
    path = _fixture_files(cfg).get(name) if FIXTURE_NAME.match(name) else None
    if path is None:
        return error(404, "NOT_FOUND", "No such sample.")
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except (BodyTooLarge, ValueError):
        body = {}
    role = body.get("uploaded_by", "tto") if isinstance(body, dict) else "tto"
    if role not in ROLES:
        return error(422, "INVALID_CASE", "uploaded_by: developer or tto")
    if (refused := role_refused(user, role)) is not None:
        return refused
    raw = path.read_text(encoding="utf-8")
    job = json.loads(raw)
    docs = _sample_docs(cfg, name, job)
    await run_in_threadpool(_page_counts, docs, cfg)
    case = db.insert_case(f"Sample | {name}", role, name, now_utc(), docs, job_raw=raw, owner_id=user.id)
    audit(user, "case.create", case["id"], {"sample": name})
    await run_in_threadpool(reports.write_auto, cfg.reports_dir, case["id"])
    return JSONResponse(case, status_code=201)


# ---------------------------------------------------------------- cases

def pdf_dir(request: Request, case_ref: str) -> Path:
    return request.app.state.cfg.data_dir / "pdfs" / case_ref


@app.get("/api/cases")
async def list_cases(user: User = Depends(accounts.require_user)) -> JSONResponse:
    """The cases this user may see (accounts off: all). The list carries every case's result, so the screen
    reads cases here, not one by one: another account's case in it is audited as viewed (design 5.4)."""
    cases = [c for c in db.list_cases() if accounts.can_view(user, c)]
    if not user.local:
        for c in cases:
            if c["owner_id"] != user.id and VIEWS.due(user.id, c["id"]):
                audit(user, "case.view", c["id"])
    return JSONResponse({"cases": cases})


@app.get("/api/me/dashboard")
async def my_dashboard(request: Request, user: User = Depends(accounts.require_user)) -> JSONResponse:
    """F3 (design 8): counts over the cases this user may see; in sample mode the samples, else the live
    cases, as the screen's list. Another account's case shown is audited as viewed, as in the list."""
    sample = request.app.state.cfg.samples
    cases = [c for c in db.list_cases() if accounts.can_view(user, c) and bool(c["sample"]) == sample]
    out = dashboard.build(user, cases, [] if user.local else db.activity(user.id, dashboard.ACTIVITY),
                          len(db.list_feedback(None, None if user.local else user.id)) if user.is_tto else 0)
    if not user.local and out["reviewer"]:
        for c in out["reviewer"]["to_review"] + out["reviewer"]["reviewed"]:
            if VIEWS.due(user.id, c["id"]):
                audit(user, "case.view", c["id"])
    return JSONResponse(out)


@app.get("/api/cases/{case_ref}")
async def get_case(case_ref: str, user: User = Depends(accounts.require_user)) -> JSONResponse:
    c = visible_case(user, case_ref)
    if c is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if not user.local and VIEWS.due(user.id, case_ref):
        audit(user, "case.view", case_ref)
    return JSONResponse(c)


@app.get("/api/cases/{case_ref}/documents/{doc}")
async def get_document(request: Request, case_ref: str, doc: str, user: User = Depends(accounts.require_user)) -> Response:
    """The PDF behind a document id (the gateway's id, or P1..): the uploaded copy or a sample PDF.
    404 PDF_NOT_AVAILABLE when there is none on this computer."""
    cfg = request.app.state.cfg
    if visible_case(user, case_ref) is None:
        return error(404, "NOT_FOUND", "No such document.")
    d = db.document(case_ref, doc)
    if d is None:
        return error(404, "NOT_FOUND", "No such document.")
    path = {"upload": pdf_dir(request, case_ref) / f"{d['local_id']}.pdf",
            "fixture": cfg.fixtures_dir / (d["source_name"] or "")}.get(d["source"])
    if path is None or not path.is_file():
        return error(404, "PDF_NOT_AVAILABLE", "This PDF is not on this computer.")
    audit(user, "document.download", case_ref, {"document": d["local_id"]})
    return FileResponse(path, media_type="application/pdf")


@app.delete("/api/cases/{case_ref}")
async def delete_case(request: Request, case_ref: str, user: User = Depends(accounts.require_user)) -> Response:
    """Removes the case and its PDF copies here. Saved reports in local-reports/ are kept."""
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if not accounts.can_change(user, case):
        return owner_only()
    if not db.delete_case(case_ref):
        return error(404, "NOT_FOUND", NO_CASE)
    shutil.rmtree(pdf_dir(request, case_ref), ignore_errors=True)
    audit(user, "case.delete", case_ref, {"title": case["title"]})
    return Response(status_code=204)


class BodyTooLarge(Exception):
    pass


async def read_limited(request: Request) -> bytes:
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > checks.MAX_BODY:
        raise BodyTooLarge()
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > checks.MAX_BODY:
            raise BodyTooLarge()
        chunks.append(chunk)
    return b"".join(chunks)


@app.post("/api/cases")
async def create_case(request: Request, user: User = Depends(accounts.require_user)) -> Response:
    """Stores the PDFs of a new case before the browser sends them to the gateway (multipart: field
    "case" = JSON {uploaded_by, idempotency_key}, parts "documents" in order). Same checks as the
    screen; the gateway checks again."""
    if request.app.state.cfg.samples:
        return error(409, "SAMPLE_MODE", "The server runs in sample mode: PDFs are not sent to the gateway.")
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        return error(415, "UNSUPPORTED_MEDIA_TYPE", "POST /api/cases takes multipart/form-data.")
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > checks.MAX_BODY:
        return error(413, "REQUEST_TOO_LARGE", "The request body is too large.")
    try:
        form = await request.form(max_part_size=checks.MAX_FILE_BYTES + 1)
    except Exception as exc:
        log.info("POST /api/cases: unreadable multipart body (%s)", exc)
        return error(422, "INVALID_CASE", "The multipart/form-data body could not be read.")
    try:
        try:
            meta = json.loads(form.get("case") if isinstance(form.get("case"), str) else "{}")
        except ValueError:
            return error(422, "INVALID_CASE", "case: not valid JSON")
        if not isinstance(meta, dict) or meta.get("uploaded_by") not in ROLES:
            return error(422, "INVALID_CASE", "case.uploaded_by: developer or tto")
        if (refused := role_refused(user, meta["uploaded_by"])) is not None:
            return refused
        key = meta.get("idempotency_key")
        if not (isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key)):
            return error(422, "INVALID_CASE", "case.idempotency_key: [A-Za-z0-9_-]{1,128}")
        uploads = [v for k, v in form.multi_items() if k == "documents" and not isinstance(v, str)]
        if not uploads:
            return error(422, "INVALID_CASE", "documents: at least one PDF file")
        details, files = [], []
        for i, up in enumerate(uploads):
            if i >= checks.MAX_DOCS:
                details.append({"index": i, "reason": "err.max3"})
                continue
            data = await up.read()
            reason = checks.file_reason(up.filename, data)
            if reason:
                details.append({"index": i, "reason": reason})
            else:
                files.append((i, up.filename, data))
        response = await run_in_threadpool(_store_case, request.app.state.cfg.data_dir, meta, files, details, user.id)
    finally:
        await form.close()
    if response.status_code == 201:
        case_ref = json.loads(response.body)["id"]
        audit(user, "case.create", case_ref)
        request.app.state.sender.start(case_ref)     # send to the gateway now
    return response


@app.post("/api/cases/{case_ref}/send")
async def send_case(request: Request, case_ref: str, user: User = Depends(accounts.require_user)) -> Response:
    """Send a stored case again: {same_key: true} after no answer (the gateway may hold the job), else a
    new assessment with a new Idempotency-Key."""
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except (BodyTooLarge, ValueError):
        body = {}
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if not accounts.can_change(user, case):
        return owner_only()
    if case["sample"]:
        return error(409, "SAMPLE_CASE", "A sample case is not sent.")
    if case["status"] in ("submitting", "running", "queued") and case_ref in request.app.state.sender.active:
        return error(409, "IN_FLIGHT", "The case is being sent.")
    if body.get("same_key") and case["idempotency_key"]:
        db.update_case(case_ref, now_utc(), clear_error=True)
        db.set_status(case_ref, "submitting", now_utc())
    else:
        _reset_job(case_ref)
        db.update_case(case_ref, now_utc(), clear_error=True, idempotency_key="trlens-" + uuid.uuid4().hex)
    request.app.state.sender.start(case_ref)
    audit(user, "case.send", case_ref, {"same_key": bool(body.get("same_key"))})
    return JSONResponse(db.get_case(case_ref))


def _store_case(data_dir: Path, meta: dict, files: list, details: list, owner_id: str | None) -> Response:
    if not details and sum(len(data) for _, _, data in files) > checks.MAX_TOTAL_BYTES:
        # one case is one gateway request: its PDFs together may not pass 80 MiB
        return error(422, "UPLOAD_REJECTED", "Some files were refused.", [{"reason": "err.totalSize"}])
    stage = data_dir / "incoming" / uuid.uuid4().hex
    stage.mkdir(parents=True)
    try:
        paths = []
        for n, (_, _, data) in enumerate(files):
            p = stage / f"P{n + 1}.pdf"
            p.write_bytes(data)
            paths.append(p)
        counts = checks.count_pages(paths)
        for (i, _, _), pages in zip(files, counts):
            if pages is not None and pages > checks.MAX_PAGES:
                details.append({"index": i, "reason": "err.pages"})
        if not details and sum(c or 0 for c in counts) > checks.MAX_PAGES:
            details.append({"reason": "err.totalPages"})
        if details:
            details.sort(key=lambda d: d.get("index", 99))
            return error(422, "UPLOAD_REJECTED", "Some files were refused.", details)
        docs = [{"filename": name, "title": re.sub(r"\.pdf$", "", name, flags=re.I), "size_bytes": len(data),
                 "page_count": pages, "sha256": hashlib.sha256(data).hexdigest(), "source": "upload"}
                for (_, name, data), pages in zip(files, counts)]
        title = docs[0]["title"] + (f" (+{len(docs) - 1})" if len(docs) > 1 else "")

        def place(case_ref: str) -> None:
            target = data_dir / "pdfs" / case_ref
            shutil.rmtree(target, ignore_errors=True)
            os.replace(stage, target)

        case = db.insert_case(title, meta["uploaded_by"], None, now_utc(), docs,
                              idempotency_key=meta["idempotency_key"], place_files=place, owner_id=owner_id)
        return JSONResponse(case, status_code=201)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def job_problems(job: Any) -> list[str]:
    """The minimum a PublicJob must have to be stored (the browser got it from the gateway)."""
    if not isinstance(job, dict):
        return ["job: an object"]
    out = []
    if not (isinstance(job.get("job_id"), str) and re.fullmatch(r"[0-9a-f]{32}", job["job_id"])):
        out.append("job.job_id: 32 hex digits")
    if job.get("status") not in ("queued", "running", "finished", "error"):
        out.append("job.status: queued, running, finished or error")
    if not isinstance(job.get("documents"), list):
        out.append("job.documents: an array")
    if job.get("status") == "finished" and not isinstance(job.get("result"), dict):
        out.append("job.result: an object when finished")
    return out


@app.patch("/api/cases/{case_ref}")
async def update_case(request: Request, case_ref: str, user: User = Depends(accounts.require_user)) -> Response:
    """What the browser learned from the gateway: {job_raw (the response text as received),
    job_location, link_error {code, message, http, retryable}, clear_error, idempotency_key, status}."""
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except BodyTooLarge:
        return error(413, "REQUEST_TOO_LARGE", "The request body is too large.")
    except ValueError:
        return error(422, "INVALID_UPDATE", "body: a JSON object")
    if not isinstance(body, dict):
        return error(422, "INVALID_UPDATE", "body: a JSON object")
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if not accounts.can_change(user, case):
        return owner_only()
    if case["sample"]:
        return error(409, "SAMPLE_CASE", "A sample case keeps its sample job.")
    job_raw = body.get("job_raw")
    if job_raw is not None:
        try:
            job = json.loads(job_raw) if isinstance(job_raw, str) else None
        except ValueError:
            job = None
        p = job_problems(job)
        if p:
            return error(422, "INVALID_UPDATE", "; ".join(p))
        if case["job_id"] and job["job_id"] != case["job_id"]:
            return error(409, "OTHER_JOB", "The case already follows another job.")
    loc = body.get("job_location")
    if loc is not None and not (isinstance(loc, str) and re.fullmatch(r"/stage2/v1/jobs/[0-9a-f]{32}", loc)):
        return error(422, "INVALID_UPDATE", "job_location: /stage2/v1/jobs/<job_id>")
    le = body.get("link_error")
    if le is not None and not (isinstance(le, dict) and isinstance(le.get("code"), str)):
        return error(422, "INVALID_UPDATE", "link_error: an object with a code")
    key = body.get("idempotency_key")
    if key is not None and not (isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", key)):
        return error(422, "INVALID_UPDATE", "idempotency_key: [A-Za-z0-9_-]{1,128}")
    status = body.get("status")
    if status is not None and status not in ("submitting",):
        return error(422, "INVALID_UPDATE", "status: only submitting can be set (a new submission)")
    if status == "submitting":            # a new submission of the same PDFs: forget the old job
        db.update_case(case_ref, now_utc(), clear_error=True)
        _reset_job(case_ref)
    updated = db.update_case(case_ref, now_utc(), job_raw=job_raw, job_location=loc, link_error=le,
                             clear_error=bool(body.get("clear_error")), idempotency_key=key, status=status)
    return JSONResponse(updated)


def _reset_job(case_ref: str) -> None:
    with db.tx() as con:
        con.execute("UPDATE cases SET job = NULL, job_id = NULL, job_location = NULL, result_hash = NULL,"
                    " status = 'submitting', review = NULL, review_state = 'none', reviewed_at = NULL WHERE id = ?",
                    (case_ref,))
        con.execute("UPDATE documents SET document_id = NULL WHERE case_ref = ?", (case_ref,))


# ---------------------------------------------------------------- TTO review

def review_problems(review: Any, state: Any) -> list[str]:
    if state not in db.REVIEW_STATES:
        return ["review_state: none, in_progress or done"]
    if not isinstance(review, dict):
        return ["review: an object"]
    out = []
    dec = review.get("decision")
    if dec is not None and dec not in DECISIONS:
        out.append("review.decision: agree, different, withhold or null")
    trl = review.get("trl")
    if trl is not None and not (isinstance(trl, int) and not isinstance(trl, bool) and 1 <= trl <= 9):
        out.append("review.trl: 1-9 or null")
    if dec == "different" and trl is None:
        out.append("review.trl: required when the decision is different")
    if not isinstance(review.get("rationale", ""), str):
        out.append("review.rationale: a string")
    if state == "done" and (dec is None or not str(review.get("rationale", "")).strip()):
        out.append("a finished review needs a decision and a rationale")
    for key, allowed, field in (("criteria", CRIT_STATUSES, "status"), ("evidence", VERDICTS, "verdict")):
        v = review.get(key, {})
        if not isinstance(v, dict):
            out.append(f"review.{key}: an object")
            continue
        for k, item in v.items():
            if not (isinstance(item, dict) and item.get(field) in allowed + (None,) and isinstance(item.get("note", ""), str)):
                out.append(f"review.{key}.{k}: {{{field}: {'|'.join(allowed)}, note}}")
    return out


@app.put("/api/cases/{case_ref}/review")
async def put_review(request: Request, case_ref: str, user: User = Depends(accounts.require_tto)) -> Response:
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except (BodyTooLarge, ValueError):
        return error(422, "INVALID_REVIEW", "body: a JSON object")
    if not isinstance(body, dict):
        return error(422, "INVALID_REVIEW", "body: a JSON object")
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if case["job"] is None or case["status"] in ("queued", "running"):
        return error(409, "NO_RESULT", "The case has no final gateway answer yet.")
    p = review_problems(body.get("review"), body.get("review_state", "in_progress"))
    if p:
        return error(422, "INVALID_REVIEW", "; ".join(p))
    review, state = dict(body["review"], saved_at=now_utc()), body.get("review_state", "in_progress")
    saved = db.set_review(case_ref, review, state, now_utc(), reviewer_id=user.id)
    audit(user, "review.save", case_ref, {"review_state": state})
    return JSONResponse(saved)


# ---------------------------------------------------------------- reports (local-reports/)

@app.post("/api/cases/{case_ref}/reports")
async def save_report(request: Request, case_ref: str, user: User = Depends(accounts.require_user)) -> Response:
    """{kind: self | reviewed, final: bool, html: the report page made by the screen}. Writes the HTML
    and the JSON (built here from the stored job and review) to local-reports/<case>/."""
    cfg = request.app.state.cfg
    try:
        body = json.loads(await read_limited(request) or b"{}")
    except (BodyTooLarge, ValueError):
        return error(422, "INVALID_REPORT", "body: a JSON object")
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    if not isinstance(body, dict) or body.get("kind") not in ("self", "reviewed") or not isinstance(body.get("html"), str):
        return error(422, "INVALID_REPORT", "kind: self or reviewed; html: a string")
    if body["kind"] == "reviewed" and not user.is_tto:
        return error(403, "TTO_ONLY", "Only an approved TTO officer can save a reviewed report.")
    if case["job"] is None or case["status"] in ("queued", "running"):
        return error(409, "NO_RESULT", "The case has no final gateway answer yet.")
    if body["kind"] == "reviewed" and case["review"] is None:
        return error(409, "NO_REVIEW", "Save a TTO review first.")
    notes = db.list_feedback(case["job_id"]) if case["job_id"] else []
    data = report_json(case, body["kind"], notes)
    folder = report_dir(cfg.reports_dir, case)
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    names = ["self_assessment"] if body["kind"] == "self" else [f"reviewed_{stamp}"] + (["reviewed_final"] if body.get("final") else [])

    def write() -> list[str]:
        folder.mkdir(parents=True, exist_ok=True)
        out = []
        for n in names:
            (folder / f"{n}.html").write_text(body["html"], encoding="utf-8")
            (folder / f"{n}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            out += [f"{n}.html", f"{n}.json"]
        return out

    files = await run_in_threadpool(write)
    audit(user, "report.create", case_ref, {"kind": body["kind"], "final": bool(body.get("final"))})
    return JSONResponse({"folder": str(folder), "files": files, "saved_at": now_utc()}, status_code=201)


@app.get("/api/cases/{case_ref}/reports")
async def list_reports(request: Request, case_ref: str, user: User = Depends(accounts.require_user)) -> Response:
    case = visible_case(user, case_ref)
    if case is None:
        return error(404, "NOT_FOUND", NO_CASE)
    folder = report_dir(request.app.state.cfg.reports_dir, case)
    files = sorted((p for p in folder.glob("*") if REPORT_FILE.match(p.name)), key=lambda p: p.name) if folder.is_dir() else []
    return JSONResponse({"folder": str(folder), "reports": [
        {"file": p.name, "size": p.stat().st_size, "auto": p.suffix == ".html" and reports.is_auto(p),
         "saved_at": dt.datetime.fromtimestamp(p.stat().st_mtime, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        for p in files]})


@app.get("/api/cases/{case_ref}/reports/{name}")
async def get_report(request: Request, case_ref: str, name: str, user: User = Depends(accounts.require_user)) -> Response:
    case = visible_case(user, case_ref)
    if case is None or not REPORT_FILE.match(name):
        return error(404, "NOT_FOUND", "No such report.")
    path = report_dir(request.app.state.cfg.reports_dir, case) / name
    if not path.is_file():
        return error(404, "NOT_FOUND", "No such report.")
    return FileResponse(path, media_type="text/html; charset=utf-8" if name.endswith(".html") else "application/json")


# ---------------------------------------------------------------- TTO feedback (feedback notes)

NOT_OBJECT = "body: a JSON object"
NO_ASSESSMENT = "No case with this job."
NO_NOTE = "No such note."


async def json_body(request: Request) -> tuple[Any, Response | None]:
    try:
        raw = await read_limited(request)
    except BodyTooLarge:
        return None, error(413, "REQUEST_TOO_LARGE", "The request body is too large.")
    return await run_in_threadpool(feedback.read_body, raw), None


def visible_notes(user: User, assessment_id: str | None) -> list[dict]:
    """The TTO notes of the cases this user may see."""
    notes = db.list_feedback(assessment_id)
    if accounts.sees_all_cases(user):
        return notes
    jobs = {c["job_id"] for c in db.list_cases() if c["job_id"] and accounts.can_view(user, c)}
    return [n for n in notes if n["assessment_id"] in jobs]


def note_refused(user: User, feedback_id: str) -> JSONResponse | None:
    """A note is changed or deleted by the TTO account that wrote it (an admin may too)."""
    found, author = db.feedback_author(feedback_id)
    if not found:
        return error(404, "NOT_FOUND", NO_NOTE)
    if not user.is_admin and author != user.id:
        return error(403, "AUTHOR_ONLY", "Only the TTO officer who wrote this note can change it.")
    return None


@app.get("/api/feedback")
async def list_feedback(assessment_id: str | None = None, user: User = Depends(accounts.require_tto)) -> JSONResponse:
    return JSONResponse({"feedback": visible_notes(user, assessment_id)})


@app.get("/api/feedback/export")
async def export_feedback(fmt: str = Query("json", alias="format"), assessment_id: str | None = None,
                          mine: bool = False, user: User = Depends(accounts.require_tto)) -> Response:
    """mine=1: only the notes this account wrote (accounts off: every note, all are the one person's)."""
    if fmt not in ("json", "csv"):
        return error(422, "INVALID_FEEDBACK", "format: json or csv")
    notes = visible_notes(user, assessment_id)
    if mine and not user.local:
        ids = {m["feedback_id"] for m in db.list_feedback(assessment_id, user.id)}
        notes = [n for n in notes if n["feedback_id"] in ids]
    if fmt == "csv":
        body, media = feedback.export_csv(notes), "text/csv; charset=utf-8"
    else:
        body, media = feedback.export_json(notes), "application/json"
    return Response(body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="TRLens_feedback.{fmt}"'})


@app.post("/api/feedback")
async def create_feedback(request: Request, user: User = Depends(accounts.require_tto)) -> Response:
    body, refused = await json_body(request)
    if refused:
        return refused
    if not isinstance(body, dict):
        return error(422, "INVALID_FEEDBACK", NOT_OBJECT)
    sent = {k: body.get(k) for k in feedback.SENT}
    problems = feedback.post_problems(sent)
    aid = sent["assessment_id"]
    if not isinstance(aid, str) or checks._lone_surrogate(aid):
        return error(404, "NOT_FOUND", NO_ASSESSMENT)
    case = db.case_of_job(aid)
    if case is None or not accounts.can_view(user, case):
        return error(404, "NOT_FOUND", NO_ASSESSMENT)
    outcome, value = db.insert_feedback(sent, problems, now_utc(), lambda: "fb-" + secrets.token_hex(4),
                                        author_id=user.id)
    if outcome == "NOT_FOUND":
        return error(404, "NOT_FOUND", NO_ASSESSMENT)
    if outcome == "INVALID":
        return error(422, "INVALID_FEEDBACK", "; ".join(value))
    audit(user, "feedback.create", case["id"], {"feedback_id": value["feedback_id"]})
    return JSONResponse(value, status_code=201)


@app.patch("/api/feedback/{feedback_id}")
async def update_feedback(request: Request, feedback_id: str, user: User = Depends(accounts.require_tto)) -> Response:
    if (not_yours := note_refused(user, feedback_id)) is not None:
        return not_yours
    body, refused = await json_body(request)
    if refused:
        return refused
    if not isinstance(body, dict):
        return error(422, "INVALID_FEEDBACK", NOT_OBJECT)
    fields = {k: body[k] for k in feedback.EDITABLE if k in body}
    problems = feedback.patch_problems(fields)
    if problems:
        return error(422, "INVALID_FEEDBACK", "; ".join(problems))
    note = db.update_feedback(feedback_id, fields, now_utc())
    if note is None:
        return error(404, "NOT_FOUND", NO_NOTE)
    audit(user, "feedback.update", None, {"feedback_id": feedback_id})
    return JSONResponse(note)


@app.delete("/api/feedback/{feedback_id}")
async def delete_feedback(feedback_id: str, user: User = Depends(accounts.require_tto)) -> Response:
    if (not_yours := note_refused(user, feedback_id)) is not None:
        return not_yours
    if not db.delete_feedback(feedback_id):
        return error(404, "NOT_FOUND", NO_NOTE)
    audit(user, "feedback.delete", None, {"feedback_id": feedback_id})
    return Response(status_code=204)
