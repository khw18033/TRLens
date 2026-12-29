"""The TRLens web server: local store, and the sender to the gateway's POST /stage2/v1/assess (no sign-in).

    web/.venv/Scripts/python -m pytest web/tests/test_backend.py -q     (Windows)
    web/.venv/bin/python -m pytest web/tests/test_backend.py -q         (macOS, Linux)
"""
from __future__ import annotations

import json
import os
import threading
import time
import re
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

WEB = Path(__file__).resolve().parents[1]
ROOT = WEB.parent
FIX = ROOT / "samples"
PDFS = WEB / "tests" / "pdfs"
sys.path.insert(0, str(WEB))
sys.path.insert(0, str(WEB / "tests"))
import fake_gateway  # noqa: E402


@pytest.fixture()
def env(tmp_path, monkeypatch):
    """The store alone: the sender is off, the tests hand jobs in through PATCH."""
    from app import assess
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    yield from _client(tmp_path, monkeypatch, "http://127.0.0.1:18080")


@pytest.fixture()
def gw_env(tmp_path, monkeypatch):
    """The sender on, against a fake gateway that takes requests without sign-in."""
    srv = fake_gateway.make_server(port=0, tick=0.2, open_=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield from _client(tmp_path, monkeypatch, f"http://127.0.0.1:{srv.server_address[1]}")
    finally:
        srv.shutdown()


def _client(tmp_path, monkeypatch, gateway_url):
    cfg = {"data_dir": str(tmp_path / "data"), "reports_dir": str(tmp_path / "reports"),
           "fixtures_dir": str(FIX), "gateway_url": gateway_url}
    (tmp_path / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setenv("TRLENS_SETTINGS", str(tmp_path / "config.json"))
    from app.main import app
    with TestClient(app) as client:
        yield client, tmp_path


def upload(client, names, role="developer", key="k-1"):
    files = [("documents", (n, (PDFS / n).read_bytes(), "application/pdf")) for n in names]
    return client.post("/api/cases", data={"case": json.dumps({"uploaded_by": role, "idempotency_key": key})}, files=files)


def fixture_job(name, job_id="ab" * 16, doc_ids=None):
    """An sample job as the gateway would send it for this job (fake_gateway.build_final)."""
    fx = json.loads((FIX / f"{name}.json").read_text(encoding="utf-8"))
    ids = doc_ids or [d["document_id"] for d in fx["documents"]]
    return fake_gateway.build_final(name, job_id, ids, [f"title {i}" for i in ids])


def test_settings_and_pages(env):
    c, _ = env
    assert c.get("/api/settings").json() == {"gateway_url": "http://127.0.0.1:18080", "ui_version": "0.2.0", "samples": False,
                                         "accounts": "off", "allow_signup": False}
    assert c.get("/").status_code == 200
    assert c.get("/static/js/main.js").headers["content-type"].startswith("text/javascript")
    assert c.get("/static/../app/main.py").status_code == 404


def test_outbound_calls_only_to_the_gateway():
    """Only the sender (assess.py) and the gateway status route call out, both to gateway_url."""
    callers = {f.name for f in (WEB / "app").glob("*.py")
               if re.search(r"^\s*(import|from)\s+(urllib\.request|http\.client|httpx|requests|aiohttp)", f.read_text(encoding="utf-8"), re.M)}
    assert callers <= {"assess.py", "main.py"}, callers
    main = (WEB / "app" / "main.py").read_text(encoding="utf-8")
    assert re.findall(r"urlopen\(([^,]+)", main) == ['f"{url}/health/live"']


def wait_status(c, cid, wanted, s=15):
    end = time.time() + s
    while time.time() < end:
        case = c.get(f"/api/cases/{cid}").json()
        if case["status"] in wanted:
            return case
        time.sleep(0.1)
    raise AssertionError(f"status {case['status']} (link_error {case['link_error']})")


def test_sent_to_the_gateway_without_sign_in(gw_env):
    c, _ = gw_env
    files = [("documents", (n, (FIX / n).read_bytes(), "application/pdf")) for n in ("leak-sensor-bench-test.pdf", "leak-sensor-site-plan.pdf")]
    cid = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "developer", "idempotency_key": "k-gw"})}, files=files).json()["id"]
    case = wait_status(c, cid, ("completed", "failed", "error", "not_sent"))
    assert case["status"] == "completed", case["link_error"]
    assert case["job"]["result"]["predicted_trl"] == 4
    assert [d["document_id"] for d in case["documents"]] == ["leak-sensor-bench-test", "leak-sensor-site-plan"]
    from app import db
    assert json.loads(db.job_text(cid)) == case["job"]
    # a new assessment of the same PDFs: new key, new job
    r = c.post(f"/api/cases/{cid}/send", json={"same_key": False})
    assert r.status_code == 200 and r.json()["idempotency_key"] != "k-gw"
    case2 = wait_status(c, cid, ("completed", "not_sent"))
    assert case2["status"] == "completed" and case2["job_id"] != case["job_id"]
    assert c.get("/api/gateway").json()["reachable"] is True


def test_sender_waits_again_after_202(gw_env, tmp_path):
    """A gateway wait shorter than the assessment: 202 with idempotency_key, sent again, same job."""
    c, _ = gw_env
    from app import assess, db, main
    files = [("documents", ("ok_short.pdf", (PDFS / "ok_short.pdf").read_bytes(), "application/pdf"))]
    cid = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "tto", "idempotency_key": "k-202"})}, files=files).json()["id"]
    wait_status(c, cid, ("completed",))
    cfg = main.app.state.cfg
    db.update_case(cid, "2026-01-01T00:00:00Z", status="submitting")
    main._reset_job(cid)
    s = assess.Sender(cfg.gateway_url, cfg.data_dir, wait_s=0.05)
    s._send(cid)
    case = c.get(f"/api/cases/{cid}").json()
    assert case["status"] == "completed" and case["idempotency_key"].startswith("k-202")


def test_gateway_refusals_and_no_answer(tmp_path, monkeypatch):
    closed = fake_gateway.make_server(port=0, tick=0.1)        # wants a session: 401
    threading.Thread(target=closed.serve_forever, daemon=True).start()
    try:
        for url, code, http in ((f"http://127.0.0.1:{closed.server_address[1]}", None, 401), ("http://127.0.0.1:9", "NETWORK", 0)):
            (tmp_path / str(http)).mkdir()
            gen = _client(tmp_path / str(http), monkeypatch, url)
            c, _ = next(gen)
            files = [("documents", ("ok_short.pdf", (PDFS / "ok_short.pdf").read_bytes(), "application/pdf"))]
            cid = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "developer", "idempotency_key": "k-x"})}, files=files).json()["id"]
            case = wait_status(c, cid, ("not_sent",))
            assert case["link_error"]["http"] == http and (code is None or case["link_error"]["code"] == code)
            assert case["idempotency_key"] == "k-x"                 # kept: "send again" is the same request
            gen.close()
    finally:
        closed.shutdown()


def test_upload_checks(env):
    c, _ = env
    r = upload(c, ["ok_short.pdf", "fake.pdf", "encrypted.pdf"])
    assert r.status_code == 422 and [d["reason"] for d in r.json()["details"]] == ["err.corrupt", "err.encrypted"]
    r = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "nobody", "idempotency_key": "k"})},
               files=[("documents", ("a.pdf", b"%PDF-1.4\n%%EOF", "application/pdf"))])
    assert r.status_code == 422
    assert upload(c, ["too_many_pages.pdf"]).json()["details"] == [{"index": 0, "reason": "err.pages"}]


def test_total_size_over_80_mib(env):
    """The PDFs of one request, 80 MiB in total at most.
    Two PDFs of 40 MiB + 1 byte each (each within the contract's 50 MiB) are refused as a whole."""
    from app import checks
    c, _ = env
    head, tail = b"%PDF-1.4\n", b"\n%%EOF\n"
    each = checks.MAX_TOTAL_BYTES // 2 + 1
    pdf = head + b"0" * (each - len(head) - len(tail)) + tail
    assert len(pdf) <= checks.MAX_FILE_BYTES and 2 * len(pdf) > checks.MAX_TOTAL_BYTES
    files = [("documents", (n, pdf, "application/pdf")) for n in ("big_a.pdf", "big_b.pdf")]
    r = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "developer", "idempotency_key": "k-big"})}, files=files)
    assert r.status_code == 422 and r.json()["details"] == [{"reason": "err.totalSize"}]
    assert c.get("/api/cases").json()["cases"] == []


def test_live_case_flow(env):
    c, tmp = env
    r = upload(c, ["multi_a.pdf", "multi_b.pdf"], role="tto", key="key-123")
    assert r.status_code == 201
    case = r.json()
    assert case["status"] == "submitting" and case["uploaded_by"] == "tto" and case["idempotency_key"] == "key-123"
    assert [d["local_id"] for d in case["documents"]] == ["P1", "P2"] and case["documents"][0]["page_count"] >= 1
    cid = case["id"]
    assert c.get(f"/api/cases/{cid}/documents/P2").content == (PDFS / "multi_b.pdf").read_bytes()
    # the gateway accepted it
    r = c.patch(f"/api/cases/{cid}", json={"job_location": "/stage2/v1/jobs/" + "ab" * 16})
    assert r.json()["status"] == "queued"
    assert c.patch(f"/api/cases/{cid}", json={"job_location": "http://evil/x"}).status_code == 422
    # running, then finished: the job text is stored exactly as sent, document ids are mapped by position
    running = {"job_id": "ab" * 16, "status": "running", "documents": [
        {"document_id": "D001", "title": "a", "url": "/x"}, {"document_id": "D002", "title": "b", "url": "/y"}],
        "result": None, "error": None, "service_version": "1"}
    assert c.patch(f"/api/cases/{cid}", json={"job_raw": json.dumps(running)}).json()["status"] == "running"
    job = fixture_job("solar-pump", doc_ids=["D001", "D002"])
    raw = json.dumps(job, indent=1)
    r = c.patch(f"/api/cases/{cid}", json={"job_raw": raw})
    case = r.json()
    assert case["status"] == "completed" and case["job_id"] == "ab" * 16 and case["result_hash"]
    assert [d["document_id"] for d in case["documents"]] == ["D001", "D002"]
    assert c.get(f"/api/cases/{cid}/documents/D001").content == (PDFS / "multi_a.pdf").read_bytes()
    from app import db
    assert db.job_text(cid) == raw
    # another job for the same case is refused; a bad job is refused
    assert c.patch(f"/api/cases/{cid}", json={"job_raw": json.dumps(dict(job, job_id="cd" * 16))}).status_code == 409
    assert c.patch(f"/api/cases/{cid}", json={"job_raw": "{\"status\": \"finished\"}"}).status_code == 422


@pytest.mark.parametrize("name,status", [("abstained", "abstained"), ("failed", "failed"), ("error", "error"),
                                         ("leak-sensor", "completed"), ("solar-pump", "completed"), ("queued", "queued"), ("running", "running")])
def test_status_from_job(env, name, status):
    c, _ = env
    cid = upload(c, ["multi_a.pdf", "multi_b.pdf"]).json()["id"]
    waiting = name in ("queued", "running")
    job = json.loads((FIX / f"{'leak-sensor' if waiting else name}.json").read_text(encoding="utf-8"))
    if waiting:
        job.update(status=name, result=None)
    job["job_id"] = "ef" * 16
    assert c.patch(f"/api/cases/{cid}", json={"job_raw": json.dumps(job)}).json()["status"] == status


def test_not_sent_and_resubmit(env):
    c, _ = env
    cid = upload(c, ["ok_short.pdf"]).json()["id"]
    r = c.patch(f"/api/cases/{cid}", json={"link_error": {"code": "NETWORK", "message": "no route", "http": 0, "retryable": True}})
    assert r.json()["status"] == "not_sent" and r.json()["link_error"]["code"] == "NETWORK"
    r = c.patch(f"/api/cases/{cid}", json={"status": "submitting", "idempotency_key": "new-key"})
    assert r.json()["status"] == "submitting" and r.json()["link_error"] is None and r.json()["idempotency_key"] == "new-key"


def test_no_gateway_address_by_default(tmp_path, monkeypatch):
    """The gateway address is not committed to the repository: without a setting it is empty."""
    monkeypatch.delenv("TRLENS_GATEWAY_URL", raising=False)
    (tmp_path / "config.json").write_text(json.dumps({"data_dir": str(tmp_path / "data")}), encoding="utf-8")
    monkeypatch.setenv("TRLENS_SETTINGS", str(tmp_path / "config.json"))
    from app.main import app
    with TestClient(app) as client:
        assert client.get("/api/settings").json()["gateway_url"] == ""
    assert json.loads((WEB / "config.example.json").read_text(encoding="utf-8"))["gateway_url"] == ""


def test_review_and_reports(env):
    c, tmp = env
    cid = upload(c, ["multi_a.pdf", "multi_b.pdf"], role="tto").json()["id"]
    finished_job = fixture_job("leak-sensor")
    c.patch(f"/api/cases/{cid}", json={"job_raw": json.dumps(finished_job)})
    assert c.post(f"/api/cases/{cid}/reports", json={"kind": "reviewed", "html": "<p>x</p>"}).status_code == 409
    bad = {"review": {"decision": "different"}, "review_state": "in_progress"}
    assert c.put(f"/api/cases/{cid}/review", json=bad).status_code == 422
    assert c.put(f"/api/cases/{cid}/review", json={"review": {"decision": "agree"}, "review_state": "done"}).status_code == 422
    review = {"decision": "different", "trl": 3, "rationale": "Bench test only.",
              "criteria": {"BENCH": {"status": "met", "note": ""}},
              "evidence": {"BENCH-E1": {"verdict": "confirmed", "note": "p.1 matches"}, "SITE-E1": {"verdict": "mismatch", "note": ""}}}
    r = c.put(f"/api/cases/{cid}/review", json={"review": review, "review_state": "in_progress"})
    assert r.status_code == 200 and r.json()["review_state"] == "in_progress" and r.json()["review"]["trl"] == 3
    # TTO feedback on the job
    job_id = r.json()["job_id"]
    note = {"assessment_id": job_id, "target_type": "evidence", "target_id": "BENCH-E1", "trl": None, "criterion_id": "BENCH",
            "evidence_id": "BENCH-E1", "document_id": "leak-sensor-bench-test", "page": 1, "bbox_norm": None,
            "note": "Please send the lab log.", "category": "clarification_request", "selected_text": None,
            "snapshot_path": None, "ui_version": "0.2.0"}
    assert c.post("/api/feedback", json=note).status_code == 201
    assert c.post(f"/api/cases/{cid}/reports", json={"kind": "self", "html": "<p>self</p>"}).status_code == 201
    r = c.post(f"/api/cases/{cid}/reports", json={"kind": "reviewed", "html": "<p>rev</p>"})
    assert r.status_code == 201
    r = c.put(f"/api/cases/{cid}/review", json={"review": review, "review_state": "done"})
    assert r.json()["review_state"] == "done" and r.json()["reviewed_at"]
    r = c.post(f"/api/cases/{cid}/reports", json={"kind": "reviewed", "final": True, "html": "<p>final</p>"})
    files = r.json()["files"]
    assert "reviewed_final.html" in files and "reviewed_final.json" in files
    folder = Path(r.json()["folder"])
    assert folder.parent == tmp / "reports"
    data = json.loads((folder / "reviewed_final.json").read_text(encoding="utf-8"))
    assert data["data_label"].startswith("Live") and data["report_kind"] == "reviewed"
    assert data["original_job"] == finished_job
    assert data["tto_review"]["source"] == "TTO officer" and data["tto_review"]["trl"] == 3
    assert data["tto_review"]["feedback"][0]["category"] == "clarification_request"
    self_data = json.loads((folder / "self_assessment.json").read_text(encoding="utf-8"))
    assert "tto_review" not in self_data and self_data["report_kind"] == "self_assessment"
    listed = [x["file"] for x in c.get(f"/api/cases/{cid}/reports").json()["reports"]]
    assert "self_assessment.html" in listed and "reviewed_final.json" in listed
    assert c.get(f"/api/cases/{cid}/reports/reviewed_final.html").text == "<p>final</p>"
    assert c.get(f"/api/cases/{cid}/reports/..%2F..%2Fconfig.json").status_code == 404


def test_review_needs_a_final_answer(env):
    c, _ = env
    cid = upload(c, ["ok_short.pdf"]).json()["id"]
    r = c.put(f"/api/cases/{cid}/review", json={"review": {"decision": "agree", "rationale": "ok"}, "review_state": "done"})
    assert r.status_code == 409


def test_delete(env):
    c, tmp = env
    cid = upload(c, ["ok_short.pdf"]).json()["id"]
    assert (tmp / "data" / "pdfs" / cid).is_dir()
    assert c.delete(f"/api/cases/{cid}").status_code == 204
    assert not (tmp / "data" / "pdfs" / cid).exists()
    assert c.get(f"/api/cases/{cid}").status_code == 404


# ---------------------------------------------------------------- sample mode, automatic report, gateway config

def test_samples_only_in_sample_mode(env, tmp_path, monkeypatch):
    c, _ = env
    assert c.get("/api/samples").json()["code"] == "SAMPLE_MODE_OFF"
    assert c.post("/api/samples/leak-sensor", json={}).status_code == 404


def test_sample_mode_opens_fixtures_and_refuses_uploads(tmp_path, monkeypatch):
    from app import assess
    monkeypatch.setattr(assess.Sender, "start", lambda self, case_ref: None)
    monkeypatch.setenv("TRLENS_SAMPLES", "1")
    for c, _ in _client(tmp_path, monkeypatch, "http://127.0.0.1:18080"):
        assert c.get("/api/settings").json()["samples"] is True
        assert any(s["name"] == "leak-sensor" for s in c.get("/api/samples").json()["samples"])
        r = c.post("/api/samples/leak-sensor", json={"uploaded_by": "tto"})
        assert r.status_code == 201, r.text
        case = r.json()
        assert case["sample"] == "leak-sensor"
        reps = c.get(f"/api/cases/{case['id']}/reports").json()["reports"]
        files = {f["file"]: f for f in reps}
        assert "self_assessment.json" in files and files["self_assessment.html"]["auto"] is True
        assert upload(c, ["ok_short.pdf"]).status_code == 409


def test_automatic_report_when_the_job_is_final(gw_env):
    c, tmp = gw_env
    files = [("documents", (n, (FIX / n).read_bytes(), "application/pdf")) for n in ("leak-sensor-bench-test.pdf",)]
    cid = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "developer", "idempotency_key": "k-auto"})}, files=files).json()["id"]
    wait_status(c, cid, ("completed", "failed", "error", "abstained", "not_sent"))
    for _ in range(50):
        reps = {f["file"]: f for f in c.get(f"/api/cases/{cid}/reports").json()["reports"]}
        if "self_assessment.html" in reps:
            break
        time.sleep(0.1)
    assert reps["self_assessment.html"]["auto"] is True and "self_assessment.json" in reps
    g = c.get("/api/gateway").json()
    assert g["reachable"] is True and g["config"]["max_documents"] == 3 and len(g["config"]["criteria"]) == 12


def test_network_error_kinds():
    import socket as so
    from app.assess import network_error
    assert network_error(ConnectionRefusedError())["kind"] == "refused"
    assert network_error(so.timeout())["kind"] == "timeout"
    e = network_error(OSError("Name or service not known"))
    assert e["kind"] == "unreachable" and e["code"] == "NETWORK" and e["retryable"] is True


def test_screen_files_are_revalidated(env):
    c, _ = env
    assert c.get("/").headers["cache-control"] == "no-cache"
    r = c.get("/static/js/i18n_gateway.js")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    r2 = c.get("/static/js/i18n_gateway.js", headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304 and not r2.content


def test_old_browser_cache_is_cleared_once(env):
    c, _ = env
    r = c.get("/")
    assert r.headers.get("clear-site-data") == '"cache"' and "trlens_ui" in r.cookies
    assert "clear-site-data" not in c.get("/").headers      # the same screen version: not again


def test_team_model_unavailable_is_sent_again_as_a_new_assessment(tmp_path, monkeypatch):
    """The gateway may answer a final job in the error state TEAM_MODEL_UNAVAILABLE (one of its
    backends has no model); TRLens sends it again with a new key and keeps the working answer."""
    import http.server
    keys, final = [], fixture_job("leak-sensor")

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"{}")
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            keys.append(self.headers.get("Idempotency-Key"))
            job = ({"job_id": "e" * 32, "status": "error", "result": None, "documents": final["documents"],
                    "error": {"code": "TEAM_MODEL_UNAVAILABLE", "message": "The backend rejected this assessment input.",
                              "retryable": False}} if len(keys) == 1 else final)
            data = json.dumps(job).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for c, _ in _client(tmp_path, monkeypatch, f"http://127.0.0.1:{srv.server_address[1]}"):
            files = [("documents", (n, (FIX / n).read_bytes(), "application/pdf")) for n in ("leak-sensor-bench-test.pdf", "leak-sensor-site-plan.pdf")]
            cid = c.post("/api/cases", data={"case": json.dumps({"uploaded_by": "developer", "idempotency_key": "k-tm"})}, files=files).json()["id"]
            case = wait_status(c, cid, ("completed", "failed", "error", "not_sent"))
            assert case["status"] == "completed" and case["job"]["result"]["predicted_trl"] == 4
            assert len(keys) == 2 and keys[0] == "k-tm" and keys[1] != "k-tm"
    finally:
        srv.shutdown()
