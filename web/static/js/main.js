// Entry point: wires the modules, renders, loads the settings and the case list.
import { S, active, isFinal, canReview, inFlight, setRenderer, render as rerender } from "./state.js";
import { $ } from "./util.js";
import { t, LANGS } from "./i18n.js";
import "./i18n_gateway.js";
import "./i18n_extra.js";
import { api } from "./api.js";
import { retain } from "./pdf/loader.js";
import { prewarm } from "./pages.js";
import { retainText } from "./pdf/locate.js";
import * as session from "./session.js";
import * as upload from "./upload.js";
import * as queue from "./queue.js";
import * as result from "./result.js";
import * as evidence from "./evidence.js";
import * as viewer from "./viewer.js";
import * as report from "./report.js";
import * as criteria from "./criteria.js";
import * as feedback from "./feedback.js";
import * as review from "./review.js";
import * as reports from "./reports.js";
import * as info from "./info.js";
import * as role from "./role.js";
import * as nav from "./nav.js";
import * as tto from "./tto.js";
import * as auth from "./auth.js";
import * as dash from "./dashboard.js";

const store = {get: k => { try { return localStorage.getItem(k); } catch { return null; } },
               set: (k, v) => { try { localStorage.setItem(k, v); } catch {} }};

function renderMode(){
  const c = active();
  $("modeName").textContent = S.fbMode ? t("mode.fb") : isFinal(c) ? t("mode.result") : inFlight(c) ? t("mode.proc") : t("mode.new");
  // sample mode is marked in the top bar on every screen; live results carry no badge
  const badge = $("dataBadge");
  badge.hidden = !S.sampleMode;
  badge.textContent = t("tag.sample");
  role.renderRole();
}

// Typing in a review note or rationale must not be interrupted by a refresh of the list.
const typingIn = id => { const a = document.activeElement; return a && $(id).contains(a) && a.matches("input[type=text],textarea"); };

function render(){
  const c = active();
  const keep = new Set(c ? [c.id] : []);
  retain(keep); retainText(keep);
  $("stepUpload").className = "step " + (S.cases.some(x => x.uploaded_by === S.role) ? "done" : "active");
  $("stepResult").className = "step " + (!c ? "" : isFinal(c) ? "done" : "active");
  $("stepActions").hidden = S.role !== "tto";
  $("stepActions").className = "step " + (canReview(c) ? "active" : "");
  ["actDownload"].forEach(id => $(id).disabled = !c?.result);
  $("actFeedback").disabled = !canReview(c);
  $("hRes").textContent = t(S.role === "tto" ? "res.titleTto" : "res.title");
  $("h-upload").textContent = t(S.sampleMode ? "src.sampleTitle" : "up.title");
  session.renderSession(); upload.renderDraft(); queue.renderQueue(); result.renderResult();
  if (!typingIn("evidence")) evidence.renderEvidence();
  for (const f of [review.renderReview, tto.renderTto, feedback.applyPins]) try { f(); } catch (e) { console.error("render failed", e); }
  renderMode(); reports.renderReports();
  if (S.panelOpen && !$("fbPanel").contains(document.activeElement)) feedback.renderPanel();
  if ($("viewer").open) viewer.renderViewer();
  if (inFlight(c)) prewarm(c);
  if (c && isFinal(c) && c.result){ reports.autoSelf(c); if (S.role === "tto") reports.loadList(c); }
  nav.renderNav();
  dash.onRender();
}

function setLang(l){
  S.lang = l; document.documentElement.lang = l;
  document.querySelectorAll("[data-lang]").forEach(b => b.setAttribute("aria-pressed", b.dataset.lang === l));
  $("langCur").textContent = document.querySelector(`[data-lang="${l}"]`)?.textContent || l;
  document.querySelectorAll("[data-i18n]").forEach(el => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll("[data-i18n-ph]").forEach(el => { el.placeholder = t(el.dataset.i18nPh); });
  document.querySelectorAll("[data-i18n-title]").forEach(el => { el.title = t(el.dataset.i18nTitle); });
  document.querySelectorAll("[data-i18n-aria]").forEach(el => { el.setAttribute("aria-label", t(el.dataset.i18nAria)); });
  document.querySelectorAll("[data-l]").forEach(el => { el.hidden = el.dataset.l !== l; });
  if (S.panelOpen) feedback.renderPanel();
  if ($("critDlg").open) criteria.renderCriteria();
  // drawn on a language change only: a refresh of the list must not rebuild a menu being clicked
  auth.renderAccount(); auth.renderAdmin(); auth.renderGate(); dash.renderDash();
  queue.forceRender();
  render();
}

// The top bar's height (it wraps on narrow screens) for the sticky bars below it and scroll positions.
function trackTopbar(){
  const bar = document.querySelector(".topbar");
  const set = () => document.documentElement.style.setProperty("--topbar-h", bar.offsetHeight + "px");
  new ResizeObserver(set).observe(bar); set();
}

const bindLangStore = () =>
  document.querySelectorAll("[data-lang]").forEach(b => b.addEventListener("click", () => store.set("trlens.lang", b.dataset.lang)));

async function start(){
  trackTopbar();
  // role first (the TTO button must work whatever else fails); one module failing does not stop the others
  [role, auth, session, upload, queue, result, evidence, viewer, report, criteria, feedback, review, info, nav, tto, dash].forEach(m => {
    try { m.init(); } catch (e) { console.error("init failed", e); }
  });
  role.renderRole();
  setRenderer(render);
  document.querySelectorAll("[data-lang]").forEach(b => b.addEventListener("click", () => setLang(b.dataset.lang)));
  // language list: opens under its button, closes on a choice, Escape or a click elsewhere
  const langOpen = on => { $("langList").hidden = !on; $("langBtn").setAttribute("aria-expanded", String(on)); };
  $("langBtn").addEventListener("click", () => {
    const on = $("langList").hidden; langOpen(on);
    if (on) $("langList").querySelector('[aria-pressed="true"]')?.focus();
  });
  $("langList").addEventListener("click", e => { if (e.target.closest("[data-lang]")){ langOpen(false); $("langBtn").focus(); } });
  document.addEventListener("click", e => { if (!e.target.closest("#langMenu")) langOpen(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("langList").hidden){ langOpen(false); $("langBtn").focus(); } });
  document.addEventListener("keydown", e => {
    if ((e.key === "Enter" || e.key === " ") && e.target.matches('[role="button"]')){ e.preventDefault(); e.target.click(); }
  });
  const p = new URLSearchParams(location.search);
  // TTO mode only after the officer PIN in this tab (role.js); the address cannot open it
  S.role = role.savedRole();
  const lang = p.get("lang") || store.get("trlens.lang");
  try {
    const s = await api.settings(); S.gw.url = s.gateway_url;
    // sample mode is chosen when the server is started (scripts/start_sample.sh), never switched here
    S.sampleMode = !!s.samples;
    S.accounts = s.accounts === "server" ? "server" : "off"; S.allowSignup = !!s.allow_signup;
  } catch (e){ console.warn("GET /api/settings failed", e); }
  // accounts "server": nothing else is loaded until signed in; the sign-in screen is shown instead
  if (!(await auth.load())){ setLang(LANGS.includes(lang) ? lang : "en"); bindLangStore(); return; }
  S.role = role.savedRole();
  document.body.dataset.src = S.sampleMode ? "sample" : "live";
  if (S.sampleMode){ try { S.samples = await api.samples(); } catch (e){ console.warn("GET /api/samples failed", e); } }
  setLang(LANGS.includes(lang) ? lang : "en");
  bindLangStore();
  await queue.refreshNow();
  if (!S.sampleMode) session.probe();
  rerender();
}
start();
