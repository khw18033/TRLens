"""Fake assessment gateway for development, answered from the example jobs in samples/. Standard library only.

    python web/tests/fake_gateway.py [--port 18080] [--code test-code] [--tick 1.5] [--default solar-pump]

It runs no model. It lets the TRLens screen be developed without a real gateway:
sign-in, multipart submission with Idempotency-Key, 202 + Location + Retry-After, polling through
queued -> running -> finished/error, and authorized PDF download with Range.

Which result a job gets: the sample whose own PDFs were uploaded (same SHA-256), else a sample named in
a file name ("...[fixture:abstained]...pdf"), else --default. The document ids
of the sample are kept when the files match it; otherwise the uploads get D001.. and the fixture's
evidence is moved to them by position. The result itself is the fixture's, unchanged.

Two more file-name switches for checking the screen (no colon, so they work in Windows file names):
"[http-500]" (any status 100-599) answers the first POST /jobs of that Idempotency-Key with that HTTP
status (429 and 503 with Retry-After: 1), and the same request sent again with the same key is accepted;
"[error-not-retryable]" gives the error sample with error.retryable set to false.

CORS: requests from http://127.0.0.1:<any> and http://localhost:<any> are allowed, and Location,
Retry-After, Content-Range and Accept-Ranges are exposed, as a browser app on loopback needs.
"""
from __future__ import annotations

import argparse
import copy
import email.parser
import email.policy
import hashlib
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "samples"

MAX_DOCS, MAX_BYTES, MAX_PAGES = 3, 52_428_800, 300
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
TEAM_RE = re.compile(r"^T[0-9]{2}$")
ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$")
SERVICE_VERSION = "1.0.0-fake"

FINAL_FIXTURES = ("solar-pump", "leak-sensor", "abstained", "failed", "error")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def sample_hashes() -> dict[str, tuple[str, str]]:
    """sha256 of each sample PDF -> (sample name, document id)."""
    out: dict[str, tuple[str, str]] = {}
    for name in FINAL_FIXTURES:
        for d in load_fixture(name)["documents"]:
            out.setdefault(sha((FIXTURES / f"{d['document_id']}.pdf").read_bytes()), (name, d["document_id"]))
    return out


CRITERIA = [
    ("APCTT-C01", "Basic principles (TRL 1): the report states the scientific or engineering principles on which the assessed technology is based, citing observations, studies or literature."),
    ("APCTT-C02", "Concept formulated (TRL 2): the report describes a practical application of those principles and how the assessed technology is intended to work in it."),
    ("APCTT-C03", "Proof of concept (TRL 3): the report presents analytical or laboratory results that demonstrate the critical function or characteristic of the assessed technology."),
    ("APCTT-C04", "Laboratory validation (TRL 4): the report states that the assessed component or a low-fidelity breadboard was tested in a laboratory environment and reports the results."),
    ("APCTT-C05", "Relevant-environment validation (TRL 5): the report states that the assessed component or breadboard was tested in a simulated or relevant environment representative of the intended environment, and reports the results."),
    ("APCTT-C06", "Prototype in relevant environment (TRL 6): the report states that a representative model or prototype of the assessed system or subsystem was demonstrated in a relevant environment."),
    ("APCTT-C07", "Prototype in operational environment (TRL 7): the report states that a prototype close to the final configuration was demonstrated in the actual operational environment."),
    ("APCTT-C08", "System qualified (TRL 8): the report states that the final system was completed and qualified through test and demonstration against its requirements."),
    ("APCTT-C09", "Proven in operation (TRL 9): the report states that the final system was used successfully in actual operations or deployment over a stated period."),
    ("APCTT-C10", "Quantified results against requirements: the report compares measured performance with stated requirements or acceptance criteria and says whether they were met."),
    ("APCTT-C11", "Environment and test article defined: the report describes the test conditions and the configuration or fidelity of the tested article (for example breadboard, prototype, production unit) relative to the intended application."),
    ("APCTT-C12", "Evidence matches the assessment target: the cited evidence concerns the assessed target itself (component, subsystem, system or technology), not a different element or only the parent project as a whole."),
]


class State:
    def __init__(self, code: str, tick: float, default: str, open_: bool = False):
        self.code, self.tick, self.default, self.open = code, tick, default, open_
        self.lock = threading.Lock()
        self.tokens: dict[str, str] = {}            # token -> team
        self.jobs: dict[str, dict] = {}             # job_id -> job record
        self.keys: dict[tuple[str, str], tuple[str, str]] = {}   # (team, key) -> (fingerprint, job_id)
        self.samples = sample_hashes()
        self.fail_next: list[int] = []              # HTTP status to answer the next POST /jobs with (tests)
        self.http_once: set[tuple[str, str]] = set()   # (team, key) already answered by a [http-NNN] file name


def pick_fixture(files: list[tuple[str, bytes]], default: str, samples: dict[str, tuple[str, str]]) -> tuple[str, list[str] | None]:
    """(fixture name, document ids or None when the uploads get D001..)."""
    hashes = [sha(d) for _, d in files]
    found = [samples.get(h) for h in hashes]
    if all(found) and len({f[0] for f in found}) == 1:
        return found[0][0], [f[1] for f in found]
    for fname, _ in files:
        m = re.search(r"\[fixture:([A-Za-z0-9-]+)\]", fname or "")
        if m and m.group(1) in FINAL_FIXTURES:
            return m.group(1), None
    return default, None


def build_final(fixture: str, job_id: str, doc_ids: list[str], titles: list[str]) -> dict:
    """The fixture's job with this job's id and documents. The result object is the fixture's, except
    that evidence document ids are moved to the uploads by position when the uploads got new ids."""
    fx = load_fixture(fixture)
    job = {"job_id": job_id, "status": fx["status"], "documents": [], "result": copy.deepcopy(fx["result"]),
           "error": copy.deepcopy(fx["error"]), "service_version": SERVICE_VERSION}
    job["documents"] = [{"document_id": d, "title": t, "url": f"/stage2/v1/jobs/{job_id}/documents/{d}"}
                        for d, t in zip(doc_ids, titles)]
    fx_ids = [d["document_id"] for d in fx["documents"]]
    r = job["result"]
    if r and fx_ids != doc_ids[:len(fx_ids)]:
        move = {old: doc_ids[min(i, len(doc_ids) - 1)] for i, old in enumerate(fx_ids)}
        for items in r.get("evidence_reference", {}).values():
            for e in items:
                e["document_id"] = move.get(e["document_id"], doc_ids[0])
    return job


class Handler(BaseHTTPRequestHandler):
    server_version = "FakeStage2Gateway/1.0"
    st: State

    def log_message(self, fmt, *args):     # quiet
        pass

    # ------------------------------------------------------------ helpers
    def cors(self):
        origin = self.headers.get("Origin", "")
        if ORIGIN_RE.match(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Expose-Headers", "Location, Retry-After, Content-Range, Accept-Ranges")

    def send_json(self, status: int, body, headers: dict | None = None):
        data = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def err(self, status: int, code: str, message: str, retryable: bool = False, headers=None):
        self.send_json(status, {"error": {"code": code, "message": message, "retryable": retryable}}, headers)

    def team(self) -> str | None:
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return self.st.tokens.get(auth[7:].strip())
        return "OPEN" if self.st.open else None     # --open: no team session needed

    def body(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    # ------------------------------------------------------------ routes
    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, Idempotency-Key, Range")
        self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health/live":
            return self.send_json(200, {"status": "ok"})
        team = self.team()
        if path.startswith("/stage2/") and team is None:
            return self.err(401, "AUTH_REQUIRED", "Sign in first.")
        if path == "/stage2/v1/session":
            return self.send_json(200, {"team_id": team, "group": "A"})
        if path == "/stage2/v1/config":
            return self.send_json(200, {"service_version": SERVICE_VERSION, "checklist_version": "APCTT-2026-CHECKLIST-v1",
                                        "criteria": [{"criterion_id": i, "description": d} for i, d in CRITERIA],
                                        "max_documents": MAX_DOCS, "max_document_bytes": MAX_BYTES, "max_total_pages": MAX_PAGES})
        m = re.fullmatch(r"/stage2/v1/jobs/([0-9a-f]{32})", path)
        if m:
            job = self.current(m.group(1), team)
            return self.send_json(200, job) if job else self.err(404, "JOB_NOT_FOUND", "No such job.")
        m = re.fullmatch(r"/stage2/v1/jobs/([0-9a-f]{32})/documents/([A-Za-z0-9][A-Za-z0-9_.:-]{0,127})", path)
        if m:
            return self.document(m.group(1), m.group(2), team)
        return self.err(404, "NOT_FOUND", "No such route.")

    def do_DELETE(self):
        if urlsplit(self.path).path != "/stage2/v1/session":
            return self.err(404, "NOT_FOUND", "No such route.")
        auth = self.headers.get("Authorization", "")
        if not self.team():
            return self.err(401, "AUTH_REQUIRED", "Sign in first.")
        self.st.tokens.pop(auth[7:].strip(), None)
        self.send_response(204)
        self.cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/stage2/v1/session":
            try:
                req = json.loads(self.body() or b"{}")
            except ValueError:
                return self.err(422, "INVALID_REQUEST", "JSON body {team_id, code}.")
            if not (isinstance(req, dict) and TEAM_RE.match(str(req.get("team_id", ""))) and req.get("code") == self.st.code):
                return self.err(401, "INVALID_TEAM_CODE", "Team ID or code is not valid.")
            token = secrets.token_urlsafe(24)
            self.st.tokens[token] = req["team_id"]
            return self.send_json(200, {"team_id": req["team_id"], "group": "A", "access_token": token})
        if path == "/stage2/v1/jobs":
            return self.submit()
        if path == "/stage2/v1/assess":
            return self.submit(sync=True)
        return self.err(404, "NOT_FOUND", "No such route.")

    # ------------------------------------------------------------ jobs
    def submit(self, sync: bool = False):
        """POST /stage2/v1/jobs (202 + Location), or with sync POST /stage2/v1/assess: it
        waits for the end and answers 200 with the job, or 202 {idempotency_key, job_id, status} after
        ?timeout= seconds; the same request with that key in Idempotency-Key waits for the same job."""
        team = self.team()
        if team is None and sync:
            q = parse_qs(urlsplit(self.path).query)
            team = "SYNC" if q.get("team_id") else None     # (team_id and code also come as form fields, below)
        if team is None and not sync:
            return self.err(401, "AUTH_REQUIRED", "Sign in first.")
        if self.st.fail_next:
            status = self.st.fail_next.pop(0)
            return self.err(status, {429: "RATE_LIMITED", 503: "UNAVAILABLE"}.get(status, "TEST_FAILURE"),
                            "Injected failure.", status in (429, 503), {"Retry-After": "1"} if status in (429, 503) else None)
        key = self.headers.get("Idempotency-Key", "") or ("assess-" + secrets.token_hex(12) if sync else "")
        if not KEY_RE.match(key):
            return self.err(422, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header: [A-Za-z0-9_-]{1,128}.")
        ctype = self.headers.get("Content-Type", "")
        if not ctype.lower().startswith("multipart/form-data"):
            return self.err(415, "UNSUPPORTED_MEDIA_TYPE", "multipart/form-data with parts named files.")
        raw = self.body()
        if len(raw) > MAX_DOCS * MAX_BYTES + 1_048_576:
            return self.err(413, "TOO_LARGE", "Request too large.")
        msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
            b"Content-Type: " + ctype.encode("latin-1") + b"\r\n\r\n" + raw)
        files, case_profile, form = [], None, {}
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if name == "files":
                files.append((part.get_filename() or "document.pdf", part.get_payload(decode=True) or b""))
            elif name == "case_profile":
                case_profile = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            elif name in ("team_id", "code"):
                form[name] = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if team is None:                                   # sync without --open: the form's team code
            if not (TEAM_RE.match(form.get("team_id", "")) and form.get("code") == self.st.code):
                return self.err(401, "INVALID_TEAM_CODE", "Team ID or code is not valid.")
            team = form["team_id"]
        if not 1 <= len(files) <= MAX_DOCS:
            return self.err(422, "INVALID_DOCUMENTS", "One to three PDF parts named files.")
        for fname, data in files:
            if len(data) > MAX_BYTES:
                return self.err(413, "DOCUMENT_TOO_LARGE", f"{fname}: larger than 50 MiB.")
            if not data.startswith(b"%PDF-"):
                return self.err(422, "NOT_A_PDF", f"{fname}: not a PDF.")
        names = " ".join(f for f, _ in files)
        m = re.search(r"\[http-([1-5][0-9]{2})\]", names)
        if m:
            with self.st.lock:
                first = (team, key) not in self.st.http_once
                self.st.http_once.add((team, key))
            if first:
                status = int(m.group(1))
                return self.err(status, "TEST_FAILURE", f"Injected HTTP {status} (file name [http-{status}]).",
                                status in (429, 503), {"Retry-After": "1"} if status in (429, 503) else None)
        not_retryable = "[error-not-retryable]" in names
        fingerprint = sha(json.dumps([sha(d) for _, d in files] + [case_profile]).encode())
        with self.st.lock:
            seen = self.st.keys.get((team, key))
            if seen and seen[0] != fingerprint:
                return self.err(409, "IDEMPOTENCY_KEY_REUSED", "This key was used for different inputs.")
            if seen:
                job_id = seen[1]
            else:
                job_id = secrets.token_hex(16)
                fixture, ids = pick_fixture(files, self.st.default, self.st.samples)
                if not_retryable:
                    fixture = "error"
                ids = ids or [f"D{i + 1:03d}" for i in range(len(files))]
                titles = [re.sub(r"\.pdf$", "", f, flags=re.I) for f, _ in files]
                self.st.jobs[job_id] = {"team": team, "created": time.monotonic(), "fixture": fixture,
                                        "ids": ids, "titles": titles, "pdfs": dict(zip(ids, (d for _, d in files))),
                                        "not_retryable": not_retryable}
                self.st.keys[(team, key)] = (fingerprint, job_id)
        if seen and not sync:
            job = self.current(job_id, team)
            return self.send_json(202, job, {"Location": f"/stage2/v1/jobs/{job_id}", "Retry-After": "1"})
        if sync:
            q = parse_qs(urlsplit(self.path).query)
            try:
                wait = max(0.05, min(1800.0, float(q.get("timeout", ["900"])[0])))
            except ValueError:
                wait = 900.0
            end = time.monotonic() + wait
            job = self.current(job_id, team)
            while job["status"] not in ("finished", "error") and time.monotonic() < end:
                time.sleep(0.05)
                job = self.current(job_id, team)
            if job["status"] in ("finished", "error"):
                return self.send_json(200, job)
            return self.send_json(202, {"idempotency_key": key, "job_id": job_id, "status": job["status"]})
        job = self.current(job_id, team)
        self.send_json(202, job, {"Location": f"/stage2/v1/jobs/{job_id}", "Retry-After": "1"})

    def current(self, job_id: str, team: str) -> dict | None:
        rec = self.st.jobs.get(job_id)
        if not rec or rec["team"] != team:
            return None
        age = time.monotonic() - rec["created"]
        docs = [{"document_id": d, "title": t, "url": f"/stage2/v1/jobs/{job_id}/documents/{d}"}
                for d, t in zip(rec["ids"], rec["titles"])]
        if age < self.st.tick:
            status = "queued"
        elif age < 2 * self.st.tick:
            status = "running"
        else:
            job = build_final(rec["fixture"], job_id, rec["ids"], rec["titles"])
            if rec.get("not_retryable") and job.get("error"):
                job["error"]["retryable"] = False
            return job
        return {"job_id": job_id, "status": status, "documents": docs, "result": None, "error": None,
                "service_version": SERVICE_VERSION}

    def document(self, job_id: str, doc_id: str, team: str | None):
        if team is None:
            return self.err(401, "AUTH_REQUIRED", "Sign in first.")
        rec = self.st.jobs.get(job_id)
        if not rec or rec["team"] != team or doc_id not in rec["pdfs"]:
            return self.err(404, "DOCUMENT_NOT_FOUND", "No such document.")
        data = rec["pdfs"][doc_id]
        rng = self.headers.get("Range", "")
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
        status, start, end = 200, 0, len(data) - 1
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(int(m.group(2)), len(data) - 1) if m.group(2) else len(data) - 1
            else:
                start = max(0, len(data) - int(m.group(2)))
            if start >= len(data) or start > end:
                return self.err(416, "RANGE_NOT_SATISFIABLE", "Range outside the file.",
                                headers={"Content-Range": f"bytes */{len(data)}"})
            status = 206
        chunk = data[start:end + 1]
        self.send_response(status)
        self.cors()
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
        self.send_header("Content-Length", str(len(chunk)))
        self.end_headers()
        self.wfile.write(chunk)


def make_server(port: int = 18080, code: str = "test-code", tick: float = 1.5, default: str = "solar-pump",
                open_: bool = False):
    state = State(code, tick, default, open_)
    handler = type("BoundHandler", (Handler,), {"st": state})
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.state = state
    return srv


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=18080)
    ap.add_argument("--code", default="test-code", help="the team access code to accept (any team ID T00-T99)")
    ap.add_argument("--tick", type=float, default=1.5, help="seconds in queued, then in running")
    ap.add_argument("--default", default="solar-pump", choices=FINAL_FIXTURES,
                    help="fixture for uploads that match none")
    ap.add_argument("--open", action="store_true", help="take every request without a team session (no sign-in)")
    a = ap.parse_args()
    srv = make_server(a.port, a.code, a.tick, a.default, a.open)
    who = "no sign-in needed" if a.open else f"team T01-T99, code {a.code!r}"
    print(f"Fake assessment gateway on http://127.0.0.1:{a.port}  ({who}, fixtures {FIXTURES})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
