/* Finds a quotation (supporting_span) on its page of a real PDF, from the pdf.js text layer.

   1. The page text items are joined as pdf.js gives them (spaces are items of their own, line ends are
      hasEOL); every kept character remembers the item and the offset it came from.
   2. Page text and quotation are normalised the same way: NFKC (ligatures ﬁ ﬂ become fi fl), lower case,
      and only letters and digits kept. Dropping spaces, line breaks, hyphens, quotes and dashes makes
      line-end hyphenation, spacing and typographic quote or dash differences irrelevant.
   3. Exact match first.
   4. Otherwise word overlap: a window of the quotation's word count slides over the page words; the
      window sharing the most words wins, and only if it shares at least MIN_OVERLAP of them.
   5. The matched characters are turned into rectangles from the items' transform and width; an item that
      is only partly matched is cut by its share of characters. Rectangles on one line are merged.
   6. Not found: {found: false}. The page the model cited is never swapped for another page.

   Result box and rects are in page coordinates: pdf.js viewport at scale 1 (CropBox, /Rotate applied,
   origin top-left), the same space as the page drawing and bbox_norm. */
import { getPage, getDoc } from "./loader.js";

const MIN_OVERLAP = 0.8;      // share of the quotation's words a near match must contain
const MIN_EXACT_CHARS = 12;   // shorter quotations are too ambiguous to place
const MIN_FUZZY_WORDS = 5;    // word overlap is meaningless on a handful of words

const KEEP = /[\p{L}\p{N}]/u;

// Normalised characters of s, each with its index in s.
function normChars(s){
  const out = [], idx = [];
  for (let i = 0; i < s.length; i++){
    for (const ch of s[i].normalize("NFKC").toLowerCase()){
      if (KEEP.test(ch)){ out.push(ch); idx.push(i); }
    }
  }
  return {text: out.join(""), idx};
}

// Words of the normalised form: runs of kept characters separated by anything else.
// Invisible marks (pdfium's line-end hyphen marks U+0002 and U+FFFE, soft hyphen, zero-width
// characters) join the letters around them: "stage\u0002discharge" is one word.
const INVISIBLE = /[￾­​-‍﻿\u0000-\u0008\u000B\u000C\u000E-\u001F]/g;
// A hyphen followed by a space is a line-end hyphen kept with the line break: "sys- tem" is "system".
function normWords(s){
  return s.replace(INVISIBLE, "").replace(/(\p{L})[-‐‑]\s+(\p{L})/gu, "$1$2").normalize("NFKC").toLowerCase().split(/[^\p{L}\p{N}]+/u).filter(Boolean);
}

/* Page text: items joined into one string with a separator between items, and per kept character
   {item, offset}. Words carry the range of kept characters they cover. */
function pageIndex(items){
  let joined = "";
  const owner = [];                       // joined index -> [item, offset in item.str]
  // pdf.js gives spaces as items of their own and marks line ends with hasEOL, so items are joined
  // as they come, with a line break after an item that ends a line. A word cut by "Hydro", "-",
  // (line end), "logic" must stay one word, so nothing else is put between items.
  items.forEach((it, k) => {
    for (let o = 0; o < it.str.length; o++){ owner.push([k, o]); }
    joined += it.str;
    if (it.hasEOL){ owner.push(null); joined += "\n"; }
  });
  const {text, idx} = normChars(joined);
  const chars = idx.map(i => owner[i]);
  // words: break where the joined string has anything but invisible marks between two kept
  // characters, except a hyphen at a line end ("sys-" + line break + "tem" is "system")
  const joins = gap => {
    const g = gap.replace(INVISIBLE, "");
    return g === "" || /^[-‐‑]\s*\n\s*$/u.test(g);
  };
  const words = [];
  let start = 0;
  for (let i = 1; i <= text.length; i++){
    if (i === text.length || idx[i] !== idx[i - 1] && !joins(joined.slice(idx[i - 1] + 1, idx[i]))){
      words.push({w: text.slice(start, i), from: start, to: i});
      start = i;
    }
  }
  return {text, chars, words};
}

function exact(pg, q){
  if (q.length < MIN_EXACT_CHARS) return null;
  const at = pg.text.indexOf(q);
  return at < 0 ? null : [at, at + q.length];
}

function fuzzy(pg, qWords){
  const n = qWords.length;
  if (n < MIN_FUZZY_WORDS || pg.words.length === 0) return null;
  const need = new Map();
  for (const w of qWords) need.set(w, (need.get(w) || 0) + 1);
  const have = new Map();
  let hits = 0, best = -1, bestAt = 0;
  const add = w => { const h = (have.get(w) || 0) + 1; have.set(w, h); if (h <= (need.get(w) || 0)) hits++; };
  const drop = w => { const h = have.get(w); have.set(w, h - 1); if (h <= (need.get(w) || 0)) hits--; };
  const P = pg.words.map(x => x.w);
  for (let i = 0; i < P.length; i++){
    add(P[i]);
    if (i >= n) drop(P[i - n]);
    if (hits > best){ best = hits; bestAt = Math.max(0, i - n + 1); }
  }
  if (best / n < MIN_OVERLAP) return null;
  // trim the window to its first and last word that belongs to the quotation, then grow it over
  // quotation words still missing from it (an inserted word pushes the last quoted word out)
  let a = bestAt, b = Math.min(P.length, bestAt + n) - 1;
  while (a < b && !need.has(P[a])) a++;
  while (b > a && !need.has(P[b])) b--;
  const used = new Map();
  for (let i = a; i <= b; i++) used.set(P[i], (used.get(P[i]) || 0) + 1);
  const room = w => (need.get(w) || 0) > (used.get(w) || 0);
  const slack = Math.ceil(n * (1 - MIN_OVERLAP));
  for (let k = 0; k < slack && b + 1 < P.length && room(P[b + 1]); k++){ b++; used.set(P[b], (used.get(P[b]) || 0) + 1); }
  for (let k = 0; k < slack && a > 0 && room(P[a - 1]); k++){ a--; used.set(P[a], (used.get(P[a]) || 0) + 1); }
  return [pg.words[a].from, pg.words[b].to];
}

/* Rectangle of characters [o0, o1) of one text item, in viewport coordinates. The item runs along
   its transform's first column from (e, f) for item.width; its height is item.height (font size). */
function itemRect(vp, it, o0, o1){
  const [a, b, c, d, e, f] = it.transform;
  const len = it.str.length || 1;
  const ul = Math.hypot(a, b) || 1, vl = Math.hypot(c, d) || 1;
  const ux = a / ul, uy = b / ul, vx = c / vl, vy = d / vl;
  const h = it.height || vl;
  const x0 = it.width * o0 / len, x1 = it.width * o1 / len;
  const lo = -0.22 * h, hi = 0.9 * h;                  // descender below and ascender above the baseline
  const pts = [[x0, lo], [x1, lo], [x1, hi], [x0, hi]].map(([s, t]) => vp.convertToViewportPoint(e + ux * s + vx * t, f + uy * s + vy * t));
  const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return {x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y};
}

function rectsFor(vp, items, pg, from, to){
  // characters [from, to) of the normalised text -> per item the smallest and largest offset
  const span = new Map();
  for (let i = from; i < to; i++){
    const [k, o] = pg.chars[i];
    const s = span.get(k);
    if (s){ s[0] = Math.min(s[0], o); s[1] = Math.max(s[1], o + 1); } else span.set(k, [o, o + 1]);
  }
  const rects = [...span].filter(([k]) => items[k].width > 0).map(([k, [o0, o1]]) => itemRect(vp, items[k], o0, o1));
  // merge rectangles that sit on the same line and touch or nearly touch
  rects.sort((p, q) => p.y - q.y || p.x - q.x);
  const out = [];
  for (const r of rects){
    const m = out.find(o => Math.abs(o.y + o.h / 2 - (r.y + r.h / 2)) < Math.min(o.h, r.h) / 2 && r.x <= o.x + o.w + o.h * 1.5 && o.x <= r.x + r.w + o.h * 1.5);
    if (m){
      const x = Math.min(m.x, r.x), y = Math.min(m.y, r.y);
      m.w = Math.max(m.x + m.w, r.x + r.w) - x; m.h = Math.max(m.y + m.h, r.y + r.h) - y; m.x = x; m.y = y;
    } else out.push({...r});
  }
  return out;
}

function union(rects){
  const x = Math.min(...rects.map(r => r.x)), y = Math.min(...rects.map(r => r.y));
  return {x, y, w: Math.max(...rects.map(r => r.x + r.w)) - x, h: Math.max(...rects.map(r => r.y + r.h)) - y};
}

// ---------------------------------------------------------------- per page text, cached
const texts = new Map();   // "caseId|docId|page" -> Promise<{vp, items, pg}>
function pageText(url, caseId, docId, pageNo){
  const key = caseId + "|" + docId + "|" + pageNo;
  if (!texts.has(key)){
    const p = getPage(url, caseId, docId, pageNo).then(async page => {
      const vp = page.getViewport({scale: 1});
      const items = usable((await page.getTextContent()).items);
      return {vp, items, pg: pageIndex(items)};
    });
    texts.set(key, p);
    p.catch(() => {});
  }
  return texts.get(key);
}

/* Reads the text of pages 1..n (all pages when n is not known) one after another, so later quotation
   searches on this document are answered from the cache. */
export async function prewarmText(url, caseId, docKey, n){
  if (!n) n = (await getDoc(url, caseId, docKey)).numPages;
  for (let p = 1; p <= n; p++){
    try { await pageText(url, caseId, docKey, p); } catch {}
    await new Promise(r => setTimeout(r, 0));       // let the screen draw in between
  }
}

// The text of one page as read for the quotation search (cached), lines joined; "" when it cannot be read.
export async function pageString(url, caseId, docId, pageNo){
  try { return (await pageText(url, caseId, docId, pageNo)).items.map(it => it.str + (it.hasEOL ? "\n" : "")).join(""); }
  catch { return ""; }
}

// Drops the cached text of every case not in keep (a Set of case ids).
export function retainText(keep){
  for (const k of texts.keys()) if (!keep.has(k.split("|")[0])) texts.delete(k);
}

/* -> Promise<{found, box, rects, how}>; how = "exact" | "near" | null.
   A page that cannot be opened, has no text (a scan) or does not contain the quotation gives found: false. */
export async function findSpan(url, caseId, docId, pageNo, span){
  const none = {found: false, box: null, rects: [], how: null};
  if (!span) return none;
  let t;
  try { t = await pageText(url, caseId, docId, pageNo); } catch { return none; }
  const m = match(t.pg, span);
  if (!m) return none;
  const rects = rectsFor(t.vp, t.items, t.pg, m.from, m.to);
  if (!rects.length) return none;
  const box = union(rects);
  return {found: true, box, rects, how: m.how, crop: cropBox(t.vp, t.items, box)};
}

/* Crop around a quotation for the evidence pictures.
   1. Lines of context: the text items within CROP_MARGIN above or below the quotation that share its
      width (its column) are inside whole, so a justified line after the quotation that runs further
      right than the quotation's own lines is not cut. Items beside the quotation's width (the next
      column, a margin note) are not pulled in: in a two-column report that would double the width
      and shrink the quotation.
   2. Each edge sits halfway between the outermost letters inside and the nearest letters outside on
      that side (at most CROP_PAD beyond them when nothing is near), so it never runs through letters:
      lines are set closer, and columns often further apart, than any fixed padding.
   Kept inside the page. */
const CROP_MARGIN = 18;   // points of context above and below the quotation
const CROP_PAD = 6;       // most points beyond the outermost letters
function cropBox(vp, items, box){
  const m = CROP_MARGIN;
  const rects = items.filter(it => it.str.trim() && it.width > 0).map(it => itemRect(vp, it, 0, it.str.length));
  const bx0 = box.x, bx1 = box.x + box.w;
  const inside = rects.filter(r => r.y < box.y + box.h + m && r.y + r.h > box.y - m && r.x < bx1 && r.x + r.w > bx0);
  let x0 = bx0, y0 = box.y, x1 = bx1, y1 = box.y + box.h;
  for (const r of inside){ x0 = Math.min(x0, r.x); y0 = Math.min(y0, r.y); x1 = Math.max(x1, r.x + r.w); y1 = Math.max(y1, r.y + r.h); }
  const outside = rects.filter(r => !inside.includes(r));
  const rows = outside.filter(r => r.y < y1 && r.y + r.h > y0);            // beside the box
  const cols = outside.filter(r => r.x < x1 && r.x + r.w > x0);            // above or below it
  const edge = (pos, near, dir) => Number.isFinite(near) ? (dir < 0 ? Math.max(pos - CROP_PAD, (near + pos) / 2) : Math.min(pos + CROP_PAD, (near + pos) / 2)) : pos + dir * CROP_PAD;
  const L = edge(x0, Math.max(-Infinity, ...rows.filter(r => r.x + r.w / 2 < x0).map(r => Math.min(r.x + r.w, x0))), -1);
  const R = edge(x1, Math.min(Infinity, ...rows.filter(r => r.x + r.w / 2 > x1).map(r => Math.max(r.x, x1))), 1);
  const T = edge(y0, Math.max(-Infinity, ...cols.filter(r => r.y + r.h / 2 < y0).map(r => Math.min(r.y + r.h, y0))), -1);
  const B = edge(y1, Math.min(Infinity, ...cols.filter(r => r.y + r.h / 2 > y1).map(r => Math.max(r.y, y1))), 1);
  const cx0 = Math.max(0, L), cy0 = Math.max(0, T), cx1 = Math.min(vp.width, R), cy1 = Math.min(vp.height, B);
  return {x: cx0, y: cy0, w: cx1 - cx0, h: cy1 - cy0};
}

// Steps 3 and 4 on an indexed page: {from, to, how} in normalised characters, or null.
function match(pg, span){
  if (!pg.text) return null;
  let how = "exact", r = exact(pg, normChars(span).text);
  if (!r){ how = "near"; r = fuzzy(pg, normWords(span)); }
  return r ? {from: r[0], to: r[1], how} : null;
}

const usable = items => items.filter(it => typeof it.str === "string" && it.transform);

/* The same search without a page drawing, for web/tests/span/run_span_test.mjs (--locator):
   items are getTextContent().items of one page. -> {found, tier, items: [item index...]} */
export function locateSpan(items, span){
  const its = usable(items);
  const pg = pageIndex(its);
  const m = span ? match(pg, span) : null;
  if (!m) return {found: false, tier: null, items: []};
  const used = new Set();
  for (let i = m.from; i < m.to; i++) used.add(items.indexOf(its[pg.chars[i][0]]));
  return {found: true, tier: m.how, items: [...used]};
}

// For tests in the browser console and the scratch scripts.
export const _internal = {normChars, normWords, pageIndex, exact, fuzzy};
