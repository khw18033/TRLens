// Contents: jump to a step (upload, result, TTO review, reports) or straight to one level's evidence, which
// is opened if it is folded. Wide screens: a rail beside the page. Narrow screens: a "Contents" button at
// the bottom right opens the same list. The entry being read is marked (aria-current) while scrolling.
import { S, active, canReview } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { SKEY } from "./icons.js";
import { levelItems, openLevel } from "./evidence.js";

// the reading line: just below the sticky top bar
const line = () => (document.querySelector(".topbar")?.offsetHeight || 56) + 80;
let lastHtml = "";

function sections(){
  const c = active(), out = [{id: "stepUpload", key: "toc.upload"}, {id: "stepResult", key: "toc.result"}];
  if (canReview(c) && !$("review").hidden) out.push({id: "review", key: "toc.review"});
  return out;
}

export function renderNav(){
  const c = active(), lv = levelItems(c);
  const btn = (attr, label, cls = "") => `<button type="button" class="toc-i ${cls}" ${attr}>${label}</button>`;
  const ladder = lv.filter(x => !x.quality), quality = lv.filter(x => x.quality);
  const lvBtn = x => `<button type="button" class="toc-lv ${x.st}" data-toc-lv="${esc(String(x.key))}" title="${esc(x.label)} | ${t(SKEY[x.st])}" aria-label="${esc(x.label)}, ${t(SKEY[x.st])}">${esc(x.short)}</button>`;
  const html = `<div class="toc-in">
    ${btn("data-toc-top", t("toc.top"), "top")}
    ${sections().map(s => btn(`data-toc="${s.id}"`, t(s.key))).join("")}
    ${lv.length ? `${btn('data-toc="evidence"', t("toc.evidence"))}
      <div class="toc-grid ${c.result.official ? "" : "plain"}">${ladder.map(lvBtn).join("")}</div>
      ${quality.length ? `<div class="toc-grid q">${quality.map(lvBtn).join("")}</div>` : ""}` : ""}
    ${S.role === "tto" ? btn('data-toc="stepActions"', t("toc.actions")) : ""}
  </div>`;
  if (html !== lastHtml){ $("toc").innerHTML = html; lastHtml = html; }
  spy();
}

// Mark the step and the level at the reading line.
function spy(){
  const toc = $("toc");
  let cur = null;
  toc.querySelectorAll("[data-toc]").forEach(b => {
    const el = $(b.dataset.toc);
    if (el && !el.hidden && el.getBoundingClientRect().top <= line()) cur = b;
  });
  if (window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 4){   // page end: last entry
    const all = [...toc.querySelectorAll("[data-toc]")]; cur = all[all.length - 1] || cur;
  }
  toc.querySelectorAll("[data-toc]").forEach(b => b.toggleAttribute("aria-current", b === cur));
  let lvCur = null;
  toc.querySelectorAll("[data-toc-lv]").forEach(b => {
    const row = document.querySelector(`[data-toggle="${CSS.escape(b.dataset.tocLv)}"]`)?.closest(".lv");
    if (!row) return;
    const r = row.getBoundingClientRect();
    if (r.top <= line() && r.bottom > line()) lvCur = b;
  });
  toc.querySelectorAll("[data-toc-lv]").forEach(b => b.toggleAttribute("aria-current", b === lvCur));
}

function setOpen(on){
  $("toc").classList.toggle("open", on);
  $("tocFab").setAttribute("aria-expanded", String(on));
}

export function init(){
  $("toc").addEventListener("click", e => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.hasAttribute("data-toc-top")) window.scrollTo({top: 0, behavior: "smooth"});
    else if (b.dataset.toc) $(b.dataset.toc)?.scrollIntoView({behavior: "smooth", block: "start"});
    else if (b.dataset.tocLv){ const k = b.dataset.tocLv; openLevel(/^\d+$/.test(k) ? +k : k, "start"); }
    setOpen(false);
  });
  $("tocFab").addEventListener("click", () => setOpen(!$("toc").classList.contains("open")));
  document.addEventListener("keydown", e => { if (e.key === "Escape" && $("toc").classList.contains("open")){ setOpen(false); $("tocFab").focus(); } });
  document.addEventListener("click", e => { if (!e.target.closest("#toc, #tocFab")) setOpen(false); });
  let queued = false;
  window.addEventListener("scroll", () => { if (queued) return; queued = true; requestAnimationFrame(() => { queued = false; spy(); }); }, {passive: true});
}
