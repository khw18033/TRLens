// Reports saved automatically to local-reports/ (POST /api/cases/{id}/reports):
//   self_assessment.html/.json  written by the TRLens server as soon as the final answer is stored (text only,
//                                marked "auto"); the screen replaces the HTML with its own page, with the
//                                evidence crops, when it first shows that answer,
//   reviewed_<time>.html/.json   after each saved TTO review, reviewed_final.* when the review is done.
// The HTML is this screen's report page with the evidence crops drawn in; the JSON is built by the TRLens
// server from the stored job (original_job, unchanged) and the stored review.
import { S, isFinal } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { api } from "./api.js";
import { reportHTML, locatesSettled } from "./report.js";
import { drawAllAsImages } from "./pdf/render.js";

const info = new Map();       // case id -> {files: [], folder, savingSelf, savingRev, lastSaved, err}
export const _info = info;     // read by the browser test (e2e.mjs) when a check fails
// The one state object of a case. It is updated in place, never replaced: a save that is running keeps a
// reference to it and clears savingRev on that same object when it ends.
const entry = id => { if (!info.has(id)) info.set(id, {files: []}); return info.get(id); };
let css = null;

async function styles(){
  css ??= await fetch("/static/css/app.css").then(r => r.text()).catch(() => "");
  return css;
}

/* The report page for a file: standalone HTML (inline CSS, crops as PNG data), offline. */
export async function buildHtml(c, kind){
  await locatesSettled(c);
  const root = $("reportBuild");
  root.innerHTML = `<div class="rep">${reportHTML(c, true, null, kind)}</div>`;
  await drawAllAsImages(root);
  const body = root.innerHTML;
  root.innerHTML = "";
  const title = `TRLens ${kind === "reviewed" ? "reviewed" : "self-assessment"} report | ${c.title}${c.sample ? " | Sample data" : ""}`;
  return `<!DOCTYPE html>\n<html lang="${S.lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title><style>${await styles()}</style></head><body class="report-file">${body}</body></html>\n`;
}

async function refreshList(c){
  try {
    const r = await api.listReports(c.id);
    Object.assign(entry(c.id), {files: r.reports, folder: r.folder});
    catchUp(c, r.reports);
  } catch (e){ console.warn("reports list", e); }
  render();
}

/* A review saved but its reviewed report not written (the page was reloaded or closed while the report
   was being built): write it now. The latest reviewed report must be no older than the review, and a
   finished review needs reviewed_final. */
const caughtUp = new Set();      // one catch-up per assessment and page, so a failing save is not retried forever
function catchUp(c, files){
  if (!c.review?.saved_at || info.get(c.id)?.savingRev || caughtUp.has(c.id)) return;
  const rev = files.filter(f => /^reviewed_.*\.html$/.test(f.file));
  const latest = rev.map(f => f.saved_at).sort().pop() || "";
  const done = c.review_state === "done";
  if (latest < c.review.saved_at || (done && !rev.some(f => f.file === "reviewed_final.html"))){
    caughtUp.add(c.id);
    const fresh = S.cases.find(x => x.id === c.id) || c;
    saveReviewed(fresh, done);
  }
}

function render(){
  const el = $("rvReport"); if (el){ const c = S.cases.find(x => x.id === S.activeId); if (c) el.innerHTML = reportStatus(c); }
  renderReports();
}

async function save(c, kind, final){
  const i = entry(c.id);
  try {
    const html = await buildHtml(c, kind);
    const r = await api.saveReport(c.id, kind, html, final);
    i.lastSaved = r.saved_at; i.folder = r.folder; i.err = null;
  } catch (e){ i.err = e.message; console.warn("report save failed", e); }
  await refreshList(c);
}

// The self-assessment report with crops, once per case, as soon as the final answer is on screen. The TRLens
// server's own text-only report (auto: true) is replaced; one the screen already wrote is kept.
const selfStarted = new Set();
export async function autoSelf(c){
  if (!c || !isFinal(c) || !c.result || selfStarted.has(c.id)) return;
  selfStarted.add(c.id);
  // after the screen: the report draws every crop again at print size, which would slow the first view
  await new Promise(r => setTimeout(r, 4000));
  await locatesSettled(c);
  const r = await api.listReports(c.id).catch(() => null);
  if (r?.reports.some(x => x.file === "self_assessment.html" && !x.auto)){ Object.assign(entry(c.id), {files: r.reports, folder: r.folder}); render(); return; }
  await save(c, "self", false);
}

// The reviewed report after each saved review (one at a time; the latest review wins).
const pending = new Map();
export async function saveReviewed(c, final){
  const i = entry(c.id);
  if (i.savingRev){ pending.set(c.id, {c, final}); return; }
  i.savingRev = true; render();
  try { await save(c, "reviewed", final); }
  finally {
    i.savingRev = false;
    const p = pending.get(c.id); pending.delete(c.id);
    if (p) saveReviewed(S.cases.find(x => x.id === c.id) || p.c, p.final); else render();
  }
}

export function reportStatus(c){
  const i = info.get(c.id);
  if (!i) return "";
  if (i.savingRev) return `<span class="muted">${t("rpt.saving")}</span>`;
  if (i.err) return `<span class="bad-ink">${t("rpt.err", {msg: esc(i.err)})}</span>`;
  const rev = (i.files || []).filter(f => f.file.startsWith("reviewed_") && f.file.endsWith(".html")).sort((a, b) => a.saved_at < b.saved_at ? 1 : -1)[0];
  return rev ? `${t("rpt.savedAt", {t: rev.saved_at.slice(11, 16)})} | <a href="${api.reportUrl(c.id, rev.file)}" target="_blank" rel="noopener">${t("rpt.open")}</a>` : "";
}

// Step 3 (TTO): the saved report files of the active case and their folder.
export function renderReports(){
  const el = $("reportList"); if (!el) return;
  const c = S.cases.find(x => x.id === S.activeId);
  const i = c && info.get(c.id);
  if (!c || !i){ el.innerHTML = ""; return; }
  const files = (i.files || []).filter(f => f.file.endsWith(".html"));
  el.innerHTML = files.length ? `<div class="small"><b>${t("rpt.title")}</b> <span class="mono muted">${esc(i.folder || "")}</span></div>
    <ul class="rpt">${files.map(f => `<li><a href="${api.reportUrl(c.id, f.file)}" target="_blank" rel="noopener">${esc(f.file)}</a>
      | <a href="${api.reportUrl(c.id, f.file.replace(/\.html$/, ".json"))}" target="_blank" rel="noopener">JSON</a> <span class="muted small">${f.saved_at.replace("T", " ").replace("Z", " UTC")}</span></li>`).join("")}</ul>`
    : `<div class="small muted">${t("rpt.none")}</div>`;
}
export function loadList(c){ if (c && !info.has(c.id)) { entry(c.id); refreshList(c); } }
