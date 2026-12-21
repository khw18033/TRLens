"""Sends a stored case to the assessment gateway and stores the answer (no sign-in).

POST <gateway_url>/stage2/v1/assess, multipart parts "files" in upload order. The gateway waits until the
assessment ends and answers 200 with the job JSON (status finished or error). When its wait time runs out
it answers 202 {idempotency_key, ...}; the same request is then sent again with that key in the
Idempotency-Key header, and the gateway goes on waiting for the same job. 429 and 503 are sent again with
the same key after Retry-After. Any other refusal, or no answer at all, is stored as the case's
link_error; the screen then offers to send the same request again or a new one.

The job JSON is stored as the exact text received (db.update_case). Standard library only; each case is
sent from its own thread, one request at a time per case. Cases still waiting when the server stops are
sent again (same key) when it starts.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from pathlib import Path

from . import db

log = logging.getLogger("trlens")

ASSESS_PATH = "/stage2/v1/assess"
WAIT_S = 900              # ?timeout= asked of the gateway (10-1800, default 900)
# A final job in the gateway's error state with one of these codes is sent again at once as a new
# assessment (new Idempotency-Key): the gateway hands requests to several backends and one that has
# no model answers TEAM_MODEL_UNAVAILABLE, while the next request usually lands on a working one.
REROUTE_CODES = {"TEAM_MODEL_UNAVAILABLE"}
REROUTE_TRIES = 3
BUSY_TRIES = 20           # 429 / 503 sent again at most this many times


def multipart(files: list[tuple[str, bytes]]) -> tuple[bytes, str]:
    boundary = "trlens" + uuid.uuid4().hex
    out = []
    for name, data in files:
        safe = name.replace('"', "_").replace("\r", "").replace("\n", "")
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{safe}"\r\n'
                   f"Content-Type: application/pdf\r\n\r\n".encode() + data + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode())
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def network_error(e: BaseException) -> dict:
    """No answer from the gateway, as a short English message and a kind the screen translates:
    refused (nothing listens at the address), timeout, unreachable (no route, address not found)."""
    reason = getattr(e, "reason", e)
    if isinstance(reason, ConnectionRefusedError):
        kind, msg = "refused", "The gateway address refused the connection."
    elif isinstance(reason, (TimeoutError, socket.timeout)):
        kind, msg = "timeout", "The gateway did not answer in time."
    else:
        kind, msg = "unreachable", "The gateway could not be reached from this computer."
    return {"code": "NETWORK", "kind": kind, "message": msg, "detail": str(reason)[:300], "http": 0, "retryable": True}


CONFIG_PATH = "/stage2/v1/config"


def fetch_config(gateway_url: str, timeout: float = 5.0) -> dict:
    """GET <gateway>/stage2/v1/config (gateway contract Config). -> {"config": {...}} when the gateway
    answers with a usable Config, else {"config": None, "error": {...}}. The criteria descriptions, the
    checklist version and the limits are taken from it by the screen; the contract's values stay in
    use when it is not available (for example 401 when the gateway wants a team session for it)."""
    req = urllib.request.Request(f"{gateway_url}{CONFIG_PATH}", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            cfg = json.loads(res.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return {"config": None, "error": _error_of(e.code, e.read())}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"config": None, "error": network_error(e)}
    except ValueError:
        return {"config": None, "error": {"code": "BAD_ANSWER", "message": "The configuration is not JSON.", "http": 200}}
    ok = (isinstance(cfg, dict) and isinstance(cfg.get("criteria"), list) and cfg["criteria"]
          and all(isinstance(c, dict) and isinstance(c.get("criterion_id"), str) for c in cfg["criteria"])
          and all(isinstance(cfg.get(k), int) and not isinstance(cfg.get(k), bool) and cfg[k] > 0
                  for k in ("max_documents", "max_document_bytes", "max_total_pages")))
    if not ok:
        return {"config": None, "error": {"code": "BAD_ANSWER", "message": "The configuration does not follow the contract.", "http": 200}}
    keep = ("service_version", "checklist_version", "criteria", "max_documents", "max_document_bytes", "max_total_pages")
    return {"config": {k: cfg.get(k) for k in keep}}


def _error_of(code: int, body: bytes) -> dict:
    try:
        e = json.loads(body).get("error") or {}
    except (ValueError, AttributeError):
        e = {}
    return {"code": e.get("code") or f"HTTP_{code}", "message": e.get("message") or "", "http": code,
            "retryable": bool(e.get("retryable", code in (429, 503)))}


class Sender:
    def __init__(self, gateway_url: str, data_dir: Path, wait_s: float = WAIT_S,
                 on_final: Callable[[str], object] | None = None):
        """on_final(case_ref): called after a final answer (finished or error) is stored."""
        self.gateway_url, self.data_dir, self.wait_s, self.on_final = gateway_url, data_dir, wait_s, on_final
        self.active: set[str] = set()
        self.lock = threading.Lock()

    def start(self, case_ref: str) -> None:
        """Sends the case unless it is being sent already."""
        with self.lock:
            if case_ref in self.active:
                return
            self.active.add(case_ref)
        threading.Thread(target=self._run, args=(case_ref,), daemon=True, name=f"assess-{case_ref}").start()

    def resume(self) -> None:
        """At start-up: cases that were being sent are sent again with their key (the same job)."""
        for c in db.list_cases():
            if c["status"] in ("submitting", "queued", "running") and not c["sample"]:
                self.start(c["id"])

    def _files(self, case: dict) -> list[tuple[str, bytes]]:
        folder = self.data_dir / "pdfs" / case["id"]
        return [(d["filename"], (folder / f"{d['local_id']}.pdf").read_bytes()) for d in case["documents"]]

    def _run(self, case_ref: str) -> None:
        try:
            self._send(case_ref)
        except Exception as exc:          # never let a thread die silently: the case shows why
            log.exception("assess %s failed", case_ref)
            db.update_case(case_ref, db_now(), link_error={"code": "TRLENS_ERROR", "message": str(exc), "http": 0, "retryable": True})
        finally:
            with self.lock:
                self.active.discard(case_ref)

    def _send(self, case_ref: str) -> None:
        if not self.gateway_url:
            db.update_case(case_ref, db_now(), link_error={"code": "NO_GATEWAY", "http": 0, "retryable": False,
                           "message": "No gateway address (web/config.json gateway_url)."})
            return
        case = db.get_case(case_ref)
        if case is None:
            return
        body, ctype = multipart(self._files(case))
        key, busy, reroute = case["idempotency_key"], 0, 0
        db.set_status(case_ref, "running", db_now())
        while True:
            req = urllib.request.Request(f"{self.gateway_url}{ASSESS_PATH}?timeout={int(self.wait_s)}", data=body,
                                         method="POST", headers={"Content-Type": ctype, "Accept": "application/json",
                                                                 "Idempotency-Key": key})
            try:
                with urllib.request.urlopen(req, timeout=self.wait_s + 120) as res:
                    status, text = res.status, res.read().decode("utf-8")
            except urllib.error.HTTPError as e:
                err = _error_of(e.code, e.read())
                if e.code in (429, 503) and busy < BUSY_TRIES:
                    busy += 1
                    time.sleep(max(1.0, float(e.headers.get("Retry-After") or 2)))
                    continue
                db.update_case(case_ref, db_now(), link_error=err)
                return
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                # no answer: the gateway may still have the job, so the same key is kept for "send again"
                db.update_case(case_ref, db_now(), link_error=network_error(e))
                return
            if status == 202:                 # still assessing: wait again for the same job
                try:
                    key = json.loads(text).get("idempotency_key") or key
                except (ValueError, AttributeError):
                    pass
                db.update_case(case_ref, db_now(), idempotency_key=key)
                db.set_status(case_ref, "running", db_now())
                continue
            try:
                job = json.loads(text)
            except ValueError:
                job = None
            if not isinstance(job, dict) or job.get("status") not in ("finished", "error"):
                db.update_case(case_ref, db_now(), link_error={"code": "BAD_ANSWER", "http": status, "retryable": True,
                                                               "message": "The gateway answered without a final job."})
                return
            code = (job.get("error") or {}).get("code") if job.get("status") == "error" else None
            if code in REROUTE_CODES and reroute < REROUTE_TRIES:
                reroute += 1
                key = f"trlens-{uuid.uuid4().hex}"
                log.warning("case %s: gateway job %s ended with %s; sent again as a new assessment (%d/%d)",
                            case_ref, job.get("job_id"), code, reroute, REROUTE_TRIES)
                db.update_case(case_ref, db_now(), idempotency_key=key)
                time.sleep(1.0)
                continue
            db.update_case(case_ref, db_now(), job_raw=text, clear_error=True)
            if self.on_final:
                self.on_final(case_ref)
            return


def db_now() -> str:
    import datetime as dt
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
