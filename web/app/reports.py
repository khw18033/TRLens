"""Report files in local-reports/<case>/.

- self_assessment.json / .html: the AI result. The TRLens server writes them by itself as soon as the
  gateway's final answer is stored (assess.py) or a sample is opened, so every assessed case has its report
  even when nobody opens it on the screen. The HTML written here is text only and carries
  <meta name="trlens-report" content="auto">; when the result is first shown, the screen replaces it with
  its own page, which adds the evidence crops of the PDF pages (static/js/reports.js).
- reviewed_<time>.json / .html and reviewed_final.*: the same plus the TTO's input, written by the screen
  after each saved review (POST /api/cases/{id}/reports).

The JSON always carries the gateway's job exactly as received (original_job) and keeps the TTO's input
apart from it (tto_review), with a comparison of the two once the TTO has decided.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import logging
import re
from pathlib import Path

from . import db

log = logging.getLogger("trlens")

UI_VERSION = "0.2.0"
AUTO_MARK = '<meta name="trlens-report" content="auto">'
REPORT_FILE = re.compile(r"^(self_assessment|reviewed_(final|\d{8}-\d{6}))\.(html|json)$")
VERDICTS = ("confirmed", "insufficient", "mismatch")


NEED = {
    "APCTT-C01": "A paper or report stating the basic principle observed and its scientific basis (literature review, theory).",
    "APCTT-C02": "A concept note describing the intended application and how the principle would be applied (design concept, feasibility study).",
    "APCTT-C03": "Analytical or experimental proof of concept: calculations, simulations or first lab experiments with their results.",
    "APCTT-C04": "A laboratory test report of the component or breadboard: test set-up, conditions and measured results.",
    "APCTT-C05": "A validation report in a relevant (simulated or realistic) environment, with test conditions and results.",
    "APCTT-C06": "A demonstration report of a prototype or model system in a relevant environment, with performance data.",
    "APCTT-C07": "A field trial or pilot report of the prototype in the real operational environment, with results.",
    "APCTT-C08": "Qualification, certification or acceptance test records showing the final system is complete and works as intended.",
    "APCTT-C09": "Records of the system in actual operation: deployment, operating data, users or commercial use.",
    "APCTT-C10": "A table of measured results against stated requirements or targets (values, units, pass/fail).",
    "APCTT-C11": "A clear description of what was tested (test article, version) and the test environment and conditions.",
    "APCTT-C12": "Traceable sources: dated documents, named authors or organisations, and references for each claim."
}  # documents that would show each criterion (same as need.APCTT-Cxx, en)


def now_utc() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def report_dir(reports_dir: Path, case: dict) -> Path:
    r = (case["job"] or {}).get("result") or {}
    cid = re.sub(r"[^A-Za-z0-9_.-]", "_", str(r.get("case_id") or "case"))[:40]
    return reports_dir / f"{case['id']}_{cid}_{(case['job_id'] or 'nojob')[:8]}"


def _criteria(result: dict) -> list[str]:
    return list((result.get("criterion_status") or {}).keys())


def comparison(case: dict) -> dict | None:
    """The TTO's judgement next to the AI result, once the TTO has decided (review.decision set).
    Evidence ids follow the screen: <criterion>-E<n>, n counted from 1 in evidence_reference order."""
    review, job = case.get("review") or {}, case.get("job") or {}
    decision = review.get("decision")
    if not decision:
        return None
    r = job.get("result") or {}
    completed = job.get("status") == "finished" and r.get("assessment_status") == "completed"
    ai_trl = r.get("predicted_trl") if completed else None
    tto_trl = review.get("trl") if decision == "different" else ai_trl if decision == "agree" else None
    ai_status = r.get("criterion_status") or {}
    crit_rv = review.get("criteria") or {}
    differ = [{"criterion_id": cid, "ai": ai_status.get(cid), "tto": v.get("status"), "note": v.get("note") or ""}
              for cid, v in crit_rv.items() if isinstance(v, dict) and v.get("status") and v.get("status") != ai_status.get(cid)]
    judged = sum(1 for v in crit_rv.values() if isinstance(v, dict) and v.get("status"))
    ev_ids = [f"{cid}-E{i + 1}" for cid in _criteria(r) for i, _ in enumerate((r.get("evidence_reference") or {}).get(cid) or [])]
    ev_rv = review.get("evidence") or {}
    counts = {k: 0 for k in VERDICTS}
    for eid in ev_ids:
        v = (ev_rv.get(eid) or {}).get("verdict")
        if v in counts:
            counts[v] += 1
    return {
        "ai_trl": ai_trl, "ai_status": r.get("assessment_status") if job.get("status") == "finished" else job.get("status"),
        "tto_decision": decision, "tto_trl": tto_trl,
        "trl_differs": decision == "different" or (decision == "withhold" and ai_trl is not None),
        "criteria_total": len(ai_status), "criteria_judged": judged, "criteria_differ": differ,
        "evidence_total": len(ev_ids), "evidence_verified": sum(counts.values()), "evidence_verdicts": counts,
    }


def report_json(case: dict, kind: str, notes: list[dict]) -> dict:
    """The JSON report: the gateway's job exactly as received (original_job) and, for the reviewed
    report, the TTO's input kept apart from it."""
    out = {
        "data_label": "Sample data" if case["sample"] else "Live result from the assessment gateway",
        "report_kind": "reviewed" if kind == "reviewed" else "self_assessment",
        "case": {"id": case["id"], "title": case["title"], "uploaded_by": case["uploaded_by"],
                 "sample_fixture": case["sample"], "created_at": case["created_at"],
                 "documents": [{k: d[k] for k in ("position", "document_id", "filename", "title", "page_count", "sha256")}
                               for d in case["documents"]]},
        "original_job": json.loads(db.job_text(case["id"]) or "null"),
        "generated_at": now_utc(), "app": {"name": "TRLens", "ui_version": UI_VERSION},
    }
    if kind == "reviewed":
        out["tto_review"] = {"source": "TTO officer", "review_state": case["review_state"],
                             "reviewed_at": case["reviewed_at"], **(case["review"] or {}),
                             "comparison": comparison(case),
                             "feedback": [{k: n[k] for k in ("feedback_id", "target_type", "target_id", "criterion_id",
                                                             "evidence_id", "document_id", "page", "category", "note",
                                                             "selected_text", "updated_at")} for n in notes]}
    return out


def is_auto(path: Path) -> bool:
    """A self-assessment HTML written by this module (text only), not by the screen."""
    try:
        with path.open("r", encoding="utf-8") as f:
            return AUTO_MARK in f.read(2048)
    except OSError:
        return False


def write_auto(reports_dir: Path, case_ref: str) -> list[str]:
    """Writes self_assessment.json, and self_assessment.html unless the screen already wrote its own, for a
    case with a final answer. Never raises: a report that cannot be written is logged."""
    try:
        case = db.get_case(case_ref)
        if case is None or case["job"] is None or case["job"].get("status") not in ("finished", "error"):
            return []
        folder = report_dir(reports_dir, case)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "self_assessment.json").write_text(
            json.dumps(report_json(case, "self", []), ensure_ascii=False, indent=2), encoding="utf-8")
        out = ["self_assessment.json"]
        page = folder / "self_assessment.html"
        if not page.is_file() or is_auto(page):
            page.write_text(auto_html(case), encoding="utf-8")
            out.append("self_assessment.html")
        return out
    except Exception:
        log.exception("automatic report of %s could not be written", case_ref)
        return []


# ---------------------------------------------------------------- the text-only HTML report

CSS = """body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#1b2430;max-width:920px;margin:24px auto;padding:0 16px}
h1{font-size:24px;margin:8px 0 4px}h2{font-size:19px;margin:26px 0 8px;border-bottom:1px solid #dde3ea;padding-bottom:4px}
h3{font-size:16px;margin:18px 0 6px}.label{display:inline-block;padding:3px 10px;border-radius:999px;font-weight:700;font-size:13px}
.live{background:#e3f6e8;color:#0d5a24}.sample{background:#fff1d6;color:#7a4b00}.note{color:#566273;font-size:13px}
table{border-collapse:collapse;width:100%;margin:6px 0}th,td{border:1px solid #dde3ea;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#f4f6f9;width:190px}.trl{font-size:30px;font-weight:800}.crit{border:1px solid #dde3ea;border-radius:8px;padding:8px 12px;margin:8px 0}
.st{font-weight:700}.met{color:#0d6b2c}.notmet{color:#a3231b}.insuff{color:#8a5a00}q{display:block;margin:4px 0 4px 12px;color:#334;font-style:italic}
.ai{background:#e8eefc;color:#1d3f8f;border-radius:4px;padding:0 6px;font-size:12px;font-weight:700}.mono{font-family:ui-monospace,Consolas,monospace;font-size:13px}"""

ST_CLASS = {"met": "met", "not met": "notmet", "insufficient evidence": "insuff"}


def _e(v) -> str:
    return html.escape("" if v is None else str(v))


def _crit_key(cid: str) -> tuple:
    m = re.search(r"C(\d+)$", cid)
    return (int(m.group(1)) if m else 99, cid)


def auto_html(case: dict) -> str:
    job = case["job"] or {}
    r = job.get("result") or {}
    sample = bool(case["sample"])
    label = (f'<span class="label sample">Sample data | sample job {_e(case["sample"])}</span>' if sample
             else '<span class="label live">Live result from the assessment gateway</span>')
    docs = "<br>".join(f'{_e(d["document_id"] or d["local_id"])} | {_e(d["filename"])}'
                       f'{" (" + str(d["page_count"]) + " pages)" if d["page_count"] else ""}'
                       f'{" <span class=mono>" + _e((d["sha256"] or "")[:12]) + "…</span>" if d["sha256"] else ""}'
                       for d in case["documents"])
    t = r.get("assessment_target") or {}
    rows = [("Case", f'{_e(case["title"])} | {_e(r.get("case_id") or "-")} | job <span class=mono>{_e(job.get("job_id") or "-")}</span>'),
            ("Documents", docs),
            ("Assessment target", f'{_e(t.get("description"))} | {_e(t.get("type"))} | <span class=mono>{_e(t.get("target_id"))}</span>' if t else "-"),
            ("Versions", f'service {_e(job.get("service_version") or "-")} | schema {_e(r.get("schema_version") or "-")} | checklist {_e(r.get("checklist_version") or "-")}'),
            ("Uploaded by", f'{"Sample data" if sample else _e(case["uploaded_by"])} | {_e(case["created_at"])}'),
            ("Report written", now_utc())]
    meta = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows)

    if job.get("status") == "error":
        g = job.get("error") or {}
        status = (f'<p class="trl">No TRL</p><p><b>The gateway ended the job with an error.</b> '
                  f'<span class=mono>error.code: {_e(g.get("code"))} | retryable: {str(bool(g.get("retryable"))).lower()}</span><br>{_e(g.get("message"))}</p>')
    elif r.get("assessment_status") == "completed":
        u = r.get("uncertainty") or {}
        extra = []
        if u.get("kind") == "trl_interval":
            extra.append(f'range TRL {_e(u.get("lower"))}–{_e(u.get("upper"))}')
        if isinstance(r.get("confidence"), (int, float)):
            extra.append(f'confidence {round(100 * r["confidence"])}%')
        status = (f'<p class="trl">TRL {_e(r.get("predicted_trl") or "-")} <span class="ai">AI</span></p>'
                  f'<p class="note">{_e(" | ".join(extra))}{" | " if extra else ""}AI output, to be verified by a person.</p>')
    elif r.get("assessment_status") == "abstained":
        status = (f'<p class="trl">Not determined <span class="ai">AI</span></p>'
                  f'<p>The assessment abstained: <span class=mono>abstention_reason: {_e(r.get("abstention_reason") or "-")}</span>. No TRL is given.</p>')
    else:
        status = (f'<p class="trl">No TRL</p><p><b>The assessment failed.</b> '
                  f'<span class=mono>error_code: {_e(r.get("error_code") or "-")}</span>. No TRL is given.</p>')
    if r.get("trl_rationale"):
        status += f'<p><b>Rationale:</b> {_e(r["trl_rationale"])}</p>'

    crit = []
    st, why, miss, ev = (r.get(k) or {} for k in ("criterion_status", "criterion_rationale", "missing_evidence", "evidence_reference"))
    for cid in sorted(st, key=_crit_key):
        s = st[cid]
        evs = "".join(f'<li>{_e(e.get("document_id"))} p.{_e(e.get("page"))}'
                      f'{"<q>" + _e(e.get("supporting_span")) + "</q>" if e.get("supporting_span") else " (page cited without a quotation)"}</li>'
                      for e in ev.get(cid) or [])
        crit.append(f'<div class="crit"><b>{_e(cid)}</b> | <span class="st {ST_CLASS.get(s, "insuff")}">{_e(s)}</span>'
                    f'{"<p><b>Rationale:</b> " + _e(why[cid]) + "</p>" if why.get(cid) else ""}'
                    f'{"<p><b>Missing evidence:</b> " + _e(miss[cid]) + "</p>" if miss.get(cid) else ""}'
                    f'{"<ul>" + evs + "</ul>" if evs else "<p class=note>No evidence cited.</p>"}'
                    f'{"<p class=note><b>Documents that would show this</b> (TRLens guidance, not an AI judgement): " + _e(NEED[cid]) + "</p>" if s != "met" and cid in NEED else ""}</div>')
    gaps = [f'<li><b>{_e(cid)}</b> - {_e(st[cid])}{": " + _e(miss[cid]) if miss.get(cid) else ""}</li>'
            for cid in sorted(st, key=_crit_key) if st[cid] != "met" or miss.get(cid)]
    nxt = r.get("predicted_trl")
    nid = f"APCTT-C{nxt + 1:02d}" if job.get("status") == "finished" and r.get("assessment_status") == "completed" and isinstance(nxt, int) and nxt < 9 else None
    if nid and st.get(nid) != "met" and nid in NEED:
        gaps.append(f'<li><b>To reach TRL {nxt + 1}:</b> {_e(NEED[nid])} (TRLens guidance, not an AI judgement)</li>')
    title = f'TRLens self-assessment report | {case["title"]}{" | Sample data" if sample else ""}'
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">{AUTO_MARK}<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)}</title><style>{CSS}</style></head><body>
{label}
<h1>Self-assessment report</h1>
<p class="note">Written by the TRLens server when the gateway's answer arrived (text only). Opening the result on the TRLens screen replaces this file with the full report, which adds the cited PDF page crops. The JSON file next to it keeps the gateway's job exactly as received.</p>
<table>{meta}</table>
<h2>AI assessment <span class="ai">AI</span></h2>
{status}
{"<h3>Criteria</h3>" + "".join(crit) if crit else ""}
{"<h3>Evidence gaps (not met, or missing evidence)</h3><ul>" + "".join(gaps) + "</ul>" if gaps else ""}
<p class="note">TRLens | Independent project, not an official APCTT or UN service{" | Sample data" if sample else ""}</p>
</body></html>
"""
