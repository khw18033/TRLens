// Mock mode only (no PDF): draws a mock page as SVG and "locates" a quotation on it, with the same
// shape as the real search in locate.js: locate(doc, page, span) -> {found, box}, and a page
// drawing whose coordinates are PDF points (612 x 792), shared by crops and feedback regions.
import { esc, hash } from "../util.js";
import { t } from "../i18n.js";

export const PW = 612, PH = 792, SVGNS = "http://www.w3.org/2000/svg";

// Spans the mock pretends not to find, to show the "location not found" fallback.
const MOCK_UNLOCATABLE = new Set(["D001:40"]);

function rng(seed){ let x = seed || 1; return () => ((x = Math.imul(x ^ x >>> 15, 2246822507) ^ Math.imul(x ^ x >>> 13, 3266489909), (x >>>= 0) / 4294967296)); }
function wrap(text, n){ const out = []; let line = ""; for (const w of text.split(/\s+/)){ if ((line + " " + w).trim().length > n){ out.push(line.trim()); line = w; } else line += " " + w; } if (line.trim()) out.push(line.trim()); return out; }

function mockBox(doc, page, span){
  const lines = wrap(span, 86);
  const y = 150 + (hash(doc + ":" + page + ":" + span) % 420);
  return {x: 50, y: y - 12, w: 512, h: lines.length * 14 + 10, lines, ty: y};
}

export function locate(doc, page, span){
  if (!span) return {found: false, box: null};
  if (MOCK_UNLOCATABLE.has(doc + ":" + page)) return {found: false, box: null};
  return {found: true, box: mockBox(doc, page, span)};
}

/* opts.spans: [{span}] quotations on this page (highlighted when located)
   opts.crop:  a quotation; the viewBox is cut to its box
   opts.notes: [{feedback_id, bbox_norm, no, draft}] feedback regions to draw
   opts.title: running header text */
export function pageSVG(doc, pageNo, {spans = [], crop = null, cls = "pg", notes = [], title = ""} = {}){
  const R = rng(hash(doc) + pageNo * 7919);
  const boxes = spans.filter(s => s.span).map(s => ({...mockBox(doc, pageNo, s.span), found: locate(doc, pageNo, s.span).found}));
  let g = `<rect width="${PW}" height="${PH}" fill="#fff"/>`;
  g += `<text x="56" y="44" font-size="8" fill="#9aa0a6" font-family="Arial">${esc(String(title).slice(0, 90))}</text><line x1="56" y1="52" x2="556" y2="52" stroke="#d6d9dd" stroke-width=".8"/>`;
  if (pageNo % 5 === 1) g += `<rect x="56" y="78" width="${200 + R()*120}" height="11" rx="2" fill="#3c4043"/>`;
  let y = pageNo % 5 === 1 ? 112 : 80, para = 0;
  const figAt = (pageNo % 4 === 2) ? 430 : -1;
  while (y < 740){
    if (boxes.some(b => y > b.y - 2 && y < b.y + b.h + 8)){ y += 14; continue; }
    if (figAt > 0 && y > figAt && y < figAt + 150){
      if (y < figAt + 14) g += `<rect x="96" y="${figAt}" width="420" height="130" fill="#eef1f5" stroke="#d6d9dd"/><polyline points="110,${figAt+110} 170,${figAt+80} 230,${figAt+95} 300,${figAt+40} 370,${figAt+70} 440,${figAt+30} 500,${figAt+55}" fill="none" stroke="#9fb3d9" stroke-width="2"/>`;
      y += 14; continue;
    }
    para++;
    const last = para % 7 === 0;
    g += `<rect x="${para%7===1?72:56}" y="${y-7}" width="${last?120+R()*200:(para%7===1?484:470+R()*30)}" height="6" rx="1.5" fill="#cfd3d8"/>`;
    y += last ? 24 : 14;
  }
  for (const b of boxes){
    if (b.found) g += `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="3" fill="rgba(251,179,21,.30)" stroke="#e2a300" stroke-width="1.2"/>`;
    b.lines.forEach((ln, i) => { g += `<text x="56" y="${b.ty + i*14}" font-size="10.3" fill="#202124" font-family="Georgia,'Times New Roman',serif">${esc(ln)}</text>`; });
  }
  for (const n of notes){
    const [x, yy, w, h] = n.bbox_norm.map((v, k) => v * (k % 2 ? PH : PW));
    g += `<g class="fb-region fb-ui" data-note="${n.feedback_id}"><rect x="${x}" y="${yy}" width="${w}" height="${h}" rx="3"/><circle cx="${x+w}" cy="${yy}" r="11" fill="${n.draft?"#e0a100":"#1765c7"}" stroke="#fff" stroke-width="2"/><text x="${x+w}" y="${yy+4}" text-anchor="middle" font-size="11" font-weight="700" fill="#fff" font-family="Arial">${n.no}</text></g>`;
  }
  g += `<text x="306" y="768" text-anchor="middle" font-size="8" fill="#9aa0a6" font-family="Arial">${pageNo}</text>`;
  let vb = `0 0 ${PW} ${PH}`;
  if (crop){ const b = mockBox(doc, pageNo, crop); vb = `36 ${Math.max(0, b.y - 24)} 540 ${b.h + 48}`; }
  return `<svg class="${cls}" data-doc="${esc(doc)}" data-page="${pageNo}" data-w="${PW}" data-h="${PH}" viewBox="${vb}" xmlns="${SVGNS}" role="img" aria-label="${esc(t("pg.aria", {d: doc, p: pageNo}))}">${g}</svg>`;
}
