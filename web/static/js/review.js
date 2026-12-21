// TTO review (PPT: "Review assessment results, verify supporting evidence, record an independent
// judgement, prepare the reviewed report"). Kept apart from the AI result: the gateway's job is never
// changed. Every change is saved to the TRLens server (PUT /api/cases/{id}/review) a moment later, and
// the reviewed report is then written again by reports.js.
import { S, active, canReview, render } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { IC } from "./icons.js";
import { evId } from "./job.js";
import { api } from "./api.js";
import { refreshNow } from "./queue.js";
import { saveReviewed, reportStatus } from "./reports.js";
import { renderBar } from "./tto.js";

const VERDICTS = ["confirmed", "insufficient", "mismatch"];
const CRIT_ST = ["met", "not met", "insufficient evidence"];
const drafts = new Map();        // case id -> {review, state, dirty, saving, err, base}

const empty = () => ({decision: null, trl: null, rationale: "", criteria: {}, evidence: {}});

export function draftOf(c){
  let d = drafts.get(c.id);
  if (!d || (!d.dirty && !d.saving && d.base !== c.updated)){
    d = {review: structuredClone(c.review ? {...empty(), ...c.review} : empty()), state: c.review_state || "none",
      dirty: false, saving: false, err: null, base: c.updated};
    delete d.review.saved_at;
    drafts.set(c.id, d);
  }
  return d;
}

// ---------------------------------------------------------------- controls inside the evidence list
export function verdictControls(c, eid){
  const d = draftOf(c), v = d.review.evidence[eid] || {}, off = d.state === "done" ? "disabled" : "";
  return `<div class="rv-ev" data-rv-eid="${esc(eid)}"><span class="tag tto">${t("tag.tto")}</span><span class="small">${t("rv.verify")}</span>
    ${VERDICTS.map(k => `<button type="button" class="rvb ${k}" data-rv="ev" data-eid="${esc(eid)}" data-v="${k}" aria-pressed="${v.verdict === k}" ${off}>${t("rv.v." + k)}</button>`).join("")}
    <input type="text" class="rv-note" data-rv="evnote" data-eid="${esc(eid)}" ${off} value="${esc(v.note || "")}" placeholder="${t("rv.notePh")}" aria-label="${t("rv.notePh")}"></div>`;
}
export function critControl(c, cr){
  const d = draftOf(c), v = d.review.criteria[cr.id] || {}, off = d.state === "done" ? "disabled" : "";
  return `<div class="rv-crit"><span class="tag tto">${t("tag.tto")}</span><label class="small">${t("rv.critJudge")}
    <select data-rv="crit" data-cid="${esc(cr.id)}" ${off}><option value="">${t("rv.cs.none")}</option>
      ${CRIT_ST.map(k => `<option value="${k}" ${v.status === k ? "selected" : ""}>${t("rv.cs." + k)}</option>`).join("")}</select></label>
    <input type="text" class="rv-note" data-rv="critnote" data-cid="${esc(cr.id)}" ${off} value="${esc(v.note || "")}" placeholder="${t("rv.notePh")}" aria-label="${t("rv.notePh")}"></div>`;
}

// ---------------------------------------------------------------- the review card
function evidenceCount(c){
  const all = c.result.criteria.flatMap(x => x.ev.map((_, i) => evId(x.id, i)));
  const ev = draftOf(c).review.evidence;
  return {all: all.length, done: all.filter(id => ev[id]?.verdict).length};
}

export function renderReview(){
  const el = $("review"), c = active();
  el.hidden = !canReview(c);
  if (el.hidden){ el.innerHTML = ""; return; }
  if (el.contains(document.activeElement) && document.activeElement.matches("textarea,input[type=text]")) return;
  const d = draftOf(c), r = d.review, cnt = evidenceCount(c), done = d.state === "done";
  const aiTrl = c.result.predicted_trl;
  const st = d.err ? `<span class="bad-ink">${esc(d.err)}</span>` : d.saving ? t("rv.saving") : d.dirty ? t("rv.unsaved")
    : c.review ? t("rv.saved", {t: (c.review.saved_at || "").slice(11, 16)}) : t("rv.notYet");
  el.innerHTML = `<div class="rv-head"><h3>${IC.shield} ${t("rv.title")}</h3><span class="tag tto">${t("tag.tto")}</span>
      <span class="chip ${done ? "good" : d.state === "in_progress" ? "warn" : ""}">${t("rv.state." + d.state)}</span></div>
    <p class="small muted">${t("rv.sub")}</p>
    <div class="rv-progress">${t("rv.progress", {d: cnt.done, n: cnt.all})}<div class="bar"><i style="width:${cnt.all ? Math.round(100 * cnt.done / cnt.all) : 0}%"></i></div></div>
    <fieldset class="rv-dec" ${done ? "disabled" : ""}><legend>${t("rv.decision")}</legend>
      <label><input type="radio" name="rvdec" value="agree" data-rv="dec" ${r.decision === "agree" ? "checked" : ""} ${aiTrl ? "" : "disabled"}>
        ${aiTrl ? t("rv.dec.agreeN", {n: aiTrl}) : t("rv.dec.agreeNone")}</label>
      <label><input type="radio" name="rvdec" value="different" data-rv="dec" ${r.decision === "different" ? "checked" : ""}> ${t("rv.dec.different")}
        <select data-rv="trl" aria-label="TRL" ${r.decision === "different" ? "" : "disabled"}><option value="">-</option>
          ${[1,2,3,4,5,6,7,8,9].map(n => `<option value="${n}" ${r.trl === n ? "selected" : ""}>TRL ${n}</option>`).join("")}</select></label>
      <label><input type="radio" name="rvdec" value="withhold" data-rv="dec" ${r.decision === "withhold" ? "checked" : ""}> ${t("rv.dec.withhold")}</label>
    </fieldset>
    <label class="field"><span>${t("rv.rationale")} *</span><textarea data-rv="why" rows="3" ${done ? "disabled" : ""} placeholder="${t("rv.rationalePh")}">${esc(r.rationale || "")}</textarea></label>
    <div class="rv-foot"><span class="small muted" id="rvStatus">${st}</span><span class="spacer"></span>
      ${done ? `<button type="button" class="btn sm" data-rv="reopen">${t("rv.reopen")}</button>`
        : `<button type="button" class="btn sm primary" data-rv="finish">${t("rv.finish")}</button>`}</div>
    <div class="small" id="rvReport">${reportStatus(c)}</div>`;
}

// ---------------------------------------------------------------- saving
const timers = new Map();
function changed(c, now = false){
  const d = draftOf(c);
  d.dirty = true; d.err = null;
  if (d.state === "none") d.state = "in_progress";
  clearTimeout(timers.get(c.id));
  timers.set(c.id, setTimeout(() => save(c.id), now ? 0 : 900));
  const s = $("rvStatus"); if (s) s.textContent = t("rv.unsaved");
  renderBar();          // the progress bar follows every verdict and judgement at once
}

async function save(caseId, final = false){
  const c = S.cases.find(x => x.id === caseId); if (!c) return;
  const d = draftOf(c);
  if (d.saving){ changed(c); return; }
  d.saving = true; d.dirty = false;
  const review = structuredClone(d.review);
  if (review.decision !== "different") review.trl = null;
  try {
    await api.saveReview(c.id, review, d.state);
    d.err = null;
  } catch (e){ d.err = t("rv.saveErr", {msg: e.message}); d.dirty = true; }
  d.saving = false;
  await refreshNow();
  render();
  const fresh = S.cases.find(x => x.id === caseId);
  if (fresh && !d.err) saveReviewed(fresh, final || d.state === "done");
}

export function init(){
  const onInput = e => {
    const el = e.target.closest("[data-rv]"); if (!el) return;
    const c = active(); if (!canReview(c)) return;
    const r = draftOf(c).review, k = el.dataset.rv;
    if (k === "evnote"){ (r.evidence[el.dataset.eid] ||= {verdict: null, note: ""}).note = el.value; changed(c); }
    else if (k === "critnote"){ (r.criteria[el.dataset.cid] ||= {status: null, note: ""}).note = el.value; changed(c); }
    else if (k === "why"){ r.rationale = el.value; changed(c); }
  };
  const onChange = e => {
    const el = e.target.closest("[data-rv]"); if (!el) return;
    const c = active(); if (!canReview(c)) return;
    const r = draftOf(c).review, k = el.dataset.rv;
    if (k === "crit"){ (r.criteria[el.dataset.cid] ||= {status: null, note: ""}).status = el.value || null; changed(c); render(); }
    else if (k === "dec"){ r.decision = el.value; if (el.value === "agree") r.trl = null; changed(c); renderReview(); }
    else if (k === "trl"){ r.trl = el.value ? +el.value : null; changed(c); }
  };
  const onClick = async e => {
    const el = e.target.closest("button[data-rv]"); if (!el) return;
    const c = active(); if (!canReview(c)) return;
    const d = draftOf(c), k = el.dataset.rv;
    if (k === "ev"){
      const cur = d.review.evidence[el.dataset.eid] ||= {verdict: null, note: ""};
      cur.verdict = cur.verdict === el.dataset.v ? null : el.dataset.v;
      el.parentElement.querySelectorAll("[data-v]").forEach(b => b.setAttribute("aria-pressed", b.dataset.v === cur.verdict));
      changed(c); renderReview();
    } else if (k === "finish"){
      const r = d.review;
      if (!r.decision || !r.rationale.trim() || (r.decision === "different" && !r.trl)){ d.err = t("rv.needDecision"); renderReview(); return; }
      d.state = "done"; clearTimeout(timers.get(c.id)); await save(c.id, true);
    } else if (k === "reopen"){
      d.state = "in_progress"; changed(c, true);
    }
  };
  for (const id of ["review", "evidence"]){
    $(id).addEventListener("input", onInput);
    $(id).addEventListener("change", onChange);
    $(id).addEventListener("click", onClick);
  }
}
