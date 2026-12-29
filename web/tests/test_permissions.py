"""Permissions of the routes with accounts "server" (docs/DESIGN_F2_F3_ko.md, 5.2 and 5.3).

The table below is the design's permission table: every route, every kind of user, the expected HTTP
status. Each pair runs on a fresh store, so a delete or change by one user cannot hide another's answer.

    web/.venv/Scripts/python -m pytest web/tests/test_permissions.py -q     (Windows)
    web/.venv/bin/python -m pytest web/tests/test_permissions.py -q         (macOS, Linux)
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
FIX = WEB.parent / "samples"
PDFS = WEB / "tests" / "pdfs"
sys.path.insert(0, str(WEB))
from app import accounts, db  # noqa: E402

PASSWORD = "a long password 1"
# who: the kinds of user. owner uploaded case A; pending asked for TTO and waits for approval.
USERS = {
    "owner":   ("developer", "none"),
    "other":   ("developer", "none"),
    "pending": ("developer", "pending"),
    "tto":     ("tto", "approved"),
    "tto2":    ("tto", "approved"),
    "admin":   ("admin", "none"),
}
WHO = ("anon", *USERS)
REVIEW = {"decision": "different", "trl": 3, "rationale": "Bench test only.", "criteria": {}, "evidence": {}}


def note_body(job_id: str) -> dict:
    return {"assessment_id": job_id, "target_type": "trl_result", "target_id": None, "trl": None, "criterion_id": None,
            "evidence_id": None, "document_id": None, "page": None, "bbox_norm": None, "note": "Send the lab log.",
            "category": "clarification_request", "selected_text": None, "snapshot_path": None, "ui_version": "0.2.0"}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """accounts "server" with one account of each kind, case A (owner's, assessed, reviewed by tto, a saved
    self report, a TTO note by tto) and case L (stored while accounts were off: no owner)."""
    from app import assess, main
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    monkeypatch.setattr(accounts, "SCRYPT_LOG_N", 10)
    monkeypatch.setattr(main, "ATTEMPTS", accounts.Attempts())
    monkeypatch.setattr(main, "VIEWS", accounts.ViewLog())
    cfg = {"accounts": "server", "data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports"),
           "fixtures_dir": str(FIX), "gateway_url": "http://127.0.0.1:18080"}
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("TRLENS_SETTINGS", str(tmp_path / "config.json"))
    monkeypatch.delenv("TRLENS_SAMPLES", raising=False)

    with TestClient(main.app, base_url="https://testserver") as c:
        ids, sessions = {}, {}
        for name, (role, tto_status) in USERS.items():
            row = db.create_user(f"{name}@example.org", name, None, accounts.hash_password(PASSWORD), role,
                                 "tto" if tto_status != "none" else "developer", tto_status, "2026-12-29T00:00:00Z")
            ids[name] = row["id"]
            r = c.post("/api/auth/login", json={"email": f"{name}@example.org", "password": PASSWORD})
            assert r.status_code == 200, r.text
            sessions[name] = (r.cookies[accounts.COOKIE], r.json()["user"]["csrf_token"])
        c.cookies.clear()

        raw = (FIX / "leak-sensor.json").read_text(encoding="utf-8")
        job = json.loads(raw)
        docs = [{"document_id": d["document_id"], "filename": f"{d['document_id']}.pdf", "title": d["document_id"],
                 "source": "fixture", "source_name": f"{d['document_id']}.pdf"} for d in job["documents"]]
        now = "2026-12-29T00:00:00Z"
        a = db.insert_case("Case A", "developer", None, now, docs, job_raw=raw, owner_id=ids["owner"])
        # TTO notes find their case by job id: case L needs a job of its own, as every gateway job has
        legacy = db.insert_case("Case L", "developer", None, now, docs,
                                job_raw=json.dumps(dict(job, job_id="cd" * 16), ensure_ascii=False))
        db.set_review(a["id"], REVIEW, "in_progress", now, reviewer_id=ids["tto"])

        def call(who: str, method: str, path: str, csrf: bool = True, **kw):
            c.cookies.clear()
            headers = kw.pop("headers", {})
            if who != "anon":
                cookie, token = sessions[who]
                c.cookies.set(accounts.COOKIE, cookie)
                if csrf:
                    headers[accounts.CSRF_HEADER] = token
            return c.request(method, path, headers=headers, **kw)

        r = call("tto", "POST", "/api/feedback", json=note_body(a["job_id"]))
        assert r.status_code == 201, r.text
        assert call("owner", "POST", f"/api/cases/{a['id']}/reports",
                    json={"kind": "self", "html": "<p>self</p>"}).status_code == 201
        yield SimpleNamespace(call=call, ids=ids, a=a["id"], legacy=legacy["id"], job_id=a["job_id"],
                              note=r.json()["feedback_id"], store=tmp_path / "data" / "trlens.db")


def upload(role: str) -> dict:
    files = [("documents", ("multi_a.pdf", (PDFS / "multi_a.pdf").read_bytes(), "application/pdf"))]
    return {"data": {"case": json.dumps({"uploaded_by": role, "idempotency_key": "k-1"})}, "files": files}


# Per route: (method, path, request keywords, expected status per user: anon, owner, other, pending, tto, tto2, admin).
# {a}: case A (owner's), {legacy}: case L (no owner), {note}: tto's note, {pending}/{other}: those accounts.
TABLE = [
    ("GET", "/api/me", {}, (401, 200, 200, 200, 200, 200, 200)),
    ("GET", "/api/me/dashboard", {}, (401, 200, 200, 200, 200, 200, 200)),
    ("GET", "/api/samples", {}, (401, 404, 404, 404, 404, 404, 404)),          # no sample mode with accounts
    ("POST", "/api/samples/leak-sensor", {"json": {}}, (401, 404, 404, 404, 404, 404, 404)),
    ("GET", "/api/cases", {}, (401, 200, 200, 200, 200, 200, 200)),
    ("GET", "/api/cases/{a}", {}, (401, 200, 404, 404, 200, 200, 200)),
    ("GET", "/api/cases/{legacy}", {}, (401, 404, 404, 404, 200, 200, 200)),
    ("GET", "/api/cases/{a}/documents/P1", {}, (401, 200, 404, 404, 200, 200, 200)),
    ("POST", "/api/cases", "upload:developer", (401, 201, 201, 201, 201, 201, 201)),
    ("POST", "/api/cases", "upload:tto", (401, 403, 403, 403, 201, 201, 201)),
    ("POST", "/api/cases/{a}/send", {"json": {}}, (401, 200, 404, 404, 403, 403, 200)),
    ("PATCH", "/api/cases/{a}", {"json": {"clear_error": True}}, (401, 200, 404, 404, 403, 403, 200)),
    ("DELETE", "/api/cases/{a}", {}, (401, 204, 404, 404, 403, 403, 204)),
    ("DELETE", "/api/cases/{legacy}", {}, (401, 404, 404, 404, 403, 403, 204)),
    ("PUT", "/api/cases/{a}/review", {"json": {"review": REVIEW, "review_state": "in_progress"}},
     (401, 403, 403, 403, 200, 200, 200)),
    ("POST", "/api/cases/{a}/reports", {"json": {"kind": "self", "html": "<p>x</p>"}},
     (401, 201, 404, 404, 201, 201, 201)),
    ("POST", "/api/cases/{a}/reports", {"json": {"kind": "reviewed", "html": "<p>x</p>"}},
     (401, 403, 404, 404, 201, 201, 201)),
    ("GET", "/api/cases/{a}/reports", {}, (401, 200, 404, 404, 200, 200, 200)),
    ("GET", "/api/cases/{a}/reports/self_assessment.html", {}, (401, 200, 404, 404, 200, 200, 200)),
    ("GET", "/api/feedback", {}, (401, 403, 403, 403, 200, 200, 200)),
    ("GET", "/api/feedback/export?format=csv", {}, (401, 403, 403, 403, 200, 200, 200)),
    ("POST", "/api/feedback", "note", (401, 403, 403, 403, 201, 201, 201)),
    ("PATCH", "/api/feedback/{note}", {"json": {"note": "Changed."}}, (401, 403, 403, 403, 200, 403, 200)),
    ("DELETE", "/api/feedback/{note}", {}, (401, 403, 403, 403, 204, 403, 204)),
    ("GET", "/api/admin/users", {}, (401, 403, 403, 403, 403, 403, 200)),
    ("PATCH", "/api/admin/users/{pending}", {"json": {"action": "approve_tto"}}, (401, 403, 403, 403, 403, 403, 200)),
    ("POST", "/api/admin/users/{other}/password", {}, (401, 403, 403, 403, 403, 403, 200)),
]
CASES = [pytest.param(m, p, kw, who, codes[i], id=f"{m} {p} {kw if isinstance(kw, str) else ''} as {who}")
         for m, p, kw, codes in TABLE for i, who in enumerate(WHO)]


@pytest.mark.parametrize("method, path, kw, who, expected", CASES)
def test_permission_table(world, method, path, kw, who, expected):
    path = path.format(a=world.a, legacy=world.legacy, note=world.note, pending=world.ids["pending"],
                       other=world.ids["other"])
    if kw == "upload:developer":
        kw = upload("developer")
    elif kw == "upload:tto":
        kw = upload("tto")
    elif kw == "note":
        kw = {"json": note_body(world.job_id)}
    r = world.call(who, method, path, **kw)
    assert r.status_code == expected, r.text


def test_every_api_route_is_in_the_table():
    """A new route must get its line in the table (and in the design's table)."""
    from app.main import app
    public = {"/api/settings", "/api/gateway", "/api/auth/signup", "/api/auth/login", "/api/auth/logout"}
    routes = {(m, r.path) for r in app.routes if r.path.startswith("/api/") and r.path not in public
              for m in getattr(r, "methods", ()) if m != "HEAD"}
    tabled = {(m, p.split("?")[0].replace("{a}", "{case_ref}").replace("{legacy}", "{case_ref}")
               .replace("/P1", "/{doc}").replace("self_assessment.html", "{name}")
               .replace("{note}", "{feedback_id}").replace("leak-sensor", "{name}")
               .replace("{pending}", "{user_id}").replace("{other}", "{user_id}")) for m, p, _, _ in TABLE}
    assert routes == tabled


# ---------------------------------------------------------------- what each user sees and what is recorded

def case_ids(world, who: str) -> list[str]:
    return [c["id"] for c in world.call(who, "GET", "/api/cases").json()["cases"]]


def test_case_list_shows_only_visible_cases(world):
    assert case_ids(world, "owner") == [world.a]
    assert case_ids(world, "other") == [] and case_ids(world, "pending") == []
    assert case_ids(world, "tto") == case_ids(world, "admin") == [world.a, world.legacy]


def test_upload_records_its_owner(world):
    r = world.call("other", "POST", "/api/cases", **upload("developer"))
    assert r.json()["owner_id"] == world.ids["other"] and r.json()["uploaded_by"] == "developer"
    assert case_ids(world, "other") == [r.json()["id"]]


def test_review_records_its_reviewer(world):
    r = world.call("tto2", "PUT", f"/api/cases/{world.a}/review", json={"review": REVIEW, "review_state": "done"})
    assert r.json()["reviewer_id"] == world.ids["tto2"]


def test_note_records_its_author(world):
    with sqlite3.connect(world.store) as con:
        assert con.execute("SELECT author_id FROM feedback").fetchall() == [(world.ids["tto"],)]


def test_changes_need_the_csrf_token(world):
    r = world.call("owner", "DELETE", f"/api/cases/{world.a}", csrf=False)
    assert r.status_code == 403 and r.json()["code"] == "CSRF_FAILED"
    assert world.call("owner", "GET", f"/api/cases/{world.a}", csrf=False).status_code == 200


def test_hidden_case_answers_like_a_missing_one(world):
    hidden = world.call("other", "GET", f"/api/cases/{world.a}")
    missing = world.call("other", "GET", "/api/cases/c999")
    assert hidden.status_code == missing.status_code == 404 and hidden.json() == missing.json()


def audit(world) -> list[tuple]:
    with sqlite3.connect(world.store) as con:
        return con.execute("SELECT user_id, action, case_ref FROM audit_log WHERE action NOT LIKE 'login%'"
                           " ORDER BY seq").fetchall()


def test_actions_are_audited(world):
    before = audit(world)
    assert (world.ids["tto"], "feedback.create", world.a) in before
    assert (world.ids["owner"], "report.create", world.a) in before
    world.call("tto", "GET", f"/api/cases/{world.a}")
    world.call("tto", "GET", f"/api/cases/{world.a}")              # again within 10 minutes: not logged twice
    world.call("tto", "GET", f"/api/cases/{world.a}/documents/P1")
    world.call("tto", "PUT", f"/api/cases/{world.a}/review", json={"review": REVIEW, "review_state": "done"})
    world.call("owner", "DELETE", f"/api/cases/{world.a}")
    tto, owner = world.ids["tto"], world.ids["owner"]
    assert audit(world)[len(before):] == [(tto, "case.view", world.a), (tto, "document.download", world.a),
                                          (tto, "review.save", world.a), (owner, "case.delete", world.a)]


def test_refused_requests_change_nothing(world):
    world.call("other", "DELETE", f"/api/cases/{world.a}")
    world.call("tto", "DELETE", f"/api/cases/{world.a}")
    world.call("tto2", "DELETE", f"/api/feedback/{world.note}")
    world.call("owner", "PUT", f"/api/cases/{world.a}/review", json={"review": REVIEW, "review_state": "done"})
    a = world.call("admin", "GET", f"/api/cases/{world.a}").json()
    assert a["review_state"] == "in_progress" and a["reviewer_id"] == world.ids["tto"]
    assert [n["feedback_id"] for n in world.call("admin", "GET", "/api/feedback").json()["feedback"]] == [world.note]


def test_without_see_all_a_tto_sees_only_its_cases(world, monkeypatch):
    """F4 turns TTO_SEES_ALL_CASES off: then a TTO officer sees its own cases (and, with F4, those sent to it)."""
    monkeypatch.setattr(accounts, "TTO_SEES_ALL_CASES", False)
    assert world.call("tto", "GET", f"/api/cases/{world.a}").status_code == 404
    assert case_ids(world, "tto") == []
    assert world.call("tto", "GET", "/api/feedback").json() == {"feedback": []}
    assert world.call("tto", "POST", "/api/feedback", json=note_body(world.job_id)).status_code == 404
    assert case_ids(world, "admin") == [world.a, world.legacy]


# ---------------------------------------------------------------- accounts off: as before

def test_accounts_off_records_no_owner_and_no_audit(tmp_path, monkeypatch):
    from app import assess
    from app.main import app
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    cfg = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports"), "fixtures_dir": str(FIX)}
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("TRLENS_SETTINGS", str(tmp_path / "config.json"))
    monkeypatch.delenv("TRLENS_SAMPLES", raising=False)
    with TestClient(app) as c:
        r = c.post("/api/cases", **upload("tto"))
        assert r.status_code == 201 and r.json()["owner_id"] is None
        assert c.delete(f"/api/cases/{r.json()['id']}").status_code == 204
    with sqlite3.connect(tmp_path / "data" / "trlens.db") as con:
        assert con.execute("SELECT COUNT(*) FROM audit_log").fetchone() == (0,)


# ---------------------------------------------------------------- account administration

def admin(world, method: str, path: str, **kw):
    return world.call("admin", method, "/api/admin/users" + path, **kw)


def test_admin_lists_accounts_without_passwords(world):
    users = admin(world, "GET", "").json()["users"]
    assert [u["display_name"] for u in users] == list(USERS)
    assert all("password_hash" not in u for u in users)


def test_approving_a_tto_request_takes_effect_at_once(world):
    pending = world.ids["pending"]
    assert world.call("pending", "GET", "/api/feedback").status_code == 403
    r = admin(world, "PATCH", f"/{pending}", json={"action": "approve_tto"})
    assert (r.json()["role"], r.json()["tto_status"]) == ("tto", "approved")
    assert world.call("pending", "GET", "/api/feedback").status_code == 200       # same session, new role
    assert world.call("pending", "GET", "/api/me").json()["user"]["role"] == "tto"


def test_rejecting_takes_the_tto_role_back(world):
    r = admin(world, "PATCH", f"/{world.ids['tto2']}", json={"action": "reject_tto"})
    assert (r.json()["role"], r.json()["tto_status"]) == ("developer", "rejected")
    assert world.call("tto2", "GET", f"/api/cases/{world.a}").status_code == 404


def test_disabling_signs_out_and_enabling_lets_back_in(world):
    other = world.ids["other"]
    admin(world, "PATCH", f"/{other}", json={"action": "disable"})
    assert world.call("other", "GET", "/api/me").status_code == 401
    world.call("anon", "POST", "/api/auth/logout")
    r = world.call("anon", "POST", "/api/auth/login", json={"email": "other@example.org", "password": PASSWORD})
    assert r.status_code == 401
    admin(world, "PATCH", f"/{other}", json={"action": "enable"})
    r = world.call("anon", "POST", "/api/auth/login", json={"email": "other@example.org", "password": PASSWORD})
    assert r.status_code == 200


def test_temporary_password_replaces_the_old_one(world):
    other = world.ids["other"]
    temp = admin(world, "POST", f"/{other}/password").json()["password"]
    assert len(temp) == 12
    assert world.call("other", "GET", "/api/me").status_code == 401                # signed out everywhere
    login = lambda pw: world.call("anon", "POST", "/api/auth/login", json={"email": "other@example.org", "password": pw})
    assert login(PASSWORD).status_code == 401
    assert login(temp).status_code == 200


@pytest.mark.parametrize("target, action, code", [
    ("admin", "disable", "SELF"), ("admin", "approve_tto", "ADMIN_ACCOUNT"), ("admin", "reject_tto", "ADMIN_ACCOUNT")])
def test_admin_actions_that_are_refused(world, target, action, code):
    r = admin(world, "PATCH", f"/{world.ids[target]}", json={"action": action})
    assert r.status_code == 409 and r.json()["code"] == code


def test_admin_action_input(world):
    assert admin(world, "PATCH", f"/{world.ids['other']}", json={"action": "delete"}).status_code == 422
    assert admin(world, "PATCH", "/u999", json={"action": "disable"}).status_code == 404
    assert admin(world, "POST", "/u999/password").status_code == 404


def test_admin_actions_are_audited(world):
    other = world.ids["other"]
    admin(world, "PATCH", f"/{other}", json={"action": "disable"})
    admin(world, "POST", f"/{other}/password")
    with sqlite3.connect(world.store) as con:
        rows = con.execute("SELECT user_id, action, detail FROM audit_log WHERE action LIKE 'user.%' ORDER BY seq").fetchall()
    who = world.ids["admin"]
    assert rows == [(who, "user.disable", json.dumps({"user": other})), (who, "user.reset_password", json.dumps({"user": other}))]


def test_settings_tell_the_screen_whether_sign_up_is_open(world):
    assert world.call("anon", "GET", "/api/settings").json()["allow_signup"] is True


def test_case_carries_the_name_of_who_uploaded_it(world):
    a = world.call("tto", "GET", f"/api/cases/{world.a}").json()
    legacy = world.call("tto", "GET", f"/api/cases/{world.legacy}").json()
    assert (a["owner_id"], a["owner_name"]) == (world.ids["owner"], "owner")
    assert (legacy["owner_id"], legacy["owner_name"]) == (None, None)


def test_case_list_audits_the_cases_of_others_once(world):
    before = len(audit(world))
    world.call("tto", "GET", "/api/cases")
    world.call("tto", "GET", "/api/cases")                    # the screen refreshes the list: not logged again
    world.call("owner", "GET", "/api/cases")                  # its own case: not logged
    tto = world.ids["tto"]
    assert audit(world)[before:] == [(tto, "case.view", world.a), (tto, "case.view", world.legacy)]


# ---------------------------------------------------------------- dashboard (design 8)

def test_dashboard_shows_each_account_its_own_part(world):
    own = world.call("owner", "GET", "/api/me/dashboard").json()
    assert [c["id"] for c in own["cases"]] == [world.a] and own["reviewer"] is None
    assert own["summary"]["total"] == 1 and own["missing_evidence"][0]["criterion_id"] == "SITE"
    assert [a["action"] for a in own["activity"]] == ["report.create", "login"]
    other = world.call("other", "GET", "/api/me/dashboard").json()
    assert other["cases"] == [] and other["reviewer"] is None
    assert [a["action"] for a in other["activity"]] == ["login"]
    assert world.call("pending", "GET", "/api/me/dashboard").json()["reviewer"] is None
    tto = world.call("tto", "GET", "/api/me/dashboard").json()
    assert tto["cases"] == []          # uploaded none: the TTO part holds the others' cases
    assert {c["id"] for c in tto["reviewer"]["to_review"]} == {world.a, world.legacy}
    assert [c["id"] for c in tto["reviewer"]["reviewed"]] == [world.a]
    assert tto["reviewer"]["feedback_count"] == 1
    assert [a["action"] for a in tto["activity"]] == ["feedback.create", "login"]     # case.view is left out
    tto2 = world.call("tto2", "GET", "/api/me/dashboard").json()
    assert tto2["reviewer"]["reviewed"] == [] and tto2["reviewer"]["feedback_count"] == 0


def test_dashboard_audits_the_cases_of_others_it_shows(world):
    world.call("tto2", "GET", "/api/me/dashboard")
    world.call("tto2", "GET", "/api/me/dashboard")
    with sqlite3.connect(world.store) as con:
        rows = con.execute("SELECT case_ref FROM audit_log WHERE user_id = ? AND action = 'case.view'",
                           (world.ids["tto2"],)).fetchall()
    assert sorted(r[0] for r in rows) == sorted([world.a, world.legacy])


def test_feedback_export_mine_gives_only_the_notes_of_the_account(world):
    assert world.call("tto", "GET", "/api/feedback/export?format=json&mine=1").json()[0]["feedback_id"] == world.note
    assert world.call("tto2", "GET", "/api/feedback/export?format=json&mine=1").json() == []
    assert len(world.call("tto2", "GET", "/api/feedback/export?format=json").json()) == 1
