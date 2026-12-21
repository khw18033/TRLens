// Feedback mode: click = note on an element (target_type + target_id); drag on a PDF page = note on a
// region (bbox_norm [x, y, w, h], 0..1 of the page). The fields are listed in web/app/feedback.py.
// Notes are stored by the backend (/api/feedback), apart from the result and linked to it by
// assessment_id and result_hash. A new note is a draft in the browser until it is saved.
import { S, active, hasResult, docOf, render } from "./state.js";
import { $, esc, rid } from "./util.js";
import { t } from "./i18n.js";
import { critInfo } from "./checklist.js";
import { UI_VERSION } from "./config.js";
import { spansOnPage } from "./job.js";
import { SVGNS } from "./pdf/mockpage.js";
import { locate } from "./pages.js";
import { api } from "./api.js";

export const SCHEMA = ["feedback_id","assessment_id","result_hash","target_type","target_id","trl","criterion_id","evidence_id",
  "document_id","document_sha256","page","bbox_norm","note","category","selected_text","snapshot_path",
  "model_package_sha256","ui_version","created_at","updated_at","review_status","reviewed_at","reviewer_note"];
// What the screen sends with POST (14 fields); the backend fills the other 9.
const SENT = ["assessment_id","target_type","target_id","trl","criterion_id","evidence_id","document_id","page",
  "bbox_norm","note","category","selected_text","snapshot_path","ui_version"];
const CATS = ["evidence_mismatch","wrong_status","wrong_trl","missing_evidence","crop_location","clarification_request","other"];

/* Notes of each assessment: saved ones as the backend returned them, plus drafts (_draft) and saved
   notes with unsaved edits (_dirty). _err holds the last save error of a note. */
const byAid = new Map();          // assessment_id -> [note]
const loading = new Set();
function load(aid){
  if (!aid || byAid.has(aid) || loading.has(aid)) return;
  loading.add(aid);
  api.listFeedback(aid).then(list => { byAid.set(aid, list); }, err => { console.warn("GET /api/feedback failed", err); byAid.set(aid, []); })
    .finally(() => { loading.delete(aid); render(); if (S.panelOpen) renderPanel(); });
}
// Loaded again the next time it is needed, e.g. after a note was saved from another tab.
export function reload(aid){ byAid.delete(aid); load(aid); }

export function docNotes(c){
  if (!c || !c.assessment_id || !c.result || S.role !== "tto") return [];
  load(c.assessment_id);
  return byAid.get(c.assessment_id) || [];
}
export function savedCount(c){ return docNotes(c).filter(n => !n._draft).length; }
// Region notes of one page, numbered as their pins. mode: "all" | "saved" | "none".
export function regionNotes(c, doc, page, mode = "all"){
  if (mode === "none") return [];
  return docNotes(c).map((n, i) => ({...n, no: i + 1, draft: !!n._draft}))
    .filter(n => n.target_type === "pdf_region" && n.document_id === doc && n.page === page && !(mode === "saved" && n.draft));
}
// The backend computes it (SHA-256 of job.result as stored by the server); the screen never recomputes it.
export function resultHash(c){ return c.resultHash || null; }

const noteById = id => { for (const list of byAid.values()){ const n = list.find(x => x.feedback_id === id); if (n) return n; } return null; };
const listOf = n => byAid.get(n.assessment_id);
const errText = e => e?.code === "NETWORK" ? t("sys.downShort") : (e?.message || String(e));

// Draft -> POST; saved with edits -> PATCH (note and category only). The backend's note replaces ours.
async function saveNote(n){
  if (!n.note.trim()){ n._err = t("fb.needNote"); return false; }
  try {
    const saved = n._draft ? await api.createFeedback(Object.fromEntries(SENT.map(k => [k, n[k] ?? null])))
      : await api.updateFeedback(n.feedback_id, {note: n.note, category: n.category});
    const list = listOf(n), i = list.indexOf(n);
    if (i >= 0) list[i] = saved;
    return true;
  } catch (e){ n._err = t("fb.saveErr", {msg: errText(e)}); return false; }
}
async function deleteNote(n){
  const list = listOf(n);
  if (!n._draft){
    try { await api.deleteFeedback(n.feedback_id); }
    catch (e){ if (e?.status !== 404){ n._err = t("fb.saveErr", {msg: errText(e)}); return false; } }
  }
  list.splice(list.indexOf(n), 1);
  return true;
}
function refresh(){ render(); if (S.panelOpen) renderPanel(); }

// Used by the mock scenario "feedback" to seed example notes through the (mock) API.
export async function addNotes(list){
  for (const n of list) await api.createFeedback(Object.fromEntries(SENT.map(k => [k, n[k] ?? null])));
  for (const aid of new Set(list.map(n => n.assessment_id))) byAid.delete(aid);
}

function newNote(fields){
  const c = active(), now = new Date().toISOString();
  const n = Object.fromEntries(SCHEMA.map(k => [k, null]));
  const doc = fields.document_id ? docOf(c, fields.document_id) : null;
  Object.assign(n, {feedback_id: "draft-" + rid(), assessment_id: c.assessment_id, result_hash: resultHash(c),
    document_sha256: doc ? doc.sha256 : null, note: "", category: "evidence_mismatch", snapshot_path: null,
    model_package_sha256: c.result.service_version, ui_version: UI_VERSION, created_at: now, updated_at: now, review_status: "new"}, fields, {_draft: true});
  if (!byAid.has(c.assessment_id)) byAid.set(c.assessment_id, []);
  listOf(n).push(n); render(); openNote(n.feedback_id);
}
function noteFromEl(el){
  const ds = el.dataset, sel = String(getSelection() || "").trim();
  const text = (sel || el.innerText || "").replace(/\s+/g, " ").trim().slice(0, 280);
  newNote({target_type: ds.fbType, target_id: ds.fbId, trl: ds.fbTrl ? +ds.fbTrl : null, criterion_id: ds.fbCid || null,
    evidence_id: ds.fbEid || null, document_id: ds.fbDoc || null, page: ds.fbPage ? +ds.fbPage : null, selected_text: text || null});
}
export function targetLabel(n){
  switch (n.target_type){
    case "trl_result": return t("tgt.trl_result");
    case "level": return n.trl ? t("tgt.level", {n: n.trl}) : n.target_id;
    case "rationale": return t("tgt.rationale", {w: n.trl ? "TRL " + n.trl : n.criterion_id});
    case "criterion": return t("tgt.criterion", {id: n.criterion_id});
    case "evidence": return t("tgt.evidence", {id: n.evidence_id, p: n.page});
    case "pdf_region": return t("tgt.pdf_region", {d: n.document_id, p: n.page});
  }
  return n.target_type;
}

export function setFbMode(on){
  S.fbMode = on; document.body.classList.toggle("fb-mode", on); $("fbBar").hidden = !on;
  if (on) setPanel(true);
  render();
}
export function setPanel(on){ S.panelOpen = on; document.body.classList.toggle("panel-open", on); if (on) renderPanel(); }
// Leaving feedback mode without saving: drafts go, unsaved edits of saved notes are undone (reloaded).
export function dropDrafts(){
  for (const [aid, list] of byAid){
    if (list.some(n => n._dirty)) byAid.delete(aid);
    else byAid.set(aid, list.filter(n => !n._draft));
  }
}

export function applyPins(){
  document.querySelectorAll("main .fb-pin").forEach(p => p.remove());
  document.querySelectorAll("main .has-pin").forEach(p => p.classList.remove("has-pin"));
  docNotes(active()).forEach((n, i) => {
    if (n.target_type === "pdf_region") return;
    const el = document.querySelector(`main [data-fb-type="${n.target_type}"][data-fb-id="${CSS.escape(n.target_id)}"]`);
    if (!el) return;
    if (getComputedStyle(el).position === "static") el.style.position = "relative";
    el.classList.add("has-pin");
    el.insertAdjacentHTML("beforeend", `<button type="button" class="fb-pin fb-ui ${n._draft?"draft":""}" data-note="${n.feedback_id}" aria-label="${t("a.note", {n: i+1})}">${i+1}</button>`);
  });
  renderHowto();
  $("notesCnt").textContent = savedCount(active()); $("notesBtn").disabled = !(S.role === "tto" && active()?.result);
}
// TTO: a short guide to feedback above the review card, with the button that starts feedback mode
function renderHowto(){
  const el = $("fbHowto"); if (!el) return;
  const c = active(), on = S.role === "tto" && !!c?.result && !S.fbMode;
  el.hidden = !on;
  if (!on) return;
  const n = savedCount(c);
  el.innerHTML = `<div class="fh-head"><b>${t("fbh.title")}</b>${n ? `<span class="chip">${t("fbh.count", {n})}</span>` : ""}
      <button type="button" class="btn sm primary" data-fbh-start>${t("act.feedback")}</button></div>
    <ol class="fh-steps"><li>${t("fbh.s1", {b: t("act.feedback")})}</li><li>${t("fbh.s2")}</li>
      <li>${t("fbh.s3", {c: t("cat.clarification_request"), s: t("fb.save")})}</li><li>${t("fbh.s4", {d: t("fb.done")})}</li></ol>`;
}

export function renderPanel(){
  const list = docNotes(active());
  $("fbPanel").innerHTML = `<div class="fp-head"><h2>${t("fb.title", {n: list.length})}</h2>
      ${!S.fbMode && active()?.result ? `<button type="button" class="btn sm" data-fbstart>${t("fb.start")}</button>` : ""}
      <button type="button" class="iconbtn" data-close aria-label="${t("a.close")}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>
    <div class="fp-list">${list.length ? list.map((n, i) => `<div class="fnote ${n._draft?"draft":""}" data-id="${n.feedback_id}">
        <div class="fn-t"><span class="n">${i+1}</span>${esc(targetLabel(n))}</div>
        ${n.selected_text ? `<div class="fn-q">“${esc(n.selected_text)}”</div>` : ""}
        <textarea data-f="note" placeholder="${t("fb.placeholder")}" aria-label="${t("fb.placeholder")}">${esc(n.note)}</textarea>
        <div class="fn-row"><select data-f="category" aria-label="${t("rep.nt.cat")}">${CATS.map(k => `<option value="${k}" ${k===n.category?"selected":""}>${t("cat."+k)}</option>`).join("")}</select></div>
        <div class="fn-row"><span class="fn-st ${n._err ? "bad" : ""}">${esc(n._err || (n._draft ? t("fb.unsaved") : n._dirty ? t("fb.edited") : t("fb.saved", {t: hhmm(n.updated_at)})))}</span>
          <button type="button" class="linkbtn danger" data-del>${t("fb.delete")}</button>
          <button type="button" class="btn sm primary" data-save>${t("fb.save")}</button></div></div>`).join("")
      : `<div class="fp-empty">${t("fb.empty")}</div>`}</div>
    <div class="fp-foot"><div class="row"><button type="button" class="btn sm" data-exp="json">${t("fb.exportJ")}</button><button type="button" class="btn sm" data-exp="csv">${t("fb.exportC")}</button></div>${t("fb.foot")}</div>`;
}
const hhmm = iso => { const d = new Date(iso); return isNaN(d) ? "" : String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0"); };
export function openNote(id){
  if (!noteById(id)) return;
  setPanel(true);
  const card = document.querySelector(`.fnote[data-id="${id}"]`); if (!card) return;
  card.scrollIntoView({block: "nearest"}); card.classList.add("flash"); setTimeout(() => card.classList.remove("flash"), 900);
  card.querySelector("textarea").focus();
}
/* All saved notes, every assessment (for the developers who collect them). The backend gives the file
   (GET /api/feedback/export); the mock has no server, so the file is built here from its list. */
async function exportNotes(kind){
  const url = api.feedbackExportUrl(kind);
  if (url){ const a = document.createElement("a"); a.href = url; a.download = ""; a.click(); return; }
  const rows = (await api.listFeedback()).map(n => Object.fromEntries(SCHEMA.map(k => [k, n[k]])));
  let blob, name;
  if (kind === "json"){ blob = new Blob([JSON.stringify(rows, null, 2)], {type: "application/json"}); name = "TRLens_feedback.json"; }
  else {
    const cell = v => { const s = v == null ? "" : (Array.isArray(v) ? JSON.stringify(v) : String(v)); return /[",\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
    blob = new Blob(["\ufeff" + [SCHEMA.join(","), ...rows.map(r => SCHEMA.map(k => cell(r[k])).join(","))].join("\r\n") + "\r\n"], {type: "text/csv"}); name = "TRLens_feedback.csv";
  }
  const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function init(){
  $("actFeedback").onclick = () => { setFbMode(true); $("stepResult").scrollIntoView({behavior: "smooth"}); };
  $("notesBtn").onclick = () => setPanel(!S.panelOpen);
  $("fbHowto")?.addEventListener("click", e => { if (e.target.closest("[data-fbh-start]")) setFbMode(true); });
  // Done: save drafts with text and edited notes, drop empty drafts. Stays open if a save failed.
  $("fbDone").onclick = async () => {
    const c = active(), list = c ? docNotes(c) : [];
    for (const n of list.filter(x => x._draft && !x.note.trim())) list.splice(list.indexOf(n), 1);
    let ok = true;
    for (const n of list.filter(x => x._draft || x._dirty)) ok = (await saveNote(n)) && ok;
    if (ok){ setFbMode(false); setPanel(false); } else refresh();
  };
  $("fbExit").onclick = () => { dropDrafts(); setFbMode(false); setPanel(false); };

  const edit = e => {
    const k = e.target.closest(".fnote"), n = k && noteById(k.dataset.id); if (!n || !e.target.dataset.f) return;
    n[e.target.dataset.f] = e.target.value; n._err = null;
    if (!n._draft && !n._dirty){ n._dirty = true; k.querySelector(".fn-st").textContent = t("fb.edited"); }
  };
  $("fbPanel").addEventListener("input", edit);
  $("fbPanel").addEventListener("change", edit);
  $("fbPanel").addEventListener("click", e => {
    if (e.target.closest("[data-close]")){ setPanel(false); return; }
    if (e.target.closest("[data-fbstart]")){ setFbMode(true); return; }
    const ex = e.target.closest("[data-exp]"); if (ex){ exportNotes(ex.dataset.exp); return; }
    const k = e.target.closest(".fnote"); if (!k) return;
    const n = noteById(k.dataset.id); if (!n) return;
    if (e.target.closest("[data-save]")) saveNote(n).then(refresh);
    if (e.target.closest("[data-del]")) deleteNote(n).then(refresh);
  });

  // In feedback mode every click is captured: a pin opens its note, any other target gets a new note.
  let suppressClick = false;
  document.addEventListener("click", e => {
    const pin = e.target.closest("[data-note]");
    if (pin && !pin.closest("dialog")){ e.preventDefault(); e.stopPropagation(); openNote(pin.dataset.note); return; }
    if (!S.fbMode || e.target.closest(".fb-ui") || e.target.closest("dialog")) return;
    e.preventDefault(); e.stopPropagation();
    if (suppressClick){ suppressClick = false; return; }
    const el = e.target.closest("[data-fb-type]");
    if (el && active()?.result) noteFromEl(el);
  }, true);

  let drag = null;
  const toPage = (svg, e) => { const p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY; return p.matrixTransform(svg.getScreenCTM().inverse()); };
  document.addEventListener("pointerdown", e => {
    if (!S.fbMode || e.button !== 0 || e.target.closest("[data-note]")) return;
    const svg = e.target.closest("svg.pg"); if (!svg || svg.closest("dialog")) return;
    e.preventDefault();
    const p = toPage(svg, e), r = document.createElementNS(SVGNS, "rect");
    r.setAttribute("class", "fb-temp"); svg.appendChild(r);
    // page size in page coordinates: data-w / data-h of the page svg (mock: 612 x 792)
    drag = {svg, x0: p.x, y0: p.y, r, x: p.x, y: p.y, w: 0, h: 0, W: +svg.dataset.w, H: +svg.dataset.h};
    svg.setPointerCapture(e.pointerId);
  });
  document.addEventListener("pointermove", e => {
    if (!drag) return;
    const p = toPage(drag.svg, e);
    drag.x = Math.max(0, Math.min(p.x, drag.x0)); drag.y = Math.max(0, Math.min(p.y, drag.y0));
    drag.w = Math.min(drag.W, Math.max(p.x, drag.x0)) - drag.x; drag.h = Math.min(drag.H, Math.max(p.y, drag.y0)) - drag.y;
    Object.entries({x: drag.x, y: drag.y, width: drag.w, height: drag.h}).forEach(([k, v]) => drag.r.setAttribute(k, v));
  });
  document.addEventListener("pointerup", () => {
    if (!drag) return;
    const {svg, x, y, w, h, r, W, H} = drag; drag = null; r.remove();
    if (w < W / 75 || h < H / 100) return;            // a plain click: handled as an element click
    suppressClick = true;
    const doc = svg.dataset.doc, page = +svg.dataset.page;
    const hits = spansOnPage(active(), doc, page).filter(s => {
      const b = locate(active(), s).box; return b && x < b.x + b.w && x + w > b.x && y < b.y + b.h && y + h > b.y; });
    const R4 = v => Math.round(v * 10000) / 10000;
    newNote({target_type: "pdf_region", target_id: `${doc}-p${page}-${rid().slice(0, 4)}`, document_id: doc, page,
      bbox_norm: [R4(x/W), R4(y/H), R4(w/W), R4(h/H)],
      criterion_id: hits[0]?.cid || null, evidence_id: hits[0]?.eid || null,
      trl: hits[0] ? critInfo(hits[0].cid).lv : null, selected_text: hits.map(s => s.span).join(" … ").slice(0, 280) || null});
  });
}
