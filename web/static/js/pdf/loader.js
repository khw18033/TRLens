// Opens PDFs with the bundled pdf.js (static/vendor/pdfjs, copied by npm run build).
// Everything pdf.js needs is served locally: worker, CMaps, standard fonts, wasm decoders, ICC
// profiles. A missing local path would make some PDFs render wrong or try to fetch from elsewhere.
const V = new URL("../../vendor/pdfjs/", import.meta.url).href;

// Loaded on first use, so the rest of the app still works if pdf.js cannot start.
let libP = null;
function lib(){
  libP ||= import(V + "pdf.min.mjs").then(m => { m.GlobalWorkerOptions.workerSrc = V + "pdf.worker.min.mjs"; return m; });
  return libP;
}

const docs = new Map();   // key "caseId|docId" -> {caseId, task, promise, pages: Map}

// "gw:" URLs are resolved to a blob URL by the app (the gateway's authorized document, pages.js).
let resolver = null;
export function setResolver(fn){ resolver = fn; }
const blobs = new Map();  // key -> blob URL to release

export function getDoc(url, caseId, docId){
  const key = caseId + "|" + docId;
  let d = docs.get(key);
  if (!d){
    d = {caseId, pages: new Map(), task: null};
    d.promise = lib().then(async m => {
      let src = url;
      if (url.startsWith("gw:")){
        if (!resolver) throw new Error("no gateway resolver");
        src = await resolver(url.slice(3));
        blobs.set(key, src);
      }
      d.task = m.getDocument({
        url: src,
        cMapUrl: V + "cmaps/", cMapPacked: true,
        standardFontDataUrl: V + "standard_fonts/",
        wasmUrl: V + "wasm/",
        iccUrl: V + "iccs/",
        isEvalSupported: false,      // never evaluate code from a PDF
        enableXfa: false,
      });
      return d.task.promise.then(pdf => { d.numPages = pdf.numPages; return pdf; });
    });
    d.promise.catch(() => docs.delete(key));   // allow a retry after a failure
    docs.set(key, d);
  }
  return d.promise;
}

/* Page count of a file before upload, read the way a PDF reader does (cross-reference table and page tree).
   Counting "/Type /Page" in the bytes is wrong for compressed object streams (pages hidden: 0) and for
   incrementally saved files (old page objects counted again), as in the test PDFs objstm_301 and
   resaved_160. Throws when pdf.js cannot open the file. `bytes` is handed to the worker: pass a copy. */
export async function countPages(bytes){
  const m = await lib();
  const task = m.getDocument({data: bytes, isEvalSupported: false, enableXfa: false,
    wasmUrl: V + "wasm/", iccUrl: V + "iccs/", cMapUrl: V + "cmaps/", cMapPacked: true, standardFontDataUrl: V + "standard_fonts/"});
  try { return (await task.promise).numPages; }
  finally { task.destroy(); }
}

// Page count pdf.js read from an opened document, or null when it is not open (yet).
/* A quick look at a file before upload: its page count and a few pages of text (first three, middle, last).
   -> {pages, text: {sampled, chars, letters, latin, words, stop}} or text null when pdf.js cannot read the
   pages. Used to warn about a scan without a text layer or a report that is not in English (upload.js). */
const STOP = new Set("the of and to in is for with on that by are as be this from at an or was were which it not have has their its".split(" "));
export async function inspectPdf(bytes, maxPages = 5){
  const m = await lib();
  const task = m.getDocument({data: bytes, isEvalSupported: false, enableXfa: false,
    wasmUrl: V + "wasm/", iccUrl: V + "iccs/", cMapUrl: V + "cmaps/", cMapPacked: true, standardFontDataUrl: V + "standard_fonts/"});
  try {
    const pdf = await task.promise, n = pdf.numPages;
    const want = [...new Set([1, 2, 3, Math.ceil(n / 2), n].filter(p => p >= 1 && p <= n))].slice(0, maxPages);
    const text = {sampled: 0, chars: 0, letters: 0, latin: 0, words: 0, stop: 0};
    try {
      for (const p of want){
        const tc = await (await pdf.getPage(p)).getTextContent();
        const s = tc.items.map(i => i.str || "").join(" ");
        text.sampled++;
        text.chars += s.replace(/\s+/g, "").length;
        text.letters += (s.match(/\p{L}/gu) || []).length;
        text.latin += (s.match(/[A-Za-z]/g) || []).length;
        const words = s.toLowerCase().match(/[a-z]+/g) || [];
        text.words += words.length;
        text.stop += words.filter(w => STOP.has(w)).length;
      }
    } catch (e){ console.warn("pdf.js could not read the text", e); return {pages: n, text: null}; }
    return {pages: n, text};
  } finally { task.destroy(); }
}

/* Warning keys for a file from inspectPdf's text: no text layer (probably a scan), or not English. */
export function textWarnings(text){
  if (!text || !text.sampled) return [];
  if (text.chars / text.sampled < 40) return ["warn.noText"];
  if (text.letters >= 200 && text.latin / text.letters < 0.7) return ["warn.notEnglish"];
  if (text.words >= 80 && text.stop / text.words < 0.06) return ["warn.notEnglish"];
  return [];
}

export function numPages(caseId, docId){ return docs.get(caseId + "|" + docId)?.numPages || null; }

export function getPage(url, caseId, docId, pageNo){
  const d = docs.get(caseId + "|" + docId);
  if (d?.pages.has(pageNo)) return d.pages.get(pageNo);
  const p = getDoc(url, caseId, docId).then(pdf => pdf.getPage(pageNo));
  docs.get(caseId + "|" + docId).pages.set(pageNo, p);
  p.catch(() => docs.get(caseId + "|" + docId)?.pages.delete(pageNo));
  return p;
}

// Frees the documents of every case not in keep (a Set of case ids). Called when the active case changes.
export function retain(keep){
  for (const [key, d] of docs){
    if (keep.has(d.caseId)) continue;
    docs.delete(key);
    d.promise.then(() => d.task?.destroy()).catch(() => {});
    if (blobs.has(key)){ URL.revokeObjectURL(blobs.get(key)); blobs.delete(key); }
  }
}
