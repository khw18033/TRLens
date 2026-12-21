// Step 2, upper half: progress while the gateway works, then the result. Four end states, each its own
// screen: completed (TRL n), abstained (no number), failed (assessment failed, no number) and the
// gateway's error state (no number). Every AI statement is labelled as such.
import { S, active, inFlight } from "./state.js";
import { $, esc, fmtTime, clock } from "./util.js";
import { t } from "./i18n.js";
import { levelName } from "./checklist.js";
import { IC } from "./icons.js";
import { page, pageCount } from "./pages.js";
import { casePages, removeCase, refreshNow } from "./queue.js";
import { resend } from "./flow.js";
import { SLOW_MS } from "./config.js";

// The TRLens server can send a case: a gateway address is set.
const canSend = () => !!S.gw.url;     // no sign-in on this screen: only a gateway address is needed
const elapsed = c => c.created ? fmtTime(Date.now() - new Date(c.created).getTime()) : "-";
export const sampleBanner = c => c.sample ? `<div class="sample-banner">${IC.info}<span><b>${t("tag.sample")}</b> | ${esc(t("smp.banner", {name: c.sample}))}</span></div>` : "";
export const aiTag = () => `<span class="tag ai" title="${esc(t("tag.aiTip"))}">${t("tag.ai")}</span>`;

function pvHTML(c){
  const d = c.docs[0], n = pageCount(c, d.document_id) || 1, p = Math.min(c.ui.pv, n), prev = p > 1 ? p - 1 : n, next = p < n ? p + 1 : 1;
  return [prev, p, next].map((x, i) => `<div class="${i === 1 ? "m" : "s"}">${page(c, d.document_id, x, {cls: "pvp", regions: "none"})}</div>`).join("");
}

// HTTP status / gateway code -> what the user can do.
export function errorText(e){
  if (!e) return "";
  if (e.code === "NETWORK") return t("gwe.net." + (["refused", "timeout"].includes(e.kind) ? e.kind : "unreachable"));
  if (e.http === 401) return t("gwe.401");
  if (e.http === 403) return t("gwe.403");
  if (e.http === 409) return t("gwe.409");
  if (e.http === 413) return t("gwe.413");
  if (e.http === 415 || e.http === 422) return t("gwe.422");
  if (e.http === 429 || e.http === 503) return t("gwe.busy");
  return t("gwe.other");
}

const docline = c => `<div class="docline">${c.sample ? `<span class="tag sample">${t("tag.sample")}</span> ` : ""}${esc(c.title)} | ${c.docs.map(d => esc(d.title || d.name)).join(", ")}</div>`;

export function renderResult(){
  const el = $("result"), c = active();
  // completed and abstained: the summary row layout; the other states are centred messages
  el.className = "result" + (c && (c.status === "completed" || c.status === "abstained") && c.result ? " done" : "");
  if (!c){
    el.innerHTML = `${IC.empty}<h3>${t("res.empty")}</h3><div class="muted small">${t(S.role === "tto" ? "res.emptySubTto" : "res.emptySub")}</div>`;
    return;
  }

  if (inFlight(c)){
    const stages = ["st.sent", "st.queued", "st.running"], cur = c.status === "submitting" ? 1 : c.status === "queued" ? 2 : 3;
    const d0 = c.docs[0];
    const notes = [];
    if (!canSend() && c.status !== "submitting") notes.push(`<div class="state-note warn">${IC.warn}<span>${t("res.needSignIn")}</span></div>`);
    if (c.created && Date.now() - new Date(c.created).getTime() > SLOW_MS) notes.push(`<div class="state-note warn">${IC.clock}<span>${t("res.slow")}</span></div>`);
    if (c.status === "submitting" && !S.submitting) notes.push(`<div class="state-note warn">${IC.warn}<span>${t("res.interrupted")}<br>
      <button type="button" class="linkbtn" data-same="${esc(c.id)}">${t("res.sendSame")}</button></span></div>`);
    el.innerHTML = `${docline(c)}<h3>${t("res.loading")}</h3><div class="muted small">${t("res.loadingSub")}</div>
      <div class="indet" role="progressbar" aria-label="${t("res.indet")}"><i></i></div>
      <div class="proc-row"><b>${t("res.indet")}</b><span id="pvLbl">${esc(d0.title || d0.name)} | ${t("res.pv", {p: c.ui.pv, n: pageCount(c, d0.document_id) ?? "…"})}</span></div>
      <div class="pv" id="pv">${pvHTML(c)}</div>
      <ol class="stages">${stages.map((k, i) => `<li class="${i+1 < cur ? "done" : i+1 === cur ? "now" : ""}"><i></i>${t(k)}</li>`).join("")}</ol>
      ${notes.join("")}
      ${S.role !== "tto" ? "" : `<details class="jobst"><summary>${t("res.job")}</summary><dl>
        <dt>job_id</dt><dd class="mono">${esc(c.job_id || "-")}</dd>
        <dt>status</dt><dd>${esc(c.status)}</dd>
        <dt>Location</dt><dd class="mono">${esc(c.job_location || "-")}</dd>
        <dt>${t("res.started")}</dt><dd>${clock(c.created)} | <span id="elapsed">${elapsed(c)}</span></dd></dl></details>`}`;
    return;
  }

  if (c.status === "not_sent"){
    const e = c.linkError || {};
    // The answers of the contract (POST /stage2/v1/jobs) that refuse the request need a new request. Anything
    // else (no answer, 429, 503, or an answer the contract does not define) may hide an accepted job, so the
    // same request is offered again with the same Idempotency-Key.
    const sameOk = ![401, 403, 409, 413, 415, 422].includes(e.http);
    el.innerHTML = `${docline(c)}${IC.stateFail}<h3>${t("res.notSent")}</h3><div class="muted small">${esc(errorText(e))}</div>
      <div class="reason-box"><b>${t("res.error")} | ${esc(e.code || "")}${e.http ? " (HTTP " + e.http + ")" : ""}</b>${esc(e.message || "")}
        ${e.detail ? `<div class="small muted mono" style="margin-top:4px">${esc(e.detail)}</div>` : ""}</div>
      <div class="btnrow">
        ${sameOk ? `<button type="button" class="btn sm primary" data-same="${esc(c.id)}" ${canSend() ? "" : "disabled"}>${t("res.sendSame")}</button>` : ""}
        <button type="button" class="btn sm ${sameOk ? "" : "primary"}" data-new="${esc(c.id)}" ${canSend() ? "" : "disabled"}>${t("res.sendNew")}</button>
        <button type="button" class="btn sm" data-rm2="${esc(c.id)}">${t("res.remove")}</button></div>
      ${canSend() ? "" : `<div class="state-note warn">${IC.warn}<span>${t("res.needSignIn")}</span></div>`}`;
    return;
  }

  const r = c.result;
  const meta = `<div class="sm">${r?.target ? `${esc(r.target.description)} | ${t("tt." + r.target.type)} | ` : ""}${t("q.docs", {n: c.docs.length, p: casePages(c)})}${r?.job_id && S.role === "tto" ? ` | job <span class="mono">${esc(r.job_id.slice(0, 8))}…</span>` : ""}</div>`;

  if (c.status === "error"){
    // A new assessment (new Idempotency-Key) is offered even when the gateway says retryable: false
    //; retryable only decides whether the button is the primary one.
    const g = r?.gatewayError || {};
    el.innerHTML = `${sampleBanner(c)}${docline(c)}${IC.stateFail}<h3>${t("res.gwError")}</h3><div class="muted small">${t("res.gwErrorSub")}</div>
      <div class="reason-box"><b>${t("res.error")} | ${esc(g.code)}</b>${esc(g.message || "")}
        <div class="small muted" style="margin-top:4px">${g.retryable ? t("res.retryable") : t("res.notRetryable")}</div></div>
      <div class="btnrow">${c.sample ? "" : `<button type="button" class="btn sm ${g.retryable ? "primary" : ""}" data-new="${esc(c.id)}" ${canSend() ? "" : "disabled"}>${t("res.sendNew")}</button>`}
        <button type="button" class="btn sm" data-rm2="${esc(c.id)}">${t("res.remove")}</button></div>`;
    return;
  }
  if (c.status === "failed"){
    el.innerHTML = `${sampleBanner(c)}${docline(c)}${IC.stateFail}<h3>${t("res.failed")}</h3><div class="muted small">${t("res.failedSub")}</div>
      <div class="reason-box"><b>${t("res.error")} | ${esc(r?.error_code || "-")}</b>${t("res.failedNoTrl")}</div>${meta}
      ${c.sample ? "" : `<div class="btnrow"><button type="button" class="btn sm" data-new="${esc(c.id)}" ${canSend() ? "" : "disabled"}>${t("res.sendNew")}</button></div>`}`;
    return;
  }
  if (c.status === "completed"){
    const n = r.predicted_trl;
    el.innerHTML = `${sampleBanner(c)}<div class="sumrow" data-fb-type="trl_result" data-fb-id="predicted_trl" data-fb-trl="${n ?? ""}">
      <div class="trl-text">TRL ${n ?? "-"}</div>
      <div class="sum-info"><div class="def">${n && r.official ? esc(levelName(n)) : ""} ${aiTag()}</div>${meta}
        <div class="sum-meta">${r.range ? `<span class="chip">${t("res.range", {a: r.range[0], b: r.range[1]})}</span>` : ""}
          ${r.confidence != null ? `<span class="chip">${t("res.confidence", {p: Math.round(r.confidence * 100)})}</span>` : ""}
          <span class="chip warn">${t("res.review")}</span></div>
        ${r.trl_rationale ? `<p class="small trl-why"><b>${t("ev.rationale")}:</b> ${esc(r.trl_rationale)}</p>` : ""}</div></div>`;
    return;
  }
  // abstained
  el.innerHTML = `${sampleBanner(c)}<div class="sumrow" data-fb-type="trl_result" data-fb-id="predicted_trl">
      <div class="trl-text nd">${t("res.nd")}</div>
      <div class="sum-info"><div class="def">${t("res.abstainedSub")} ${aiTag()}</div>${meta}</div></div>
    <div class="reason-box"><b>${t("res.why")}</b>${esc(t("abs." + r.abstention_reason))} <span class="mono small">(${esc(r.abstention_reason || "-")})</span></div>`;
}

export function init(){
  $("result").addEventListener("click", async e => {
    if (S.fbMode) return;
    const c = active(); if (!c) return;
    const same = e.target.closest("[data-same]"), nw = e.target.closest("[data-new]");
    if (same || nw){
      (same || nw).disabled = true;
      try { await resend(c, !!same); } catch (err){ console.warn(err); }
      await refreshNow(); return;
    }
    const m = e.target.closest("[data-rm2]"); if (m){ removeCase(m.dataset.rm2); }
  });
  setInterval(() => {
    const c = active(); if (!inFlight(c)) return;
    const n = pageCount(c, c.docs[0].document_id) || 1; c.ui.pv = c.ui.pv >= n ? 1 : c.ui.pv + 1;
    const pv = $("pv"), lbl = $("pvLbl"), el = $("elapsed");
    if (pv) pv.innerHTML = pvHTML(c);
    if (lbl) lbl.textContent = `${c.docs[0].title || c.docs[0].name} | ${t("res.pv", {p: c.ui.pv, n})}`;
    if (el) el.textContent = elapsed(c);
  }, 1800);
}
