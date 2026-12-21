// The assessment gateway panel: its address, whether the TRLens server can reach it (GET /api/gateway, which
// asks the gateway's /health/live) and the gateway's configuration (GET /stage2/v1/config, read by the TRLens
// server): service and checklist versions, the criteria descriptions and the upload limits. The screen uses
// that configuration as soon as it is read (checklist.js applyChecklist, upload.js limits()); until then,
// or when the gateway does not give it, the gateway contract's values are used. Assessments are sent by
// the TRLens server without sign-in.
import { S, render } from "./state.js";
import { $, esc, fmtSize } from "./util.js";
import { t } from "./i18n.js";
import { api } from "./api.js";
import { applyChecklist } from "./checklist.js";

let live = null;

function configLine(){
  const g = S.gw.cfg;
  if (g) return `<small class="gw-cfg">${t("gw.cfg", {s: esc(g.service_version || "-"), c: esc(g.checklist_version || "-"), n: g.criteria.length,
    d: g.max_documents, b: fmtSize(g.max_document_bytes), p: g.max_total_pages})}</small>`;
  // no line when the gateway does not give its configuration (the gateway answers 401): not an error
  return "";
}

export function renderSession(){
  const el = $("session");
  const dot = live === false ? "bad" : live ? "ok" : "";
  const state = !S.gw.url ? `<b class="bad-ink">${t("gw.noUrl")}</b>`
    : live === false ? `<b class="bad-ink">${t("gw.noLive")}</b>`
    : live ? `<span class="good-ink">${t("gw.live")}</span>` : "";
  el.innerHTML = `<div class="sess"><span class="dot ${dot}"></span><span class="sess-h">${state}${configLine() ? (state ? "<br>" : "") + configLine() : ""}</span>
      <button type="button" class="btn sm" id="gwCheck">${t("gw.check")}</button></div>`;
}

export function init(){
  $("session").addEventListener("click", e => { if (e.target.closest("#gwCheck")) probe(); });
}

export async function probe(){
  try {
    const g = await api.gateway();
    S.gw.url = g.gateway_url; live = g.reachable;
    S.gw.cfgErr = g.config_error || null;
    if (g.config){ S.gw.cfg = g.config; applyChecklist(g.config); }
  } catch { live = false; }
  render();
}
