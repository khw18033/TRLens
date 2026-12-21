"""The fake gateway answers with the job shape the screen reads.

    python -m pytest web/tests/test_fake_gateway.py -q
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_gateway  # noqa: E402

FIX = fake_gateway.FIXTURES
KEYS = {"PublicJob": {"job_id", "status", "documents", "result", "error", "service_version"},
        "Config": {"service_version", "checklist_version", "criteria", "max_documents", "max_document_bytes", "max_total_pages"},
        "ErrorEnvelope": {"error"}}


def problems(body: dict, kind: str) -> list[str]:
    """What is wrong with the shape of an answer ([] when nothing is)."""
    out = [f"keys {sorted(set(body) ^ KEYS[kind])}"] if set(body) != KEYS[kind] else []
    if kind == "PublicJob" and not out:
        final = {"finished": (True, False), "error": (False, True)}.get(body["status"], (False, False))
        if body["status"] not in ("queued", "running", "finished", "error"):
            out.append("status")
        if (body["result"] is not None, body["error"] is not None) != final:
            out.append("result or error does not fit the status")
    err = body.get("error")
    if err is not None and not {"code", "message", "retryable"} <= set(err):
        out.append("error")
    return out


@pytest.fixture(scope="module")
def gw():
    srv = fake_gateway.make_server(port=0, tick=0.3)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv
    srv.shutdown()


def call(url, method="GET", body=None, headers=None):
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def multipart(files):
    boundary = "b" + uuid.uuid4().hex
    out = b""
    for name, data in files:
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
                f"Content-Type: application/pdf\r\n\r\n").encode() + data + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


def login(base, code="test-code"):
    s, h, b = call(base + "/stage2/v1/session", "POST", json.dumps({"team_id": "T07", "code": code}).encode(),
                   {"Content-Type": "application/json"})
    return s, json.loads(b)


def test_health(gw):
    assert call(gw[0] + "/health/live")[0] == 200


def test_login(gw):
    s, b = login(gw[0], "wrong")
    assert s == 401 and problems(b, "ErrorEnvelope") == []
    s, b = login(gw[0])
    assert s == 200 and set(b) == {"team_id", "group", "access_token"}
    auth = {"Authorization": "Bearer " + b["access_token"]}
    s, _, body = call(gw[0] + "/stage2/v1/session", headers=auth)
    assert s == 200 and json.loads(body)["team_id"] == "T07"
    s, _, body = call(gw[0] + "/stage2/v1/config", headers=auth)
    assert s == 200 and problems(json.loads(body), "Config") == []
    assert call(gw[0] + "/stage2/v1/config")[0] == 401


def test_job_lifecycle_and_idempotency(gw):
    base = gw[0]
    tok = login(base)[1]["access_token"]
    files = [("leak-sensor-bench-test.pdf", (FIX / "leak-sensor-bench-test.pdf").read_bytes()),
             ("leak-sensor-site-plan.pdf", (FIX / "leak-sensor-site-plan.pdf").read_bytes())]
    body, ctype = multipart(files)
    key = uuid.uuid4().hex
    hdr = {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": key}
    assert call(base + "/stage2/v1/jobs", "POST", body, {k: v for k, v in hdr.items() if k != "Idempotency-Key"})[0] == 422
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body, hdr)
    job = json.loads(b)
    assert s == 202 and h["Location"] == f"/stage2/v1/jobs/{job['job_id']}" and h["Retry-After"] == "1"
    assert problems(job, "PublicJob") == [] and job["status"] == "queued"
    # same key, same files: the same job; same key, other files: 409
    s2, h2, b2 = call(base + "/stage2/v1/jobs", "POST", body, hdr)
    assert s2 == 202 and json.loads(b2)["job_id"] == job["job_id"]
    other, ctype2 = multipart(files[:1])
    assert call(base + "/stage2/v1/jobs", "POST", other, dict(hdr, **{"Content-Type": ctype2}))[0] == 409
    seen = []
    for _ in range(40):
        s, _, b = call(base + h["Location"], headers={"Authorization": "Bearer " + tok})
        j = json.loads(b)
        assert s == 200 and problems(j, "PublicJob") == []
        seen.append(j["status"])
        if j["status"] in ("finished", "error"):
            break
        time.sleep(0.1)
    assert seen[-1] == "finished" and "running" in seen
    fx = json.loads((FIX / "leak-sensor.json").read_text(encoding="utf-8"))
    assert j["result"] == fx["result"]                       # unchanged fixture result
    assert [d["document_id"] for d in j["documents"]] == ["leak-sensor-bench-test", "leak-sensor-site-plan"]
    # documents: full, range, 401, 404, 416
    url = base + j["documents"][1]["url"]
    s, h, data = call(url, headers={"Authorization": "Bearer " + tok})
    assert s == 200 and data == files[1][1] and h["Accept-Ranges"] == "bytes"
    s, h, data = call(url, headers={"Authorization": "Bearer " + tok, "Range": "bytes=0-9"})
    assert s == 206 and data == files[1][1][:10] and h["Content-Range"].startswith("bytes 0-9/")
    assert call(url)[0] == 401
    assert call(url, headers={"Authorization": "Bearer " + tok, "Range": "bytes=99999-"})[0] == 416
    assert call(base + f"/stage2/v1/jobs/{'0' * 32}", headers={"Authorization": "Bearer " + tok})[0] == 404


def test_fixture_by_name_and_positional_ids(gw):
    base = gw[0]
    tok = login(base)[1]["access_token"]
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    for fixture, status in (("abstained", "finished"), ("error", "error"), ("failed", "finished")):
        body, ctype = multipart([(f"x [fixture:{fixture}].pdf", pdf)])
        s, h, b = call(base + "/stage2/v1/jobs", "POST", body,
                       {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": uuid.uuid4().hex})
        assert s == 202
        for _ in range(40):
            j = json.loads(call(base + h["Location"], headers={"Authorization": "Bearer " + tok})[2])
            if j["status"] in ("finished", "error"):
                break
            time.sleep(0.1)
        assert j["status"] == status and problems(j, "PublicJob") == []
        assert [d["document_id"] for d in j["documents"]] == ["D001"]
    # an unknown file gets the default fixture with its evidence moved to D001
    body, ctype = multipart([("report.pdf", pdf)])
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body,
                   {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": uuid.uuid4().hex})
    time.sleep(0.7)
    j = json.loads(call(base + h["Location"], headers={"Authorization": "Bearer " + tok})[2])
    assert j["result"]["assessment_status"] == "completed"
    assert {e["document_id"] for v in j["result"]["evidence_reference"].values() for e in v} == {"D001"}


def test_cors(gw):
    s, h, _ = call(gw[0] + "/stage2/v1/jobs", "OPTIONS", headers={"Origin": "http://127.0.0.1:8090",
                                                                    "Access-Control-Request-Method": "POST"})
    assert s == 204 and h["Access-Control-Allow-Origin"] == "http://127.0.0.1:8090"
    assert "Idempotency-Key" in h["Access-Control-Allow-Headers"]
    s, h, _ = call(gw[0] + "/health/live", headers={"Origin": "http://evil.example"})
    assert "Access-Control-Allow-Origin" not in h


def test_injected_failure(gw):
    base, srv = gw
    tok = login(base)[1]["access_token"]
    srv.state.fail_next.append(503)
    body, ctype = multipart([("a.pdf", b"%PDF-1.4\n%%EOF")])
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body,
                   {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": "k1"})
    assert s == 503 and json.loads(b)["error"]["retryable"] is True


def test_screen_check_switches(gw):
    """[http-NNN] fails the first POST of a key only; [error-not-retryable] is the error fixture with retryable false."""
    base = gw[0]
    tok = login(base)[1]["access_token"]
    pdf = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
    body, ctype = multipart([("once [http-500].pdf", pdf)])
    hdr = {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": uuid.uuid4().hex}
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body, hdr)
    assert s == 500 and json.loads(b)["error"]["code"] == "TEST_FAILURE"
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body, hdr)            # the same request again
    assert s == 202 and h["Location"].startswith("/stage2/v1/jobs/")
    body, ctype = multipart([("final [error-not-retryable].pdf", pdf)])
    s, h, b = call(base + "/stage2/v1/jobs", "POST", body,
                   {"Authorization": "Bearer " + tok, "Content-Type": ctype, "Idempotency-Key": uuid.uuid4().hex})
    assert s == 202
    for _ in range(40):
        j = json.loads(call(base + h["Location"], headers={"Authorization": "Bearer " + tok})[2])
        if j["status"] in ("finished", "error"):
            break
        time.sleep(0.1)
    assert j["status"] == "error" and j["error"]["retryable"] is False and problems(j, "PublicJob") == []


def test_open_mode_needs_no_session():
    srv = fake_gateway.make_server(port=0, tick=0.2, open_=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        assert call(base + "/stage2/v1/config")[0] == 200
        body, ctype = multipart([("leak-sensor-bench-test.pdf", (FIX / "leak-sensor-bench-test.pdf").read_bytes()),
                                 ("leak-sensor-site-plan.pdf", (FIX / "leak-sensor-site-plan.pdf").read_bytes())])
        s, h, b = call(base + "/stage2/v1/jobs", "POST", body, {"Content-Type": ctype, "Idempotency-Key": uuid.uuid4().hex})
        assert s == 202
        for _ in range(40):
            j = json.loads(call(base + h["Location"])[2])
            if j["status"] == "finished":
                break
            time.sleep(0.1)
        assert j["status"] == "finished" and problems(j, "PublicJob") == []
        assert call(base + j["documents"][0]["url"])[0] == 200
    finally:
        srv.shutdown()


def test_assess_sync():
    """POST /stage2/v1/assess (the synchronous path): 200 with the finished job; 202 with
    idempotency_key after ?timeout=; the same request with that key waits for the same job."""
    srv = fake_gateway.make_server(port=0, tick=0.3, open_=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        files = [("leak-sensor-bench-test.pdf", (FIX / "leak-sensor-bench-test.pdf").read_bytes()),
                 ("leak-sensor-site-plan.pdf", (FIX / "leak-sensor-site-plan.pdf").read_bytes())]
        body, ctype = multipart(files)
        s, h, b = call(base + "/stage2/v1/assess", "POST", body, {"Content-Type": ctype})
        j = json.loads(b)
        assert s == 200 and j["status"] == "finished" and problems(j, "PublicJob") == []
        assert j["result"]["predicted_trl"] == 4
        s, h, b = call(base + "/stage2/v1/assess?timeout=0.1", "POST", body, {"Content-Type": ctype})
        pending = json.loads(b)
        assert s == 202 and pending["idempotency_key"] and pending["status"] in ("queued", "running")
        s, h, b = call(base + "/stage2/v1/assess", "POST", body, {"Content-Type": ctype, "Idempotency-Key": pending["idempotency_key"]})
        assert s == 200 and json.loads(b)["job_id"] == pending["job_id"]
    finally:
        srv.shutdown()
    closed = fake_gateway.make_server(port=0, tick=0.1)
    threading.Thread(target=closed.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{closed.server_address[1]}"
    try:
        body, ctype = multipart([("a.pdf", b"%PDF-1.4\n%%EOF")])
        assert call(base + "/stage2/v1/assess", "POST", body, {"Content-Type": ctype})[0] == 401
    finally:
        closed.shutdown()
