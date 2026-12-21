// The only place that reads the gateway's PublicJob (gateway contract, components.schemas.PublicJob).
// The result object is kept unchanged; this module only shapes it for the screen.
import { critInfo, critOrder } from "./checklist.js";

const ST = {"met": "met", "not met": "notmet", "insufficient evidence": "insuff"};
export const OFFICIAL_CHECKLIST = "APCTT-2026-CHECKLIST-v1";

/* PublicJob -> screen result, or null while the job is queued or running.
   status: completed | abstained | failed (job finished, result.assessment_status) | error (gateway error).
   A TRL number is kept only for completed: an abstention, failure or error never shows one. */
export function fromPublicJob(job){
  if (!job || (job.status !== "finished" && job.status !== "error")) return null;
  const r = job.result || null;
  const status = job.status === "error" ? "error" : (r?.assessment_status || "failed");
  const ids = Object.keys(r?.criterion_status || {});
  const official = !ids.length || ids.every(id => critInfo(id).known);
  return {
    status, job_id: job.job_id, service_version: job.service_version || null,
    gatewayError: job.status === "error" ? (job.error || {code: "UNKNOWN", message: "", retryable: false}) : null,
    predicted_trl: status === "completed" && Number.isInteger(r?.predicted_trl) ? r.predicted_trl : null,
    range: status === "completed" && r?.uncertainty?.kind === "trl_interval" ? [r.uncertainty.lower, r.uncertainty.upper] : null,
    confidence: status === "completed" && typeof r?.confidence === "number" ? r.confidence : null,
    trl_rationale: r?.trl_rationale || null, abstention_reason: r?.abstention_reason || null, error_code: r?.error_code || null,
    case_id: r?.case_id || null, target: r?.assessment_target || null,
    schema_version: r?.schema_version || null, checklist_version: r?.checklist_version || null,
    official,                       // every criterion is in the APCTT checklist: the TRL 1-9 ladder applies
    criteria: critOrder(ids).map(id => {
      const rationale = r.criterion_rationale?.[id] || "", missing = r.missing_evidence?.[id] || "";
      return {
        id, status: ST[r.criterion_status[id]] || "insuff", rawStatus: r.criterion_status[id],
        rationale, missing, why: rationale || missing,
        // supporting_span is optional. pdfium line-end marks (U+0002, U+FFFE) are dropped for display only.
        ev: (r.evidence_reference?.[id] || []).map(e => ({document_id: e.document_id, page: e.page, span: cleanSpan(e.supporting_span)})),
      };
    }),
    // evidence cited for criteria that have no status (kept, so nothing of the result is lost)
    extraEvidence: Object.keys(r?.evidence_reference || {}).filter(id => !(id in (r?.criterion_status || {}))),
  };
}

export const evId = (cid, i) => `${cid}-E${i+1}`;

// Accordion rows open by default: the decided level and the next one; every row of a non-ladder checklist.
export function defaultOpen(r){
  const s = new Set();
  if (!r.official){ r.criteria.forEach(x => s.add(x.id)); return s; }
  if (r.predicted_trl){ s.add(r.predicted_trl); if (r.predicted_trl < 9) s.add(r.predicted_trl + 1); } else s.add(1);
  return s;
}

// Every quoted passage on one page of one document (deduplicated by text).
export function spansOnPage(c, doc, p){
  if (!c?.result) return [];
  const m = new Map();
  c.result.criteria.forEach(x => x.ev.forEach((e, i) => {
    if (e.document_id === doc && e.page === p && e.span && !m.has(e.span)) m.set(e.span, {...e, eid: evId(x.id, i), cid: x.id});
  }));
  return [...m.values()];
}

// Removes invisible marks from a quotation: pdfium hyphen marks, soft hyphen, zero-width and control characters.
export function cleanSpan(s){
  return String(s || "").replace(/[￾­​-‍﻿\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, "").trim();
}
