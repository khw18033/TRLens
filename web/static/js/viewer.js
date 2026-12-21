// Side-by-side viewer (pass condition 3): evidence report on the left, original page on the right.
import { S, active, docOf } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { critInfo } from "./checklist.js";
import { spansOnPage } from "./job.js";
import { savedCount } from "./feedback.js";
import { page, pageCount } from "./pages.js";
import { reportHTML } from "./report.js";

let sel = null, vDoc = null, vPage = 1, vZoom = null;   // null: fit the pane width; a number: page width in CSS px

export function renderViewer(){
  const c = active(); if (!c?.result) return;
  const rep = document.querySelector(".v-report"), sc = rep.scrollTop;
  $("vReport").innerHTML = reportHTML(c, false, sel);
  rep.scrollTop = sc;
  const n = pageCount(c, vDoc);      // null until pdf.js has opened a PDF the backend could not count
  $("pgDoc").hidden = c.docs.length < 2;
  $("pgDoc").innerHTML = c.docs.map(x => `<option value="${esc(x.document_id)}" ${x.document_id === vDoc ? "selected" : ""}>${esc(x.document_id)} | ${esc(x.title || x.name)}</option>`).join("");
  $("pgNo").textContent = t("v.page", {p: vPage, n: n ?? "…"});
  $("pgSrc").textContent = docOf(c, vDoc).title || docOf(c, vDoc).name;
  $("pgPrev").disabled = vPage <= 1; $("pgNext").disabled = !n || vPage >= n;
  if (vZoom) $("vPage").style.setProperty("--pw", vZoom + "px"); else $("vPage").style.removeProperty("--pw");
  $("vPage").innerHTML = page(c, vDoc, vPage, {spans: spansOnPage(c, vDoc, vPage), regions: S.role === "tto" && S.includeNotes ? "saved" : "none"});
  const k = savedCount(c);
  $("inclCnt").textContent = k ? `(${k})` : "";
}

// cid null: open on the report tab at the first evidence of the lowest level.
export function openViewer(cid, i = 0){
  const c = active(), list = c.result.criteria;
  let e = null;
  if (cid){ sel = {c: cid, i}; e = list.find(x => x.id === cid)?.ev[i] || null; }
  else {
    const first = [...list].sort((a, b) => (critInfo(a.id).lv ?? 10) - (critInfo(b.id).lv ?? 10)).find(x => x.ev.length);
    sel = first ? {c: first.id, i: 0} : null; e = first ? first.ev[0] : null;
  }
  vDoc = e ? e.document_id : c.docs[0].document_id; vPage = e ? e.page : 1;
  renderViewer();
  if (!$("viewer").open) $("viewer").showModal();
  setTab(cid ? "page" : "report");
  const on = document.querySelector("#vReport .ev-link.on"); if (on) on.scrollIntoView({block: "center"});
}
function setTab(tab){ $("vBody").dataset.tab = tab; document.querySelectorAll(".v-tabs button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === tab)); }

export function init(){
  document.querySelectorAll(".v-tabs button").forEach(b => b.addEventListener("click", () => setTab(b.dataset.tab)));
  $("inclNotes").addEventListener("change", e => { S.includeNotes = e.target.checked; renderViewer(); });
  $("pgDoc").addEventListener("change", e => { vDoc = e.target.value; vPage = 1; renderViewer(); });
  $("vReport").addEventListener("click", e => {
    const small = matchMedia("(max-width:860px)").matches;
    const rnp = e.target.closest("[data-rnote-page]");
    if (rnp){ vDoc = rnp.dataset.rnoteDoc || vDoc; vPage = +rnp.dataset.rnotePage; renderViewer(); if (small) setTab("page"); return; }
    const b = e.target.closest(".ev-link"); if (!b) return;
    sel = {c: b.dataset.c, i: +b.dataset.i};
    const ev = active().result.criteria.find(x => x.id === sel.c).ev[sel.i];
    vDoc = ev.document_id; vPage = ev.page; renderViewer(); if (small) setTab("page");
  });
  $("pgPrev").onclick = () => { vPage--; renderViewer(); };
  $("pgNext").onclick = () => { vPage++; renderViewer(); };
  // Zoom starts from the width the page is shown at, so the first step works from "fit width" too.
  const shown = () => vZoom || Math.round($("vPage").firstElementChild?.getBoundingClientRect().width || 640);
  $("zIn").onclick = () => { vZoom = Math.min(2000, Math.round(shown() * 1.25)); renderViewer(); };
  $("zOut").onclick = () => { vZoom = Math.max(240, Math.round(shown() / 1.25)); renderViewer(); };
  $("vClose").onclick = () => $("viewer").close();
}
