// Upload step (developer and TTO). The gateway assesses the PDFs of one job together, as one case
// (contract JobSubmission: one to three ordered PDFs). With several PDFs the user chooses: each PDF is its
// own assessment (default, up to MAX_BATCH at once), or up to three PDFs of one technology are assessed
// together. There is no case form. Start = store on the TRLens server, then send to the gateway (flow.js).
import { S, render } from "./state.js";
import { $, esc, fmtSize } from "./util.js";
import { t } from "./i18n.js";
import { IC } from "./icons.js";
import { LIMITS, MAX_BATCH } from "./config.js";
import { startNew } from "./flow.js";
import { inspectPdf, textWarnings } from "./pdf/loader.js";

// Limits of the signed-in gateway (GET /stage2/v1/config), else the contract's values.
export const limits = () => ({docs: S.gw.cfg?.max_documents ?? LIMITS.docs, bytes: S.gw.cfg?.max_document_bytes ?? LIMITS.bytes,
  totalBytes: LIMITS.totalBytes, pages: S.gw.cfg?.max_total_pages ?? LIMITS.pages});

/* Early checks so a file is not refused later. Extension and MIME are not trusted: signature, end-of-file
   marker and encryption are read from the bytes, the page count by pdf.js. The TRLens server and the gateway
   check again. */
async function inspect(f){
  const L = limits();
  if (!/\.pdf$/i.test(f.name) || (f.type && f.type !== "application/pdf")) return {err: "err.type"};
  if (f.size === 0) return {err: "err.empty"};
  if (f.size > L.bytes) return {err: "err.size"};
  const buf = new Uint8Array(await f.arrayBuffer());
  const dec = new TextDecoder("latin1");
  if (dec.decode(buf.subarray(0, 5)) !== "%PDF-" || !dec.decode(buf.subarray(Math.max(0, buf.length - 2048))).includes("%%EOF")) return {err: "err.corrupt"};
  if (/\/Encrypt\s/.test(dec.decode(buf))) return {err: "err.encrypted"};
  // pages counted and a few pages of text read by pdf.js in one pass (a copy: the bytes go to the worker)
  let pages = null, warn = [];
  try { const r = await inspectPdf(buf.slice()); pages = r.pages; warn = textWarnings(r.text); }
  catch (e) { console.warn("pdf.js could not read " + f.name, e); }
  if (pages && pages > L.pages) return {err: "err.pages"};
  return {pages, warn};
}

const validDraft = () => S.draft.filter(d => !d.err);

async function handleFiles(files){
  S.lastErr = null;
  S.inspecting++; render();
  try {
    for (const f of files){
      let r = await inspect(f);
      if (!r.err && validDraft().length >= MAX_BATCH) r = {err: "err.maxBatch"};
      S.draft.push({uid: ++S.seq, file: f, name: f.name, size: f.size, pages: r.pages || null, err: r.err || null, warn: r.warn || []});
      if (r.err) S.lastErr = {name: f.name, key: r.err};
    }
  } finally { S.inspecting--; }
  render();
  if (S.lastErr){ const b = $("pickBtn"); b.classList.remove("error"); void b.offsetWidth; b.classList.add("error"); }
}

let draftKey = "";
export function renderDraft(){
  if (!S.draft.some(d => d.err)) S.lastErr = null;
  $("pickBtn").classList.toggle("error", !!S.lastErr);
  $("pickLabel").textContent = S.lastErr ? t("up.btnAgain") : t("up.btn");
  $("pickMsg").innerHTML = S.lastErr ? `${IC.warn}<span>${esc(t("err.btn", {name: S.lastErr.name, why: t(S.lastErr.key)}))}</span>` : "";
  const valid = validDraft();
  const key = S.lang + "|" + S.draft.map(d => d.uid + ":" + (d.err || "") + ":" + (d.warn || []).join("+")).join(",");
  if (key !== draftKey){ draftKey = key;
    $("draftList").innerHTML = S.draft.map(d => d.err
      ? `<li><div class="qitem invalid">${IC.badfile}<div class="nm"><b>${esc(d.name)}</b><small>${esc(t(d.err))}</small></div>
          <button type="button" class="qx" data-rmd="${d.uid}">${t("q.remove")}</button></div></li>`
      : `<li><div class="qitem draft ${d.warn?.length ? "warned" : ""}">${IC.file}<div class="nm"><b><span class="ord">${valid.indexOf(d) + 1}</span>${esc(d.name)}</b><small>${d.pages ? t("q.pages", {p: d.pages}) + " | " : ""}${fmtSize(d.size)}</small>
          ${(d.warn || []).map(w => `<small class="warnline">${IC.warn}<span>${t(w)}</span></small>`).join("")}</div>
          <button type="button" class="qx" data-up="${d.uid}" aria-label="${t("up.moveUp")}" title="${t("up.moveUp")}" ${valid.indexOf(d) === 0 ? "disabled" : ""}>↑</button>
          <button type="button" class="qx" data-rmd="${d.uid}" aria-label="${t("q.remove")}">✕</button></div></li>`).join("");
  }
  renderBatch(valid.length);
  const L = limits(), pages = valid.reduce((s, d) => s + (d.pages || 0), 0), bytes = valid.reduce((s, d) => s + (d.size || 0), 0);
  const together = valid.length > 1 && S.batch === "together";
  // one PDF is at most 50 MiB, so only PDFs sent together can pass the 80 MiB of one request
  const tooMany = together && valid.length > L.docs, over = together && pages > L.pages, big = together && bytes > L.totalBytes;
  $("startBtn").disabled = !valid.length || over || big || tooMany || S.submitting || S.inspecting > 0;
  $("startLabel").textContent = S.submitting ? t("up.starting") : valid.length > 1 && !together ? t("up.startN", {n: valid.length}) : t("up.start");
  const msg = S.startErr ? t("up.serverErr", {msg: S.startErr})
    : !valid.length ? "" : tooMany ? t("up.tooManyTogether", {m: L.docs}) : over ? t("up.overPages") : big ? t("up.overBytes")
    : valid.length > 1 && !together ? t("up.limitsSep", {n: valid.length})
    : t("up.limits", {d: valid.length, md: L.docs, p: pages, mp: L.pages});
  const lim = $("startHint");
  lim.className = "muted limits" + (S.startErr || over || big || tooMany ? " bad" : "");
  lim.textContent = msg;
  // files that pass the checks but will probably not be assessed well (no text layer, not English)
  const warned = valid.filter(d => d.warn?.length).length;
  const wn = $("startWarn");
  wn.hidden = !warned;
  wn.innerHTML = warned ? `${IC.warn}<span>${t("up.warnN", {n: warned})}</span>` : "";
}

// Two or more PDFs: how they are assessed. Rendered only when the choice or the count changes.
let batchKey = "";
function renderBatch(n){
  const box = $("batchBox"), key = S.lang + "|" + n + "|" + S.batch + "|" + limits().docs;
  box.hidden = n < 2;
  if (n < 2 || key === batchKey) return;
  batchKey = key;
  const opt = (v, label) => `<label class="batch-opt"><input type="radio" name="batch" value="${v}" ${S.batch === v ? "checked" : ""}><span>${label}</span></label>`;
  box.innerHTML = `<legend>${t("up.batch")}</legend>
    ${opt("separate", t("up.batchSep", {n}))}
    ${opt("together", t("up.batchTog", {m: limits().docs}))}`;
}

// One group = one case = one gateway job.
async function startGroup(group){
  try {
    return (await startNew(group, S.role)).id;
  } catch (err){
    const details = err.details || [];
    details.forEach(x => { const d = Number.isInteger(x.index) ? group[x.index] : null; if (d) d.err = x.reason; });
    const whole = details.filter(x => !Number.isInteger(x.index)).map(x => x.reason);
    if (whole.length && group.length === 1) group[0].err = whole[0];         // one PDF: the reason is its own
    else if (whole.length) S.startErr = whole.map(k => t(k)).join(" ");
    else if (!details.length) S.startErr = err.code === "NETWORK" ? t("sys.downShort") : (err.message || String(err));
    return null;
  }
}

async function start(){
  if (S.submitting) return;
  const valid = validDraft();
  const groups = valid.length > 1 && S.batch === "together" ? [valid] : valid.map(d => [d]);
  S.submitting = true; S.startErr = null; render();
  const sent = new Set();
  let first = null;
  try {
    for (const g of groups){                       // one after another: each is its own gateway job
      const id = await startGroup(g);
      if (id){ first ??= id; g.forEach(d => sent.add(d)); }
    }
  } finally {
    S.submitting = false;
  }
  S.draft = S.draft.filter(d => valid.includes(d) && !sent.has(d));   // keep only the PDFs not sent (with their reason)
  if (first){ S.activeId = first; S.batch = "separate"; }      // the next upload starts from the default again
  render();
  $("stepResult").scrollIntoView({behavior: "smooth", block: "start"});
}

export function init(){
  const fileIn = $("file"), drop = $("drop");
  $("pickBtn").addEventListener("click", () => fileIn.click());
  fileIn.addEventListener("change", () => { handleFiles([...fileIn.files]); fileIn.value = ""; });
  ["dragenter", "dragover"].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add("drag"); }));
  ["dragleave", "drop"].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove("drag"); }));
  drop.addEventListener("drop", ev => handleFiles([...ev.dataTransfer.files]));
  $("draftList").addEventListener("click", e => {
    const rm = e.target.closest("[data-rmd]");
    if (rm){ S.draft = S.draft.filter(d => d.uid !== +rm.dataset.rmd); render(); return; }
    const up = e.target.closest("[data-up]");
    if (up){
      const i = S.draft.findIndex(d => d.uid === +up.dataset.up), valid = validDraft(), vi = valid.indexOf(S.draft[i]);
      if (vi > 0){ const j = S.draft.indexOf(valid[vi - 1]); [S.draft[i], S.draft[j]] = [S.draft[j], S.draft[i]]; draftKey = ""; render(); }
    }
  });
  $("startBtn").addEventListener("click", start);
  $("batchBox").addEventListener("change", e => { if (e.target.name === "batch"){ S.batch = e.target.value; render(); } });
}
