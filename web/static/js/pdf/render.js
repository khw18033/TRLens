/* Draws real PDF pages into placeholders.

   The UI builds HTML strings; for a real PDF page it writes a placeholder <div class="pdfpage"> whose
   drawing spec is kept in a registry. Placeholders are drawn only when they come near the screen
   (IntersectionObserver), at most RENDER_AT_ONCE at a time, and at the size they are shown.

   Drawn result: a <canvas> with the page (or only the crop box) and, on top, an <svg class="pg">
   in page coordinates (pdf.js viewport at scale 1, origin top-left, units = PDF points) that holds
   highlights and feedback regions. Feedback reads data-w / data-h of that svg to normalise regions.
   Bitmaps are cached by size within a pixel budget, so re-rendering the HTML costs a copy, not a redraw. */
import { esc } from "../util.js";
import { t } from "../i18n.js";
import { getPage } from "./loader.js";

const RENDER_AT_ONCE = 2;
const CACHE_PIXELS = 24e6;          // about 96 MB of RGBA bitmaps
const MAX_PX_WIDTH = 2400;          // a drawing is never wider than this many device pixels
const STEP = 100;                   // widths are rounded up to this, so nearby sizes share a bitmap

const registry = new Map();         // placeholder key -> spec
let seq = 0;

/* spec: {url, caseId, docId, page, cls, crop: {x,y,w,h}|null, maxH, marks: (W, H) => svg string}
   marks draws highlights and feedback regions once the page size is known. maxH (CSS px) narrows a
   crop that is taller than wide, such as text running up a rotated page, so it is not drawn huge. */
export function placeholder(spec){
  const key = "p" + (++seq);
  registry.set(key, spec);
  const ratio = spec.crop ? `${spec.crop.w} / ${spec.crop.h}` : "612 / 792";
  const cap = spec.crop && spec.maxH ? `;max-width:min(100%,${Math.round(spec.maxH * spec.crop.w / spec.crop.h)}px);margin:0 auto` : "";
  return `<div class="pdfpage ${esc(spec.cls || "")}" data-pk="${key}" data-doc="${esc(spec.docId)}" data-page="${spec.page}" style="aspect-ratio:${ratio}${cap}"></div>`;
}

// ---------------------------------------------------------------- bitmap cache (LRU by pixels)
const cache = new Map();            // key -> canvas
let cachedPixels = 0;
function cacheGet(k){ const c = cache.get(k); if (c){ cache.delete(k); cache.set(k, c); } return c; }
function cachePut(k, cv){
  cache.set(k, cv); cachedPixels += cv.width * cv.height;
  for (const [old, c] of cache){
    if (cachedPixels <= CACHE_PIXELS || old === k) break;
    cache.delete(old); cachedPixels -= c.width * c.height; c.width = c.height = 0;
  }
}

// ---------------------------------------------------------------- limited parallel drawing
const queue = []; let running = 0;
const inflight = new Map();
function limited(key, fn){
  if (inflight.has(key)) return inflight.get(key);
  const p = new Promise((res, rej) => { queue.push({fn, res, rej}); pump(); });
  inflight.set(key, p); p.finally(() => inflight.delete(key)).catch(() => {});
  return p;
}
function pump(){
  while (running < RENDER_AT_ONCE && queue.length){
    const j = queue.shift(); running++;
    j.fn().then(j.res, j.rej).finally(() => { running--; pump(); });
  }
}

// One bitmap of `box` (page coordinates) at pxW device pixels wide.
function bitmap(spec, pg, box, pxW){
  const key = [spec.caseId, spec.docId, spec.page, box.x, box.y, box.w, box.h, pxW].join("|");
  const hit = cacheGet(key);
  if (hit) return Promise.resolve(hit);
  return limited(key, async () => {
    const scale = pxW / box.w;
    const vp = pg.getViewport({scale, offsetX: -box.x * scale, offsetY: -box.y * scale});
    const cv = document.createElement("canvas");
    cv.width = pxW; cv.height = Math.max(1, Math.round(box.h * scale));
    await pg.render({canvas: cv, canvasContext: cv.getContext("2d"), viewport: vp}).promise;
    cachePut(key, cv);
    return cv;
  });
}

/* opt.pxW: draw this many device pixels wide instead of the shown width (printing).
   opt.image: put an <img> (canvas.toDataURL) in place of the canvas, for printing. */
async function draw(el, opt = {}){
  const spec = registry.get(el.dataset.pk);
  if (!spec) return;
  try {
    const pg = await getPage(spec.url, spec.caseId, spec.fileKey || spec.docId, spec.page);
    const v1 = pg.getViewport({scale: 1}), W = v1.width, H = v1.height;
    const box = spec.crop || {x: 0, y: 0, w: W, h: H};
    el.style.aspectRatio = `${box.w} / ${box.h}`;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const cssW = el.clientWidth || 600;
    const pxW = Math.min(MAX_PX_WIDTH, Math.ceil((opt.pxW || cssW * dpr) / STEP) * STEP);
    const src = await bitmap(spec, pg, box, pxW);
    if (!el.isConnected) return;
    if (opt.image){
      const img = new Image();
      img.src = src.toDataURL("image/png"); img.alt = "";
      await img.decode().catch(() => {});
      el.replaceChildren(img);
    } else {
      const cv = document.createElement("canvas");
      cv.width = src.width; cv.height = src.height;
      cv.getContext("2d").drawImage(src, 0, 0);
      el.replaceChildren(cv);
    }
    el.insertAdjacentHTML("beforeend",
      `<svg class="${esc(spec.cls || "pg")}" data-doc="${esc(spec.docId)}" data-page="${spec.page}" data-w="${W}" data-h="${H}" `
      + `viewBox="${box.x} ${box.y} ${box.w} ${box.h}" preserveAspectRatio="none" xmlns="http://www.w3.org/2000/svg" role="img" `
      + `aria-label="${esc(t("pg.aria", {d: spec.docId, p: spec.page}))}">${spec.marks ? spec.marks(W, H) : ""}</svg>`);
    el.classList.add("ready");
  } catch (err){
    console.warn("page render failed", spec.docId, spec.page, err);
    el.classList.add("failed");
    el.innerHTML = `<div class="pp-msg">${esc(spec.failText || "This page could not be displayed.")}</div>`;
  }
}

/* Draws every page placeholder under root now, shown or not, as images. For printing: the print area
   is never on screen (nothing would be drawn lazily) and a canvas may not print in every browser. */
export function drawAllAsImages(root, pxW = 1200){
  const els = [...root.querySelectorAll(".pdfpage[data-pk]")];
  els.forEach(el => { el.dataset.mounted = "1"; io.unobserve(el); });
  return Promise.all(els.map(el => draw(el, {pxW, image: true})));
}

// ---------------------------------------------------------------- mounting
const io = new IntersectionObserver(entries => {
  for (const e of entries) if (e.isIntersecting){ io.unobserve(e.target); draw(e.target); }
}, {rootMargin: "400px"});

function mountAll(){
  const live = new Set();
  document.querySelectorAll(".pdfpage[data-pk]").forEach(el => {
    live.add(el.dataset.pk);
    if (!el.dataset.mounted){ el.dataset.mounted = "1"; io.observe(el); }
  });
  for (const k of registry.keys()) if (!live.has(k)) registry.delete(k);   // placeholders replaced by a re-render
}

// Any HTML update that adds placeholders gets them mounted; no module has to remember to call this.
let scheduled = false;
new MutationObserver(() => {
  if (scheduled) return;
  scheduled = true;
  queueMicrotask(() => { scheduled = false; mountAll(); });
}).observe(document.documentElement, {childList: true, subtree: true});
