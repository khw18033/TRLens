// F3 dashboard (docs/DESIGN_F2_F3_ko.md, section 8): GET /api/me/dashboard, counted on the server over the
// cases this user may see. Opened by the top bar's Dashboard button in place of the page; a case clicked
// here opens on the page. The developer screen shows "my cases", the TTO screen what to review and how the
// TTO's reviews compare with the AI. The AI result and the TTO's input stay in their own columns and colours.
import { S, visible, render } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { api } from "./api.js";
import { critInfo } from "./checklist.js";

const GROUPS = ["in_progress", "completed", "abstained", "failed"];
const COMPARE = ["same", "ai_higher", "ai_lower", "withheld"];
// audit actions with a screen text (test_i18n.mjs lists them too); another is shown as stored
export const ACTIONS = ["login", "logout", "case.create", "case.delete", "case.send", "document.download", "review.save",
  "report.create", "feedback.create", "feedback.update", "feedback.delete", "user.approve_tto", "user.reject_tto",
  "user.disable", "user.enable", "user.reset_password"];
let data = null, err = null, loading = false, drawnRole = null;
const view = {group: "all", sort: "new"};

export const isOpen = () => document.body.dataset.view === "dash";

export function open(on){
  if (on) document.body.dataset.view = "dash"; else delete document.body.dataset.view;
  $("dashBtn").setAttribute("aria-pressed", String(on));
  if (on){ window.scrollTo(0, 0); load(); }
  renderDash();
}

async function load(){
  loading = true; renderDash();
  try { data = await api.dashboard(); err = null; }
  catch (e){ console.warn("GET /api/me/dashboard failed", e); err = e; }
  loading = false; renderDash();
}

const day = ts => ts ? String(ts).slice(0, 10) : "-";
const when = ts => ts ? String(ts).slice(0, 16).replace("T", " ") : "-";
const trl = n => n == null ? `<span class="muted">-</span>` : `TRL ${n}`;
const canOpen = id => { const c = S.cases.find(x => x.id === id); return !!c && visible(c); };
const title = r => canOpen(r.id) ? `<button type="button" class="dash-open" data-open="${esc(r.id)}">${esc(r.title)}</button>` : esc(r.title);
const tto = r => r.tto_decision === "withhold" ? t("dash.withheld") : r.tto_decision ? trl(r.tto_trl) : `<span class="muted">-</span>`;
const card = (n, label, cls = "") => `<div class="dash-card ${cls}"><b>${n}</b><span>${esc(label)}</span></div>`;

function caseTable(rows, opts = {}){
  if (!rows.length) return `<p class="muted">${t(opts.empty || "dash.noCases")}</p>`;
  return `<div class="dash-tw"><table class="dash-t">
    <thead><tr><th>${t("dash.col.title")}</th>${opts.owner ? `<th>${t("dash.col.by")}</th>` : ""}<th>${t("dash.col.date")}</th>
      <th>${t("dash.col.status")}</th><th class="ai">${t("dash.col.ai")}</th><th class="tto">${t("dash.col.tto")}</th><th>${t("dash.col.review")}</th></tr></thead>
    <tbody>${rows.map(r => `<tr>
      <td>${title(r)}</td>${opts.owner ? `<td>${esc(r.owner_name || t("by." + r.uploaded_by))}</td>` : ""}<td class="mono">${day(r.created_at)}</td>
      <td><span class="dash-g ${r.group}">${t("dash.g." + r.group)}</span></td>
      <td class="ai">${trl(r.ai_trl)}</td><td class="tto">${tto(r)}</td><td>${t("rv.state." + r.review_state)}</td></tr>`).join("")}</tbody></table></div>`;
}

function mine(d){
  const s = d.summary;
  let rows = d.cases.filter(r => view.group === "all" || r.group === view.group);
  if (view.sort === "old") rows = [...rows].reverse();
  if (view.sort === "trl") rows = [...rows].sort((a, b) => (b.ai_trl ?? -1) - (a.ai_trl ?? -1));
  const opt = (v, key, cur) => `<option value="${v}" ${v === cur ? "selected" : ""}>${t(key)}</option>`;
  const miss = d.missing_evidence;
  return `<div class="dash-cards">${card(s.total, t("dash.total"))}${GROUPS.map(g => card(s.groups[g], t("dash.g." + g), g)).join("")}${card(s.reviewed, t("rv.state.done"), "tto")}</div>
  <section class="dash-sec"><div class="dash-h"><h3>${t("dash.mine")}</h3>
    <label>${t("dash.filter")} <select id="dashGroup">${opt("all", "dash.all", view.group)}${GROUPS.map(g => opt(g, "dash.g." + g, view.group)).join("")}</select></label>
    <label>${t("dash.sort")} <select id="dashSort">${opt("new", "dash.sort.new", view.sort)}${opt("old", "dash.sort.old", view.sort)}${opt("trl", "dash.sort.trl", view.sort)}</select></label></div>
    ${caseTable(rows)}</section>
  <section class="dash-sec"><h3>${t("dash.missing")}</h3><p class="small muted">${t("dash.missingSub")}</p>
    ${miss.length ? `<ul class="dash-miss">${miss.map(e => { const c = critInfo(e.criterion_id); return `<li>
      <div class="dash-mh"><b>${esc(c.name)}</b> <span class="mono muted">${esc(e.criterion_id)}</span><span class="dash-n">${t("dash.inCases", {n: e.count})}</span></div>
      ${e.needs.map(x => `<p class="small ai-text">${esc(x)}</p>`).join("")}
      <p class="small muted">${e.cases.map(x => esc(x.title)).join(", ")}</p></li>`; }).join("")}</ul>` : `<p class="muted">${t("dash.noMissing")}</p>`}</section>`;
}

function reviewer(rv){
  const cmp = rv.comparison, n = cmp.total;
  const share = k => cmp.shares && n ? ` <span class="muted">(${Math.round(100 * cmp.counts[k] / n)}%)</span>` : "";
  const max = Math.max(1, ...cmp.differences.map(x => x.count));
  const mineQ = S.accounts === "server" ? "&mine=1" : "";
  return `<div class="dash-cards">${card(rv.to_review.length, t("dash.toReview"), "in_progress")}${card(rv.reviewed.length, t("dash.myReviews"), "tto")}${card(rv.feedback_count, t("dash.myNotes"), "tto")}</div>
  <section class="dash-sec"><h3>${t("dash.toReview")}</h3>${caseTable(rv.to_review, {owner: true, empty: "dash.nothingToReview"})}</section>
  <section class="dash-sec"><h3>${t("dash.myReviews")}</h3>${caseTable(rv.reviewed, {owner: true, empty: "dash.noReviews"})}
    <p class="small">${t("dash.export")} <a href="/api/feedback/export?format=csv${mineQ}">CSV</a> | <a href="/api/feedback/export?format=json${mineQ}">JSON</a></p></section>
  <section class="dash-sec"><h3>${t("dash.compare")}</h3><p class="small muted">${t(n && !cmp.shares ? "dash.compareFew" : "dash.compareSub")}</p>
    ${n ? `<div class="dash-cards">${COMPARE.map(k => `<div class="dash-card"><b>${cmp.counts[k]}${share(k)}</b><span>${t("dash.cmp." + k)}</span></div>`).join("")}</div>
      ${cmp.differences.length ? `<table class="dash-t dash-diff"><thead><tr><th>${t("dash.diff")}</th><th>${t("dash.count")}</th></tr></thead><tbody>
        ${cmp.differences.map(x => `<tr><td class="mono">${x.difference > 0 ? "+" : ""}${x.difference}</td>
          <td><span class="dash-bar" style="width:${Math.round(160 * x.count / max)}px"></span> ${x.count}</td></tr>`).join("")}</tbody></table>` : ""}`
      : `<p class="muted">${t("dash.noDone")}</p>`}</section>`;
}

function activity(list){
  if (S.accounts !== "server") return "";
  return `<section class="dash-sec"><h3>${t("dash.activity")}</h3>${list.length ? `<ul class="dash-act">${list.map(a => `<li>
    <span class="mono muted">${when(a.at)}</span> ${ACTIONS.includes(a.action) ? t("dash.act." + a.action) : esc(a.action)}
    ${a.case_title ? `<span class="muted">| ${esc(a.case_title)}</span>` : ""}</li>`).join("")}</ul>` : `<p class="muted">${t("dash.noActivity")}</p>`}</section>`;
}

// render() runs on every refresh of the list: the dashboard is drawn again only when the screen changes
// (developer <-> TTO), so a list being read or a select being used is not rebuilt under the pointer
export function onRender(){ if (isOpen() && S.role !== drawnRole) renderDash(); }

export function renderDash(){
  const el = $("dash");
  el.hidden = !isOpen();
  if (el.hidden) return;
  drawnRole = S.role;
  const tto = S.role === "tto";
  let body;
  if (err && !data) body = `<p class="err">${t("dash.err", {msg: esc(err.message)})}</p>`;
  else if (!data) body = `<p class="muted">${t("dash.loading")}</p>`;
  else body = (tto && data.reviewer ? reviewer(data.reviewer) : mine(data)) + activity(data.activity);
  el.innerHTML = `<div class="dash-top"><div><h2>${t(tto ? "dash.titleTto" : "dash.title")}</h2>
      <p class="small muted">${t(S.sampleMode ? "dash.subSample" : "dash.sub")} <span class="dash-key"><i class="ai"></i>${t("dash.keyAi")} <i class="tto"></i>${t("dash.keyTto")}</span></p></div>
    <div class="dash-btns"><button type="button" class="btn" id="dashReload" ${loading ? "disabled" : ""}>${t("dash.reload")}</button>
      <button type="button" class="btn primary" id="dashBack">${t("dash.back")}</button></div></div>${body}`;
}

export function init(){
  $("dashBtn").addEventListener("click", () => open(!isOpen()));
  $("dash").addEventListener("click", e => {
    if (e.target.closest("#dashBack")) open(false);
    else if (e.target.closest("#dashReload")) load();
    else { const b = e.target.closest("[data-open]"); if (b){ S.activeId = b.dataset.open; open(false); render(); $("stepResult")?.scrollIntoView({block: "start"}); } }
  });
  $("dash").addEventListener("change", e => {
    if (e.target.id === "dashGroup") view.group = e.target.value;
    else if (e.target.id === "dashSort") view.sort = e.target.value;
    else return;
    renderDash();
  });
}
