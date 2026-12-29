// Case list: reads GET /api/cases and turns each stored case into the UI shape the other modules use.
// Developer: the PDFs they submitted. TTO officer: every assessment, with its review state and filters.
import { S, active, visible, inFlight, isFinal, render } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { IC } from "./icons.js";
import { POLL_MS, POLL_HIDDEN_MS, RETRY_DOWN_MS } from "./config.js";
import { fromPublicJob, defaultOpen } from "./job.js";
import { api } from "./api.js";

// Stored case -> UI case. Per-case UI state (S.ui) survives refreshes.
function toUi(a){
  const ui = S.ui[a.id] ||= {open: null, pv: 1};
  const result = fromPublicJob(a.job);
  // The decided level opens once, when the result first arrives (a case in progress has no rows yet).
  if (result && !ui.defaulted){ ui.open = defaultOpen(result); ui.defaulted = true; }
  if (!ui.open) ui.open = new Set();
  const jobDocs = a.job?.documents || [];
  return {
    id: a.id, title: a.title, uploaded_by: a.uploaded_by, owner_name: a.owner_name, sample: a.sample, created: a.created_at, updated: a.updated_at,
    status: a.status, job_id: a.job_id, assessment_id: a.job_id, job_location: a.job_location,
    idempotency_key: a.idempotency_key, linkError: a.link_error, resultHash: a.result_hash, job: a.job,
    review: a.review, review_state: a.review_state, reviewed_at: a.reviewed_at,
    docs: a.documents.map(d => ({document_id: d.document_id || d.local_id, local_id: d.local_id, name: d.filename,
      title: jobDocs.find(j => j.document_id === d.document_id)?.title || d.title, size: d.size_bytes,
      pages: d.page_count, sha256: d.sha256, available: d.available})),
    result, ui,
  };
}

let timer = null, loaded = false, lastSig = "";
const sig = list => list.map(c => [c.id, c.status, c.job_id, c.linkError?.code || "", c.resultHash || "", c.review_state, c.updated].join(":")).join("|");

export async function refreshNow(){
  clearTimeout(timer); timer = null;
  let list;
  try { list = (await api.listCases()).map(toUi); }
  catch (err){
    console.warn("GET /api/cases failed", err);
    if (!S.backendDown){ S.backendDown = true; renderSys(); }
    timer = setTimeout(refreshNow, RETRY_DOWN_MS);
    return;
  }
  if (S.backendDown){ S.backendDown = false; renderSys(); }
  if (loaded) for (const c of list){
    const before = S.cases.find(x => x.id === c.id);
    if (before && inFlight(before) && isFinal(c) && visible(c)) toast(c);
  }
  S.cases = list; loaded = true;
  const vis = list.filter(visible);
  if (!active()) S.activeId = vis.length ? vis[vis.length - 1].id : null;
  const s = sig(list);
  if (s !== lastSig){ lastSig = s; render(); }
  if (list.some(inFlight)) timer = setTimeout(refreshNow, document.hidden ? POLL_HIDDEN_MS : POLL_MS);
}
export function forceRender(){ lastSig = ""; }

export function renderSys(){
  const el = $("sysNote");
  el.hidden = !S.backendDown;
  el.innerHTML = S.backendDown ? `${IC.warn}<span>${t("sys.down")}</span>` : "";
}

export function statusChip(c){
  const r = c.result;
  if (c.status === "submitting") return `<span class="chip run">${IC.run}${t("q.submitting")}</span>`;
  if (c.status === "not_sent") return `<span class="chip warn">${IC.warn}${t("q.not_sent")}</span>`;
  if (c.status === "queued") return `<span class="chip run">${IC.clock}${t("q.queued")}</span>`;
  if (c.status === "running") return `<span class="chip run">${IC.run}${t("q.running")}</span>`;
  if (c.status === "completed") return `<span class="chip met">${IC.met}${t("q.completed", {n: r?.predicted_trl ?? "-"})}</span>`;
  if (c.status === "abstained") return `<span class="chip insuff">${IC.insuff}${t("q.abstained")}</span>`;
  if (c.status === "error") return `<span class="chip notmet">${IC.warn}${t("q.error")}</span>`;
  return `<span class="chip notmet">${IC.notmet}${t("q.failed")}</span>`;
}
const reviewChip = c => !isFinal(c) || !c.result ? `<span class="muted small">-</span>`
  : `<span class="chip ${c.review_state === "done" ? "good" : c.review_state === "in_progress" ? "warn" : ""}">${t("rv.state." + c.review_state)}</span>`;
const ttoDecision = c => {
  const d = c.review?.decision;
  if (!d) return "-";
  return d === "different" ? t("rv.dec.differentN", {n: c.review.trl}) : t("rv.dec." + d);
};
const sampleTag = c => c.sample ? `<span class="tag sample">${t("tag.sample")}</span>` : "";
const fmtDate = iso => iso ? iso.slice(0, 16).replace("T", " ") : "";
const casePages = c => c.docs.reduce((s, d) => s + (d.pages || 0), 0);
export { casePages };

function renderToggle(n){
  const b = $("qToggle");
  b.textContent = S.listOpen ? t("q.hide") : t("q.show", {n});
  b.setAttribute("aria-expanded", S.listOpen);
  $("queue").hidden = !S.listOpen;
}

function renderSamples(){
  // sample mode: only the file is chosen; a note when its PDF is not on this computer
  const sel = $("sampleSel"); if (!sel || !S.sampleMode) return;
  const keep = sel.value;
  sel.innerHTML = `<option value="">${t("smp.choose")}</option>` + S.samples.map(s =>
    `<option value="${esc(s.name)}">${esc(s.name)}${s.documents.every(d => d.available) ? "" : " | " + t("smp.noPdf")}</option>`).join("");
  sel.value = keep;
}

export function renderQueue(){
  const list = S.cases.filter(visible);
  renderToggle(list.length);
  renderSamples();
  if (S.role === "developer"){
    $("qTitle").textContent = t("q.titleDev");
    $("ttoTools").hidden = true;
    $("queue").innerHTML = list.length ? list.slice().reverse().map(c => `<li><div class="qitem" role="button" tabindex="0" data-id="${esc(c.id)}" aria-current="${c.id === S.activeId}">
        ${IC.case}<div class="nm"><b>${esc(c.title)}</b> ${sampleTag(c)}<small>${fmtDate(c.created)} | ${t("q.docs", {n: c.docs.length, p: casePages(c)})}</small></div>${statusChip(c)}</div></li>`).join("")
      : `<li class="muted small">${t("q.emptyDev")}</li>`;
    return;
  }
  $("qTitle").textContent = t("q.titleTto");
  $("ttoTools").hidden = !S.listOpen;           // filters only with the list open
  const f = S.filter;
  const rows = list.filter(c => (f.by === "all" || c.uploaded_by === f.by)
    && (f.review === "all" || (f.review === "todo" ? isFinal(c) && c.result && c.review_state !== "done" : c.review_state === f.review)))
    .slice().reverse();
  $("queue").innerHTML = rows.length ? `<li class="qtable-wrap"><table class="qtable"><thead><tr>
      <th>${t("q.col.case")}</th><th>${t("q.col.by")}</th><th>${t("q.col.ai")}</th><th>${t("q.col.review")}</th><th>${t("q.col.tto")}</th><th></th></tr></thead><tbody>
      ${rows.map(c => `<tr class="qrow" data-id="${esc(c.id)}" tabindex="0" role="button" aria-current="${c.id === S.activeId}">
        <td><b>${esc(c.title)}</b> ${sampleTag(c)}<br><small class="muted">${fmtDate(c.created)} | ${t("q.docs", {n: c.docs.length, p: casePages(c)})}</small></td>
        <td>${c.sample ? t("by.sample") : c.owner_name ? `${esc(c.owner_name)}<br><small class="muted">${t("by." + c.uploaded_by)}</small>`
          : t("by." + c.uploaded_by)}</td><td>${statusChip(c)}</td><td>${reviewChip(c)}</td><td>${esc(ttoDecision(c))}</td>
        <td><button type="button" class="qx" data-rm="${esc(c.id)}" aria-label="${t("q.remove")}" title="${t("q.remove")}">✕</button></td></tr>`).join("")}
      </tbody></table></li>`
    : `<li class="muted small">${t("q.emptyTto")}</li>`;
}

export async function removeCase(id){
  try { await api.deleteCase(id); } catch (err){ console.warn("DELETE failed", err); }
  if (S.activeId === id) S.activeId = null;
  await refreshNow(); render();
}

let toastTimer;
function toast(c){
  const el = $("toast");
  el.innerHTML = `<button type="button" class="x" aria-label="${t("a.close")}">✕</button><div class="ok">${IC.check}</div>
    <h3>${t("toast.title")}</h3><p>${esc(t("toast.sub", {name: c.title}))}</p>
    <button type="button" class="btn primary" data-go="${esc(c.id)}">${t("toast.btn")}</button>`;
  el.classList.add("show"); clearTimeout(toastTimer); toastTimer = setTimeout(() => el.classList.remove("show"), 9000);
}

export function init(){
  const pick = e => {
    if (S.fbMode) return;
    const rm = e.target.closest("[data-rm]");
    if (rm){ e.stopPropagation(); removeCase(rm.dataset.rm); return; }
    const it = e.target.closest("[data-id]"); if (it){ S.activeId = it.dataset.id; render(); $("stepResult").scrollIntoView({behavior: "smooth", block: "start"}); }
  };
  $("queue").addEventListener("click", pick);
  $("qToggle").addEventListener("click", () => {
    S.listOpen = !S.listOpen;
    try { localStorage.setItem("trlens.listOpen", S.listOpen ? "1" : "0"); } catch {}
    renderQueue();
  });
  try { S.listOpen = localStorage.getItem("trlens.listOpen") === "1"; } catch {}
  $("fltReview").addEventListener("change", e => { S.filter.review = e.target.value; renderQueue(); });
  $("fltBy").addEventListener("change", e => { S.filter.by = e.target.value; renderQueue(); });
  $("sampleOpen").addEventListener("click", async () => {
    const name = $("sampleSel").value; if (!name) return;
    try {
      const c = await api.openSample(name, S.role);
      S.activeId = c.id; await refreshNow(); render();
      $("stepResult").scrollIntoView({behavior: "smooth", block: "start"});
    } catch (e){ console.warn("open sample failed", e); }
  });

  $("toast").addEventListener("click", e => {
    const go = e.target.closest("[data-go]");
    if (go){ S.activeId = go.dataset.go; render(); $("stepResult").scrollIntoView({behavior: "smooth"}); }
    if (go || e.target.closest(".x")) $("toast").classList.remove("show");
  });
  document.addEventListener("visibilitychange", () => { if (!document.hidden && S.cases.some(inFlight)) refreshNow(); });
}
