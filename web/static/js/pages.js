// Page drawing for the current case, by pdf.js. A document is found by its document_id within the case
// (never by title or order); its PDF is the copy of the upload kept on the TRLens server. A document the
// server cannot match shows the page number and a note instead of the page.
import { docOf, render } from "./state.js";
import { esc } from "./util.js";
import { t } from "./i18n.js";
import { api } from "./api.js";
import { placeholder } from "./pdf/render.js";
import { getDoc, numPages } from "./pdf/loader.js";
import { prewarmText } from "./pdf/locate.js";
import { findSpan } from "./pdf/locate.js";
import { regionNotes } from "./feedback.js";

/* The cache key of a document's PDF: its local copy (P1, P2..), the same before and after the gateway gives
   its document ids, so the text read while the gateway works is reused for the result. */
const fkey = (c, doc) => c.docs.find(x => x.document_id === doc || x.local_id === doc)?.local_id || doc;

/* While the gateway assesses (30 s to 2 min), read the text of every page of the uploaded PDFs, one page
   at a time, so the quotations of the result are found at once when it arrives. */
const warmed = new Set();
export function prewarm(c){
  if (!c || warmed.has(c.id)) return;
  warmed.add(c.id);
  for (const d of c.docs) if (d.available !== false)
    prewarmText(api.documentUrl(c.id, d.local_id), c.id, d.local_id, d.pages).catch(() => {});
}

export function docLabel(c, id){ const d = docOf(c, id); return `${id} | ${d.title || d.name}`; }

export function pdfUrl(c, doc){
  const d = c.docs.find(x => x.document_id === doc || x.local_id === doc);
  if (d) return d.available === false ? null : api.documentUrl(c.id, d.local_id || doc);
  // one PDF in the case: a document id the server could not match can only be that PDF
  return c.docs.length === 1 && c.docs[0].available !== false ? api.documentUrl(c.id, c.docs[0].local_id) : null;
}

/* Pages of a document. The backend counts them by text search and gives null when it cannot (API v3,
   compressed PDFs); then the count pdf.js reads on opening the PDF is used, and the screen is drawn
   again once it is known. In mock mode (no PDF) the highest page the result cites stands in.
   null while unknown. */
const opening = new Set();
export function pageCount(c, docId){
  const d = docOf(c, docId);
  const url = pdfUrl(c, docId);
  if (!url){
    const cited = (c.result?.criteria || []).flatMap(x => x.ev).filter(e => e.document_id === docId).map(e => e.page);
    return d.pages || Math.max(1, ...cited);
  }
  // pdf.js's count is what the viewer can draw, so it wins once the document is open: a wrong count from the
  // backend (an incrementally saved file) must not offer pages that do not exist.
  const n = numPages(c.id, fkey(c, docId));
  if (n) return n;
  const key = c.id + "|" + docId;
  if (!opening.has(key)){ opening.add(key); getDoc(url, c.id, fkey(c, docId)).then(() => render(), () => {}); }
  return d.pages || null;
}

/* Where a quotation is on its page: {found, pending, box, rects} with box and rects in page coordinates.
   pending = still being looked for (the UI shows the page and a short "finding…" note). Real PDFs are
   searched in the pdf.js text layer (pdf/locate.js); each (case, document, page, span) is searched once
   and the screen is drawn again when answers arrive. */
const found = new Map();      // key -> result, or null while searching
let redraw = null;
function settle(key, r){
  found.set(key, r);
  redraw ||= setTimeout(() => { redraw = null; render(); }, 60);   // one redraw for a burst of answers
}
export function locate(c, e){
  const url = pdfUrl(c, e.document_id);
  if (!url) return {found: false, pending: false, box: null, rects: [], unavailable: true};
  if (!e.span) return {found: false, pending: false, box: null, rects: []};
  const key = [c.id, e.document_id, e.page, e.span].join("");
  const r = found.get(key);
  if (r) return {...r, pending: false};
  if (r === undefined){
    found.set(key, null);
    findSpan(url, c.id, fkey(c, e.document_id), e.page, e.span).then(x => settle(key, x),
      () => settle(key, {found: false, box: null, rects: [], how: null}));
  }
  return {found: false, pending: true, box: null, rects: []};
}

const HL = `rx="3" fill="rgba(251,179,21,.30)" stroke="#e2a300" stroke-width="1.2" vector-effect="non-scaling-stroke"`;
function marks(c, doc, p, spans, notes){
  return (W, H) => {
    let g = "";
    for (const s of spans){ const l = locate(c, {...s, document_id: doc, page: p}); if (l.found) for (const b of l.rects) g += `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" ${HL}/>`; }
    for (const n of notes){
      const [x, y, w, h] = n.bbox_norm.map((v, k) => v * (k % 2 ? H : W)), r = Math.max(W, H) / 70;
      g += `<g class="fb-region fb-ui" data-note="${n.feedback_id}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="3" vector-effect="non-scaling-stroke"/>`
        + `<circle cx="${x + w}" cy="${y}" r="${r}" fill="${n.draft ? "#e0a100" : "#1765c7"}" stroke="#fff" stroke-width="2" vector-effect="non-scaling-stroke"/>`
        + `<text x="${x + w}" y="${y + r * 0.36}" text-anchor="middle" font-size="${r}" font-weight="700" fill="#fff" font-family="Arial">${n.no}</text></g>`;
    }
    return g;
  };
}

/* opts.spans: evidence on this page [{span}]; opts.crop: the quotation to crop to;
   opts.regions: which feedback regions to draw ("all" | "saved" | "none"); opts.cls: class of the page */
export function page(c, doc, p, opts = {}){
  const notes = regionNotes(c, doc, p, opts.regions || "all");
  const url = pdfUrl(c, doc);
  if (!url) return opts.crop ? "" : `<div class="pdfpage nopdf ${esc(opts.cls || "pg")}" style="aspect-ratio:612 / 792"><div class="pp-msg"><b>${esc(doc)} | ${esc(t("pg.abbr", {p}))}</b><br>${esc(t("pg.noPdf"))}</div></div>`;
  let crop = null;
  if (opts.crop){
    const l = locate(c, {document_id: doc, page: p, span: opts.crop});
    if (!l.found) return "";
    const m = 18;     // margin around the quotation, in points (pdf/locate.js widens it to whole lines)
    crop = l.crop || {x: l.box.x - m, y: l.box.y - m, w: l.box.w + 2 * m, h: l.box.h + 2 * m};
  }
  return placeholder({url, caseId: c.id, docId: doc, fileKey: fkey(c, doc), page: p, cls: opts.cls || "pg", crop, maxH: crop ? 360 : null,
    marks: marks(c, doc, p, opts.spans || [], notes), failText: t("pg.failed")});
}
