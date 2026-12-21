// TTO conveniences around the review (review.js):
//  - a progress bar under the top bar while an assessment is reviewed: evidence verified, criteria judged,
//    the decision, and buttons to the next evidence not yet verified (key N) and to the judgement;
//  - a summary of each PDF: what it is (name, pages, size, hash), where the assessment cites it (pages,
//    criteria; a click opens the cited page) and the report's own abstract, read from the PDF text (not AI).
import { S, active, canReview, hasResult } from "./state.js";
import { $, esc, fmtSize } from "./util.js";
import { t } from "./i18n.js";
import { IC } from "./icons.js";
import { critInfo } from "./checklist.js";
import { evId } from "./job.js";
import { draftOf } from "./review.js";
import { openLevel } from "./evidence.js";
import { openViewer } from "./viewer.js";
import { aiTag } from "./result.js";
import { pdfUrl, pageCount } from "./pages.js";
import { pageString } from "./pdf/locate.js";

const shown = c => S.role === "tto" && canReview(c) && hasResult(c);

// Every quotation in screen order (TRL 1-9, then the quality criteria; any other checklist as given).
function evidenceOrder(c){
  const list = c.result.criteria;
  const ordered = c.result.official ? [...list].sort((a, b) => (critInfo(a.id).lv ?? 10) - (critInfo(b.id).lv ?? 10)) : list;
  return ordered.flatMap(x => x.ev.map((e, i) => ({x, e, i, eid: evId(x.id, i)})));
}

export function progress(c){
  const d = draftOf(c), r = d.review, evs = evidenceOrder(c);
  const done = evs.filter(o => r.evidence[o.eid]?.verdict).length;
  const judged = c.result.criteria.filter(x => r.criteria[x.id]?.status).length;
  const crit = c.result.criteria.length;
  const steps = evs.length + crit + 1, got = done + judged + (r.decision ? 1 : 0);
  return {evs, done, total: evs.length, judged, crit, decision: r.decision, trl: r.trl, state: d.state, pct: Math.round(100 * got / steps)};
}

// ---------------------------------------------------------------- progress bar
export function renderBar(){
  const el = $("ttoBar"), c = active();
  const show = shown(c) && !S.fbMode;
  el.hidden = !show;
  document.body.classList.toggle("tto-bar", show);
  if (!show){ el.innerHTML = ""; return; }
  const p = progress(c);
  const dec = !p.decision ? t("tb.noDecision") : p.decision === "different" ? t("rv.dec.differentN", {n: p.trl ?? "-"})
    : p.decision === "agree" ? t("rv.dec.agreeN", {n: c.result.predicted_trl ?? "-"}) : t("rv.dec.withhold");
  el.innerHTML = `<div class="in">
    <b class="tb-h">${IC.shield}<span>${t("tb.title")}</span></b>
    <span class="tb-case" title="${esc(c.title)}">${esc(c.title)}</span>
    <span class="tb-m tb-ev"><span>${t("tb.evidence", {d: p.done, n: p.total})}</span><span class="bar" aria-hidden="true"><i style="width:${p.total ? Math.round(100 * p.done / p.total) : 100}%"></i></span></span>
    <span class="tb-m">${t("tb.criteria", {d: p.judged, n: p.crit})}</span>
    <span class="tb-m">${t("tb.decision")}: <b>${esc(dec)}</b></span>
    <span class="chip ${p.state === "done" ? "good" : p.state === "in_progress" ? "warn" : ""}">${t("rv.state." + p.state)} | ${p.pct}%</span>
    <span class="spacer"></span>
    <button type="button" class="btn sm primary" id="tbNext" title="${esc(t("tb.nextKey"))}" ${p.done >= p.total || p.state === "done" ? "disabled" : ""}>${t("tb.next")}</button>
    <button type="button" class="btn sm" id="tbJudge">${t("tb.judge")}</button></div>`;
}

function nextUnverified(){
  const c = active(); if (!shown(c) || draftOf(c).state === "done") return;
  const r = draftOf(c).review, o = progress(c).evs.find(x => !r.evidence[x.eid]?.verdict);
  if (!o) return;
  const lv = critInfo(o.x.id).lv;
  openLevel(c.result.official && lv ? lv : o.x.id, "start");
  requestAnimationFrame(() => {
    const ctl = document.querySelector(`[data-rv-eid="${CSS.escape(o.eid)}"]`), blk = ctl?.closest(".evblock");
    if (!blk) return;
    blk.scrollIntoView({behavior: "smooth", block: "center"});
    blk.classList.add("flash"); setTimeout(() => blk.classList.remove("flash"), 1600);
    ctl.querySelector("button")?.focus({preventScroll: true});
  });
}

// ---------------------------------------------------------------- document summary
const sums = new Map();          // "case|P1" -> {state: pending | done | none, text, page}
let sumOpen = true;

/* The report's abstract (or executive summary / summary) from the PDF text of its first pages: the text
   after a line that starts with that heading, skipping table-of-contents lines (dot leaders). */
export function findAbstract(txt){
  const re = /(^|\n)[ \t]*(abstract|executive summary|summary)\b[ \t]*[:.—–-]?/gi;
  let m;
  while ((m = re.exec(txt))){
    let rest = txt.slice(m.index + m[0].length);
    if (/\.{4,}|(\. ){4,}|…{2,}/.test(rest.slice(0, 300))) continue;
    rest = rest.replace(/[-‐]\n/g, "").replace(/\s+/g, " ").trim();
    if (rest.length < 160) continue;
    let cut = rest.slice(0, 700);
    const end = cut.lastIndexOf(". ");
    cut = end > 200 ? cut.slice(0, end + 1) : cut + "…";
    return cut;
  }
  return null;
}

// Topic words: the most frequent content words of the first pages (read from the PDF, no AI).
const STOPW = new Set(("the of and to in is for with on that by are as be this from at an or was were which it not have has their its "
  + "these those such than then there also into used using use can may will would could should other more most some any each "
  + "between within about over under after before during through where when what while been being both only well very "
  + "report page figure table data results study section chapter appendix fig version vol pp new one two three per").split(" "));
export function keywords(txt, n = 8){
  const f = new Map();
  for (const w of (txt.toLowerCase().match(/[a-z][a-z-]{3,}/g) || [])){ if (!STOPW.has(w)) f.set(w, (f.get(w) || 0) + 1); }
  return [...f.entries()].filter(([, k]) => k >= 3).sort((a, b) => b[1] - a[1]).slice(0, n).map(([w]) => w);
}
// The first real paragraph of a page (not a title, a table-of-contents line or a header), cut at a sentence end.
export function firstParagraph(txt){
  const paras = txt.replace(/-\n/g, "").split(/\n\s*\n|\n(?=[A-Z][^\n]{0,60}\n)/).map(x => x.replace(/\s*\n\s*/g, " ").trim());
  for (const p of paras){
    if (p.length < 200 || /\.{4,}|…{2,}/.test(p) || (p.match(/[.!?](\s|$)/g) || []).length < 2) continue;
    if (p.length <= 600) return p;
    const cut = p.slice(0, 600), i = cut.lastIndexOf(". ");
    return (i > 200 ? cut.slice(0, i + 1) : cut) + (i > 200 ? "" : "…");
  }
  return null;
}

function abstractOf(c, d){
  const k = c.id + "|" + d.local_id;
  if (sums.has(k)) return sums.get(k);
  const s = {state: "pending"};
  sums.set(k, s);
  (async () => {
    const url = d.available === false ? null : pdfUrl(c, d.document_id);
    if (url){
      const n = Math.min(10, d.pages || 10);
      let all = "";
      for (let p = 1; p <= n; p++){
        const pg = await pageString(url, c.id, d.local_id, p);
        all += "\n" + pg;
        if (s.state === "pending"){ const text = findAbstract(pg); if (text) Object.assign(s, {state: "done", text, page: p}); }
        if (!s.over){ const o = firstParagraph(pg); if (o) Object.assign(s, {over: o, overPage: p}); }
      }
      s.keys = keywords(all);
    }
    if (s.state === "pending") s.state = "none";
    if (active()?.id === c.id) renderDocSum();
  })();
  return s;
}

export function renderDocSum(){
  const el = $("docSum"), c = active();
  el.hidden = !(hasResult(c) && c.result && !S.fbMode);
  if (el.hidden){ el.innerHTML = ""; return; }
  const r = c.result;
  const cards = c.docs.map(d => {
    const cites = r.criteria.flatMap(x => x.ev.map((e, i) => ({x, e, i}))).filter(o => o.e.document_id === d.document_id);
    const byPage = new Map();
    cites.forEach(o => { if (!byPage.has(o.e.page)) byPage.set(o.e.page, []); byPage.get(o.e.page).push(o); });
    const pages = [...byPage.entries()].sort((a, b) => a[0] - b[0]);
    const crits = [...new Set(cites.map(o => o.x.id))].map(id => r.criteria.find(x => x.id === id));
    const n = pageCount(c, d.document_id), ab = abstractOf(c, d);
    return `<div class="ds-doc">
      <div class="ds-h">${IC.file}<b>${esc(d.document_id)} | ${esc(d.title || d.name)}</b></div>
      <div class="small muted">${esc(d.name)}${n ? " | " + t("q.pages", {p: n}) : ""}${d.size ? " | " + fmtSize(d.size) : ""}${d.sha256 ? ` | <span class="mono">${esc(d.sha256.slice(0, 12))}…</span>` : ""}</div>
      <dl class="ds-rows">
        <dt>${t("ds.cites")}</dt><dd>${cites.length ? t("ds.citesV", {n: cites.length, p: pages.length, t: n ?? "…"}) : t("ds.noCites")}</dd>
        ${pages.length ? `<dt>${t("ds.pages")}</dt><dd class="ds-pages">${pages.map(([p, os]) =>
          `<button type="button" class="pgchip" data-ds-open="${esc(os[0].x.id)}" data-i="${os[0].i}" title="${esc(os.map(o => o.x.id).join(", "))}">${t("pg.abbr", {p})}${os.length > 1 ? ` ×${os.length}` : ""}</button>`).join("")}</dd>` : ""}
        ${crits.length ? `<dt>${t("ds.criteria")}</dt><dd class="ds-crit">${crits.map(x =>
          `<button type="button" class="chip ${x.status}" data-ds-goto="${esc(x.id)}">${esc(critInfo(x.id).lv ? "TRL " + critInfo(x.id).lv : x.id.replace("APCTT-", ""))}</button>`).join("")}</dd>` : ""}
        <dt>${t("ds.topic")}</dt><dd>${ab.keys ? (ab.keys.length ? ab.keys.map(w => `<span class="chip">${esc(w)}</span>`).join(" ") : `<span class="muted">-</span>`) : `<span class="muted">${t("ds.absFinding")}</span>`}</dd>
        ${ab.state !== "done" && ab.over ? `<dt>${t("ds.overview")}</dt><dd><q class="ds-abs">${esc(ab.over)}</q> <span class="small muted">${t("ds.absFrom", {p: ab.overPage})}</span></dd>` : ""}
        <dt>${t("ds.abstract")}</dt><dd>${ab.state === "pending" ? `<span class="muted">${t("ds.absFinding")}</span>`
          : ab.state === "done" ? `<q class="ds-abs">${esc(ab.text)}</q> <span class="small muted">${t("ds.absFrom", {p: ab.page})}</span>`
          : `<span class="muted">${t("ds.absNone")}</span>`}</dd>
      </dl></div>`;
  }).join("");
  el.innerHTML = `<details id="dsDet" ${sumOpen ? "open" : ""}><summary><b>${t("ds.title")}</b> <span class="small muted">${t("ds.sub")}</span></summary>
    ${r.target ? `<p class="ds-target"><b>${t("ds.target")}</b> ${esc(r.target.description)} | ${t("tt." + r.target.type)} ${aiTag()}</p>` : ""}
    <div class="ds-docs">${cards}</div></details>`;
}

export function renderTto(){ renderBar(); renderDocSum(); }

export function init(){
  $("ttoBar").addEventListener("click", e => {
    if (e.target.closest("#tbNext")) nextUnverified();
    else if (e.target.closest("#tbJudge")) $("review").scrollIntoView({behavior: "smooth", block: "start"});
  });
  $("docSum").addEventListener("toggle", e => { if (e.target.id === "dsDet") sumOpen = e.target.open; }, true);
  $("docSum").addEventListener("click", e => {
    if (S.fbMode) return;
    const op = e.target.closest("[data-ds-open]");
    if (op){ openViewer(op.dataset.dsOpen, +op.dataset.i); return; }
    const go = e.target.closest("[data-ds-goto]");
    if (go){ const c = active(), lv = critInfo(go.dataset.dsGoto).lv; openLevel(c.result.official && lv ? lv : go.dataset.dsGoto); }
  });
  // N: the next evidence not yet verified (not while typing, not with a dialog open)
  document.addEventListener("keydown", e => {
    if (e.key !== "n" && e.key !== "N" || e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.closest?.("input,textarea,select,[contenteditable]") || document.querySelector("dialog[open]")) return;
    if (!shown(active()) || S.fbMode) return;
    e.preventDefault(); nextUnverified();
  });
}
