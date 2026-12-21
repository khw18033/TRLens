// Step 2, lower half: every criterion with its status, the AI rationale, the missing evidence, and each
// quotation with its document, 1-based page and crop. APCTT checklist: TRL 1-9 ladder plus quality
// criteria. Any other checklist (for example BENCH and SITE of the leak-sensor sample): a plain
// list of its criteria. For the TTO officer, each quotation and criterion carries the review controls.
import { S, active, hasResult, canReview } from "./state.js";
import { $, esc, firstSentence } from "./util.js";
import { t } from "./i18n.js";
import { critInfo } from "./checklist.js";
import { IC, SKEY, statusChip } from "./icons.js";
import { evId } from "./job.js";
import { applyPins } from "./feedback.js";
import { page, docLabel, locate } from "./pages.js";
import { openViewer } from "./viewer.js";
import { verdictControls, critControl, draftOf } from "./review.js";
import { aiTag } from "./result.js";
import { needHTML, nextStep } from "./need.js";

function evidenceBlock(c, cr, e, i, lvTrl){
  const eid = evId(cr.id, i);
  const fb = `data-fb-type="evidence" data-fb-id="${eid}" data-fb-cid="${esc(cr.id)}" data-fb-eid="${eid}" data-fb-trl="${lvTrl ?? ""}" data-fb-doc="${esc(e.document_id)}" data-fb-page="${e.page}"`;
  const loc = locate(c, e);
  const thumb = `<div class="thumb" data-open="${esc(cr.id)}" data-i="${i}" title="${t("ev.openPage")}">${page(c, e.document_id, e.page, {spans: [e]})}<div class="cap">${esc(e.document_id)} | ${t("pg.abbr", {p: e.page})}</div></div>`;
  let right;
  if (loc.unavailable) right = `<div class="nocrop">${IC.warn}<span>${t("ev.noPdf", {p: e.page})}</span></div>`;
  else if (!e.span) right = `<div class="nocrop">${IC.info}<span>${t("ev.nospan")}</span></div>`;
  else if (loc.pending) right = `<div class="nocrop info">${IC.info}<span>${t("ev.locating", {p: e.page})}</span></div>`;
  else if (!loc.found) right = `<div class="nocrop">${IC.warn}<span>${t("ev.nocrop", {p: e.page})}</span></div>`;
  else right = `<div class="crop" data-open="${esc(cr.id)}" data-i="${i}" ${fb}>${page(c, e.document_id, e.page, {spans: [e], crop: e.span})}<div class="cap">${t("ev.region", {p: e.page, r: String(i+1).padStart(2, "0")})} | ${t("ev.enlarge")}</div></div>`;
  return `<div class="evblock">
      <div class="src" style="margin-top:0">${t("ev.source", {doc: esc(docLabel(c, e.document_id)), p: e.page})}</div>
      ${e.span ? `<blockquote class="quote" ${fb}>${esc(e.span)}</blockquote>` : ""}
      <div class="evgrid">${thumb}${IC.arrow}${right}</div>
      ${canReview(c) ? verdictControls(c, eid) : ""}</div>`;
}

function body(c, cr, lvTrl){
  const info = critInfo(cr.id), st = cr.status;
  return `
      <h4>${lvTrl ? t("ev.details", {n: lvTrl}) : t("ev.qdetails", {id: cr.id})}</h4>
      <div class="lbl2">${t("ev.critIn")}</div>
      <div class="crit-chips"><span class="chip ${st}" data-fb-type="criterion" data-fb-id="${esc(cr.id)}" data-fb-cid="${esc(cr.id)}" data-fb-trl="${lvTrl ?? ""}" title="${esc(info.d)}">${IC[st]}${esc(cr.id)} | ${t(SKEY[st])}</span>
        <span class="small muted">${esc(info.d || info.name)}</span>${aiTag()}</div>
      ${cr.rationale ? `<div class="lbl2">${t("ev.rationale")} <span class="src-note">| ${t("ev.srcNote")}</span></div>
      <p class="rationale" data-fb-type="rationale" data-fb-id="${esc(cr.id)}-rationale" data-fb-cid="${esc(cr.id)}" data-fb-trl="${lvTrl ?? ""}">${esc(cr.rationale)}</p>` : ""}
      ${cr.missing ? `<div class="lbl2 miss">${t("ev.missingLbl")} <span class="src-note">| ${t("ev.srcNote")}</span></div>
      <p class="rationale missing-text" data-fb-type="rationale" data-fb-id="${esc(cr.id)}-missing" data-fb-cid="${esc(cr.id)}" data-fb-trl="${lvTrl ?? ""}">${esc(cr.missing)}</p>` : ""}
      ${st !== "met" ? needHTML(cr.id) : ""}
      ${cr.ev.map((e, i) => evidenceBlock(c, cr, e, i, lvTrl)).join("")}
      ${cr.ev.length ? `<div style="margin-top:12px"><button type="button" class="btn sm" data-open="${esc(cr.id)}" data-i="0">${t("ev.openPage")}</button></div>`
        : `<div class="missing">${IC.info}<span>${t("ev.none")}</span></div>`}
      ${canReview(c) ? critControl(c, cr) : ""}`;
}

function row(c, cr, key, num, label){
  const open = c.ui.open.has(key), st = cr ? cr.status : "notassessed";
  const lvTrl = typeof key === "number" ? key : null;
  const ts = cr && canReview(c) ? draftOf(c).review.criteria[cr.id]?.status : null;
  const rv = ts ? `<span class="tag tto">${t("tag.tto")}: ${t("rv.cs." + ts)}</span>` : "";
  return `<div class="lv ${st} ${open ? "open" : ""}">
    <div class="lvhead" role="button" tabindex="0" aria-expanded="${open}" data-toggle="${esc(String(key))}" data-fb-type="level" data-fb-id="${lvTrl ? "TRL" + lvTrl : esc(cr?.id || key)}" data-fb-trl="${lvTrl ?? ""}" data-fb-cid="${cr ? esc(cr.id) : ""}">
      <span class="lvno">${num}</span><span class="lvname">${esc(label)}</span>${statusChip(st)}${rv}
      <span class="lvsum">${cr ? esc(firstSentence(cr.why)) : ""}</span>${IC.plus}</div>
    <div class="lvbody">${cr ? body(c, cr, lvTrl) : `<p class="muted small">${t("ev.notInResult")}</p>`}</div></div>`;
}

const allKeys = c => c.result.official
  ? [1,2,3,4,5,6,7,8,9, ...c.result.criteria.filter(x => !critInfo(x.id).lv).map(x => x.id)]
  : c.result.criteria.map(x => x.id);

// The rows of the evidence list in screen order, for the contents (nav.js): key, short label, status.
export function levelItems(c){
  if (!hasResult(c)) return [];
  const r = c.result;
  if (!r.official) return r.criteria.map(x => ({key: x.id, short: x.id, label: x.id, st: x.status}));
  const byLv = {};
  r.criteria.forEach(x => { const lv = critInfo(x.id).lv; if (lv) byLv[lv] = x; });
  return [
    ...[1,2,3,4,5,6,7,8,9].map(n => ({key: n, short: String(n), label: "TRL " + n, st: byLv[n] ? byLv[n].status : "notassessed"})),
    ...r.criteria.filter(x => !critInfo(x.id).lv).map(x => ({key: x.id, short: x.id.replace("APCTT-", ""), label: x.id.replace("APCTT-", "") + " | " + critInfo(x.id).name, st: x.status, quality: true})),
  ];
}

// Open one row (if folded) and bring it into view: the evidence-gap links and the contents use this.
export function openLevel(key, block = "center"){
  const c = active(); if (!hasResult(c)) return;
  c.ui.open.add(key); renderEvidence(); applyPins();
  document.querySelector(`[data-toggle="${CSS.escape(String(key))}"]`)?.scrollIntoView({behavior: "smooth", block});
}

// the next level and the documents that would show it (TRLens guidance, need.js)
function nextHTML(r){
  const k = nextStep(r);
  return k ? `<div class="need-next"><b>${t("need.next", {n: k.n})}</b> ${esc(k.doc)}
    <button type="button" class="linkbtn" data-goto="${esc(k.id)}">${t("need.go", {n: k.n})}</button> <span class="src-note">${t("need.src")}</span></div>` : "";
}
export function renderEvidence(){
  const el = $("evidence"), c = active();
  if (!hasResult(c)){ el.innerHTML = ""; return; }
  const r = c.result, list = r.criteria;
  const allOpen = c.ui.open.size >= allKeys(c).length;
  const tools = `<div class="ev-tools">${statusChip("met")}${statusChip("notmet")}${statusChip("insuff")}${statusChip("notassessed")}<span class="spacer"></span>
      <button type="button" class="btn sm" id="toggleAll">${allOpen ? t("ev.collapse") : t("ev.expand")}</button></div>`;
  const gaps = list.filter(x => x.missing || x.status !== "met");
  const gapBox = gaps.length ? `<div class="gaps"><b>${t("gap.title")}</b> ${aiTag()}<ul>${gaps.map(x =>
      `<li><button type="button" class="linkbtn" data-goto="${esc(x.id)}">${esc(critInfo(x.id).lv ? "TRL " + critInfo(x.id).lv : x.id)}</button> | ${t(SKEY[x.status])}${x.missing ? ": " + esc(x.missing) : ""}</li>`).join("")}</ul>${nextHTML(r)}</div>` : "";
  if (!r.official){
    el.innerHTML = `${gapBox}${tools}<div class="group-h">${t("ev.criteria", {v: r.checklist_version || "-"})}</div>
      ${list.map(x => row(c, x, x.id, "C", x.id)).join("")}`;
    return;
  }
  const byLv = {};
  list.forEach(x => { const lv = critInfo(x.id).lv; if (lv) byLv[lv] = x; });
  const quality = list.filter(x => !critInfo(x.id).lv);
  el.innerHTML = `${gapBox}${tools}
    <div class="group-h">${t("ev.levels")}</div>
    ${[1,2,3,4,5,6,7,8,9].map(n => row(c, byLv[n], n, n, "TRL " + n)).join("")}
    ${quality.length ? `<div class="group-h">${t("ev.quality")}</div>${quality.map(x => row(c, x, x.id, "Q", x.id.replace("APCTT-", ""))).join("")}` : ""}`;
}

export function init(){
  $("evidence").addEventListener("click", e => {
    if (S.fbMode) return;
    const c = active(); if (!c) return;
    if (e.target.closest("[data-rv]")) return;                 // review controls (review.js)
    if (e.target.closest("#toggleAll")){
      const keys = allKeys(c);
      c.ui.open = c.ui.open.size >= keys.length ? new Set() : new Set(keys); renderEvidence(); applyPins(); return;
    }
    const go = e.target.closest("[data-goto]");
    if (go){
      const id = go.dataset.goto, lv = critInfo(id).lv;
      openLevel(c.result.official && lv ? lv : id);
      return;
    }
    const op = e.target.closest("[data-open]"); if (op){ openViewer(op.dataset.open, +op.dataset.i); return; }
    const tg = e.target.closest("[data-toggle]");
    if (tg){
      const k = /^\d+$/.test(tg.dataset.toggle) ? +tg.dataset.toggle : tg.dataset.toggle;
      c.ui.open.has(k) ? c.ui.open.delete(k) : c.ui.open.add(k); renderEvidence(); applyPins();
    }
  });
}
