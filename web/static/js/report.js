// Report content, shown in the evidence viewer, printed with "Print PDF", and saved automatically as
// HTML by reports.js. Two kinds (PPT p.11/14): the self-assessment report (the AI result: status, TRL
// where available, criterion findings, evidence with document and page, missing evidence) and the
// reviewed report (the same, plus the TTO's verification and judgement in a separate section).
// The AI result is the gateway's, unchanged; the TTO's input is always labelled and kept apart.
import { S, active, isFinal } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { critInfo, levelName } from "./checklist.js";
import { SKEY, statusChip } from "./icons.js";
import { docNotes, targetLabel } from "./feedback.js";
import { page, locate } from "./pages.js";
import { drawAllAsImages } from "./pdf/render.js";
import { evId } from "./job.js";
import { draftOf } from "./review.js";
import { hasNeed, nextStep } from "./need.js";

function reportNotes(c){ return S.includeNotes ? docNotes(c).map((n, i) => ({...n, no: i + 1})).filter(n => !n._draft) : []; }
function noteCallout(n){
  const tag = n.page ? "button" : "div";
  return `<${tag} ${n.page ? `type="button" data-rnote-doc="${esc(n.document_id)}" data-rnote-page="${n.page}"` : ""} class="rnote"><span class="n">${n.no}</span><span>
    <span class="k">${t("rep.noteK", {c: t("cat." + n.category)})} | ${esc(targetLabel(n))}</span>${esc(n.note)}
    ${n.selected_text && n.target_type === "pdf_region" ? `<span class="q">“${esc(n.selected_text.slice(0, 140))}${n.selected_text.length > 140 ? "…" : ""}”</span>` : ""}</span></${tag}>`;
}
const notesFor = (list, cr) => list.filter(n => n.target_type !== "trl_result" && (n.criterion_id === cr.id || (n.target_type === "level" && critInfo(cr.id).lv && n.trl === critInfo(cr.id).lv)));
const VERD = {confirmed: "good", insufficient: "warn", mismatch: "bad"};

function statusBlock(c){
  const r = c.result;
  if (r.status === "completed"){
    const n = r.predicted_trl;
    return `<div class="summary"><div class="n">${n ?? "-"}</div><div><b>TRL ${n ?? "-"}${n && r.official ? " | " + esc(levelName(n)) : ""}</b> <span class="tag ai">${t("tag.ai")}</span>
      <div class="small muted">${r.range ? t("res.range", {a: r.range[0], b: r.range[1]}) + " | " : ""}${r.confidence != null ? t("res.confidence", {p: Math.round(r.confidence * 100)}) + " | " : ""}${t("res.review")}</div>
      ${r.trl_rationale ? `<div class="small" style="margin-top:4px"><b>${t("ev.rationale")}:</b> ${esc(r.trl_rationale)}</div>` : ""}</div></div>`;
  }
  if (r.status === "abstained") return `<div class="summary"><div class="n">-</div><div><b>${t("res.nd")}</b> <span class="tag ai">${t("tag.ai")}</span>
      <div class="small">${t("res.why")}: ${esc(t("abs." + r.abstention_reason))} <span class="mono">(abstention_reason: ${esc(r.abstention_reason || "-")})</span></div></div></div>`;
  if (r.status === "failed") return `<div class="summary bad"><div class="n">-</div><div><b>${t("res.failed")}</b>
      <div class="small">${t("res.failedNoTrl")} <span class="mono">error_code: ${esc(r.error_code || "-")}</span></div></div></div>`;
  const g = r.gatewayError || {};
  return `<div class="summary bad"><div class="n">-</div><div><b>${t("res.gwError")}</b>
      <div class="small"><span class="mono">error.code: ${esc(g.code)} | retryable: ${g.retryable ? "true" : "false"}</span><br>${esc(g.message || "")}</div></div></div>`;
}

/* AI result and TTO judgement side by side (reviewed report, once the TTO has decided). The same numbers
   are in the JSON report (tto_review.comparison, app/reports.py). */
export function comparison(c){
  const r = draftOf(c).review, res = c.result;
  if (!r.decision) return null;
  const aiTrl = res.status === "completed" ? res.predicted_trl : null;
  const ttoTrl = r.decision === "different" ? r.trl : r.decision === "agree" ? aiTrl : null;
  const ev = res.criteria.flatMap(x => x.ev.map((_, i) => r.evidence[evId(x.id, i)]?.verdict || null));
  const count = k => ev.filter(v => v === k).length;
  const differ = Object.entries(r.criteria).filter(([id, v]) => v?.status && v.status !== res.criteria.find(x => x.id === id)?.rawStatus)
    .map(([id, v]) => ({id, ai: res.criteria.find(x => x.id === id), tto: v.status, note: v.note || ""}));
  return {aiTrl, ttoTrl, decision: r.decision, trlDiffers: r.decision === "different" || (r.decision === "withhold" && aiTrl != null),
    evTotal: ev.length, evDone: ev.filter(Boolean).length, confirmed: count("confirmed"), insufficient: count("insufficient"), mismatch: count("mismatch"),
    critTotal: res.criteria.length, critJudged: Object.values(r.criteria).filter(v => v?.status).length, differ};
}

function comparisonSection(c){
  const k = comparison(c);
  if (!k) return "";
  const trlCell = n => n != null ? `TRL ${n}` : "-";
  const tto = k.decision === "withhold" ? t("rv.dec.withhold") : trlCell(k.ttoTrl);
  return `<section class="cmp-sec"><h2>${t("cmp.title")} <span class="tag ai">${t("tag.ai")}</span> <span class="tag tto">${t("tag.tto")}</span></h2>
    <p class="rep-disclaimer">${t("cmp.sub")}</p>
    <table class="nt cmp"><thead><tr><th></th><th>${t("cmp.ai")}</th><th>${t("cmp.tto")}</th><th>${t("cmp.result")}</th></tr></thead><tbody>
      <tr><td><b>TRL</b></td><td>${resStatus(c, k)}</td><td><b>${esc(tto)}</b></td><td>${k.trlDiffers ? `<span class="chip bad">${t("cmp.differs")}</span>` : `<span class="chip good">${t("cmp.same")}</span>`}</td></tr>
      <tr><td><b>${t("cmp.evidence")}</b></td><td>${t("cmp.cited", {n: k.evTotal})}</td><td>${t("cmp.verified", {d: k.evDone, n: k.evTotal})}</td>
        <td><span class="chip good">${t("rv.v.confirmed")} ${k.confirmed}</span> <span class="chip warn">${t("rv.v.insufficient")} ${k.insufficient}</span> <span class="chip bad">${t("rv.v.mismatch")} ${k.mismatch}</span></td></tr>
      <tr><td><b>${t("cmp.criteria")}</b></td><td>${t("cmp.critN", {n: k.critTotal})}</td><td>${t("cmp.judged", {d: k.critJudged, n: k.critTotal})}</td>
        <td>${k.differ.length ? `<span class="chip bad">${t("cmp.critDiffer", {n: k.differ.length})}</span>` : `<span class="chip good">${t("cmp.critNone")}</span>`}</td></tr>
    </tbody></table>
    ${k.differ.length ? `<table class="nt"><thead><tr><th>${t("rep.col.criterion")}</th><th>${t("rep.col.ai")}</th><th>${t("rep.col.tto")}</th><th>${t("rep.nt.note")}</th></tr></thead><tbody>
      ${k.differ.map(d => `<tr><td>${esc(d.id)}</td><td>${d.ai ? t(SKEY[d.ai.status]) : "-"}</td><td><b>${t("rv.cs." + d.tto)}</b></td><td>${esc(d.note)}</td></tr>`).join("")}</tbody></table>` : ""}
  </section>`;
}
const resStatus = (c, k) => k.aiTrl != null ? `TRL ${k.aiTrl}` : c.result.status === "abstained" ? t("res.nd") : t("res.failed");

function ttoSection(c){
  const d = draftOf(c), r = d.review;
  const dec = !r.decision ? t("rv.dec.none") : r.decision === "different" ? t("rv.dec.differentN", {n: r.trl}) : r.decision === "agree" ? t("rv.dec.agreeN", {n: c.result.predicted_trl}) : t("rv.dec.withhold");
  const evRows = c.result.criteria.flatMap(x => x.ev.map((e, i) => ({x, e, id: evId(x.id, i), v: r.evidence[evId(x.id, i)]}))).filter(o => o.v?.verdict || o.v?.note);
  const crRows = Object.entries(r.criteria).filter(([, v]) => v?.status || v?.note);
  return `<section class="tto-sec"><h2>${t("rep.ttoTitle")} <span class="tag tto">${t("tag.tto")}</span></h2>
    <p class="rep-disclaimer">${t("rep.ttoSub")}</p>
    <div class="rep-meta"><b>${t("rv.state")}</b><span>${t("rv.state." + d.state)}${c.reviewed_at ? " | " + esc(c.reviewed_at.replace("T", " ").replace("Z", " UTC")) : ""}</span>
      <b>${t("rv.decision")}</b><span><b>${esc(dec)}</b></span>
      <b>${t("rv.rationale")}</b><span>${esc(r.rationale || "-")}</span></div>
    <h3>${t("rep.ttoEvidence")}</h3>${evRows.length ? `<table class="nt"><thead><tr><th>${t("rep.col.criterion")}</th><th>${t("rep.col.source")}</th><th>${t("rep.col.verdict")}</th><th>${t("rep.nt.note")}</th></tr></thead><tbody>
      ${evRows.map(o => `<tr><td>${esc(o.x.id)}</td><td>${esc(o.e.document_id)} ${t("pg.abbr", {p: o.e.page})}</td><td>${o.v.verdict ? `<span class="chip ${VERD[o.v.verdict]}">${t("rv.v." + o.v.verdict)}</span>` : "-"}</td><td>${esc(o.v.note || "")}</td></tr>`).join("")}</tbody></table>`
      : `<p class="small muted">${t("rep.ttoNoChecks")}</p>`}
    ${crRows.length ? `<h3>${t("rep.ttoCriteria")}</h3><table class="nt"><thead><tr><th>${t("rep.col.criterion")}</th><th>${t("rep.col.ai")}</th><th>${t("rep.col.tto")}</th><th>${t("rep.nt.note")}</th></tr></thead><tbody>
      ${crRows.map(([id, v]) => { const ai = c.result.criteria.find(x => x.id === id); return `<tr><td>${esc(id)}</td><td>${ai ? t(SKEY[ai.status]) : "-"}</td><td>${v.status ? t("rv.cs." + v.status) : "-"}</td><td>${esc(v.note || "")}</td></tr>`; }).join("")}</tbody></table>` : ""}
  </section>`;
}

/* sel: the evidence selected in the viewer ({c, i}) or null. kind: "self" | "reviewed" | null (viewer:
   reviewed for the TTO, self otherwise). */
export function reportHTML(c, forPrint, sel = null, kind = null){
  kind ||= S.role === "tto" && c.review ? "reviewed" : "self";
  const r = c.result, now = new Date().toISOString().slice(0, 16).replace("T", " ") + " UTC";
  const rn = kind === "reviewed" ? reportNotes(c) : [], regions = kind === "reviewed" && S.includeNotes ? "saved" : "none";
  const placed = new Set();
  const take = arr => arr.map(n => { placed.add(n.feedback_id); return noteCallout(n); }).join("");
  const sorted = [...r.criteria].sort((a, b) => (critInfo(a.id).lv ?? 10) - (critInfo(b.id).lv ?? 10));
  const gaps = sorted.filter(x => x.status !== "met" || x.missing);
  const unlocated = sorted.flatMap(x => x.ev.filter(e => { const l = locate(c, e); return e.span && !l.found && !l.pending && !l.unavailable; })
    .map(e => `<li>${esc(x.id)} | ${esc(e.document_id)} ${t("pg.abbr", {p: e.page})}: ${t("ev.nocrop", {p: e.page})}</li>`));
  const label = c.sample ? `<div class="rep-label sample">${t("tag.sample")} | ${esc(t("smp.banner", {name: c.sample}))}</div>`
    : `<div class="rep-label live">${t("rep.live")}</div>`;
  return `${label}<h1>${forPrint ? t(kind === "reviewed" ? "rep.titleReviewed" : "rep.titleSelf") : t("v.title")}</h1>
    <div class="rep-meta">
      <b>${t("rep.case")}</b><span>${esc(c.title)}${r.case_id ? " | " + esc(r.case_id) : ""} | job <span class="mono">${esc(r.job_id || "-")}</span></span>
      <b>${t("rep.docs")}</b><span>${c.docs.map(d => `${esc(d.document_id)} | ${esc(d.title || d.name)}${d.pages ? " (" + t("q.pages", {p: d.pages}) + ")" : ""}${d.sha256 ? ` <span class="mono">${esc(d.sha256.slice(0, 12))}…</span>` : ""}`).join("<br>")}</span>
      ${r.target ? `<b>${t("rep.target")}</b><span>${esc(r.target.description)} | ${t("tt." + r.target.type)} | <span class="mono">${esc(r.target.target_id)}</span></span>` : ""}
      <b>${t("rep.source")}</b><span>${t("rep.sourceV", {s: esc(r.service_version || "-"), sc: esc(r.schema_version || "-"), cl: esc(r.checklist_version || "-")})}</span>
      <b>${t("rep.uploaded")}</b><span>${c.sample ? t("by.sample") : (c.owner_name ? esc(c.owner_name) + " | " : "") + t("by." + c.uploaded_by)} | ${esc((c.created || "").replace("T", " ").replace("Z", " UTC"))}</span>
      <b>${t("rep.date")}</b><span>${now}</span></div>
    ${kind === "reviewed" ? comparisonSection(c) : ""}
    <h2>${t("rep.aiTitle")} <span class="tag ai">${t("tag.ai")}</span></h2>
    ${statusBlock(c)}${take(rn.filter(x => x.target_type === "trl_result"))}
    ${sorted.length ? `<h3>${t("rep.levels")}</h3>` : ""}
    ${sorted.map(x => { const info = critInfo(x.id); const evs = x.ev.map((e, i) => `<div class="rep-ev"><button type="button" class="ev-link ${sel && sel.c === x.id && sel.i === i ? "on" : ""}" data-c="${esc(x.id)}" data-i="${i}">
        <span class="pgb">${esc(e.document_id)} ${t("pg.abbr", {p: e.page})}</span>${e.span ? `<q>${esc(e.span)}</q>` : `<span class="nospan">${t("ev.nospan")}</span>`}</button>
        ${forPrint && e.span && locate(c, e).found ? `<div class="crop-print">${page(c, e.document_id, e.page, {spans: [e], crop: e.span, regions})}</div>` : ""}</div>`);
      return `<div class="rep-item"><div class="rep-keep"><div class="hd"><span class="lvname">${info.lv ? "TRL " + info.lv : "C"}</span><b>${esc(x.id)} | ${esc(info.name)}</b>${statusChip(x.status)}</div>
      ${x.rationale ? `<p><b>${t("ev.rationale")}:</b> ${esc(x.rationale)}</p>` : ""}
      ${x.missing ? `<p class="miss"><b>${t("ev.missingLbl")}:</b> ${esc(x.missing)}</p>` : ""}${evs[0] || ""}</div>${evs.slice(1).join("")}
      ${!x.ev.length ? `<p class="small muted">${t("ev.none")}</p>` : ""}
      ${take(notesFor(rn, x).filter(m => !placed.has(m.feedback_id)))}</div>`; }).join("")}
    ${isFinal(c) && sorted.length ? `<h3>${t("rep.warn")}</h3>${gaps.length || unlocated.length ? `<ul class="warnlist">${gaps.map(x => `<li><b>${esc(critInfo(x.id).lv ? "TRL " + critInfo(x.id).lv : x.id)}</b> | ${t(SKEY[x.status])}${x.missing ? ": " + esc(x.missing) : ""}${x.status !== "met" && hasNeed(x.id) ? `<br><span class="small">${t("need.title")} (${t("need.src")}): ${esc(t("need." + x.id))}</span>` : ""}</li>`).join("")}${unlocated.join("")}</ul>${(k => k ? `<p class="need-next"><b>${t("need.next", {n: k.n})}</b> ${esc(k.doc)} <span class="small">(${t("need.src")})</span></p>` : "")(nextStep(c.result))}` : `<p class="small">${t("rep.nowarn")}</p>`}` : ""}
    ${kind === "reviewed" ? ttoSection(c) : ""}
    ${kind === "reviewed" && S.includeNotes ? `<h3>${t("rep.notes")} <span class="tag tto">${t("tag.tto")}</span></h3><p class="rep-disclaimer">${t("rep.notesSub")}</p>
      ${take(rn.filter(m => !placed.has(m.feedback_id)))}
      ${rn.length ? `<table class="nt"><thead><tr><th>${t("rep.nt.no")}</th><th>${t("rep.nt.target")}</th><th>${t("rep.nt.cat")}</th><th>${t("rep.nt.note")}</th><th>${t("rep.nt.time")}</th></tr></thead><tbody>
        ${rn.map(m => `<tr><td class="n">${m.no}</td><td>${esc(targetLabel(m))}</td><td>${t("cat." + m.category)}</td><td>${esc(m.note)}</td><td class="mono">${m.updated_at.slice(0, 16).replace("T", " ")} UTC</td></tr>`).join("")}</tbody></table>`
        : `<p class="small muted">${t("rep.notesNone")}</p>`}` : ""}
    <p class="rep-foot">${c.sample ? t("tag.sample") + " | " : ""}TRLens | Independent project, not an official APCTT or UN service</p>`;
}

// Quotations still being looked for in the PDFs: the report waits for them (at most `ms`).
export async function locatesSettled(c, ms = 20000){
  const t0 = Date.now();
  while (c.result.criteria.some(x => x.ev.some(e => locate(c, e).pending))){
    if (Date.now() - t0 > ms) return false;
    await new Promise(r => setTimeout(r, 200));
  }
  return true;
}

/* Print PDF: laid out for A4 and printed with "Save as PDF" (no library). Crops of real PDF pages are
   drawn first as images, then the print dialog opens. */
let preparing = false;
export async function printReport(){
  const c = active(); if (!c?.result || preparing) return;
  preparing = true; setBusy(true);
  try {
    await locatesSettled(c);
    $("printRoot").innerHTML = `<div class="rep">${reportHTML(c, true)}</div>`;
    await drawAllAsImages($("printRoot"));
    const old = document.title; document.title = `TRLens_${c.result.case_id || c.id}_${c.sample ? "SAMPLE_" : ""}report`;
    window.print(); document.title = old;
  } finally { preparing = false; setBusy(false); }
}
function setBusy(on){
  for (const id of ["actDownload", "vDownload"]){
    const b = $(id), lb = b?.querySelector("[data-i18n]"); if (!b) continue;
    b.disabled = on; b.setAttribute("aria-busy", on);
    lb.textContent = on ? t("rep.preparing") : t(lb.dataset.i18n);
  }
}

export function init(){ $("vDownload").onclick = printReport; $("actDownload").onclick = printReport; }
