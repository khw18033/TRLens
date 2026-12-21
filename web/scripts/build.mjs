// npm run build: copies the parts of pdfjs-dist the app uses into static/vendor/pdfjs/.
// The output is committed (submission rule: build output in the repository), so the app runs
// offline without node_modules. Nothing is bundled or minified by us.
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const SRC = path.join(WEB, "node_modules", "pdfjs-dist");
const OUT = path.join(WEB, "static", "vendor", "pdfjs");

// The legacy build supports older browsers; switch to "build" once the event browser is known.
const BUILD = "legacy/build";
const COPY = [
  [`${BUILD}/pdf.min.mjs`, "pdf.min.mjs"],
  [`${BUILD}/pdf.worker.min.mjs`, "pdf.worker.min.mjs"],
  ["cmaps", "cmaps"],                     // CJK and other predefined CMaps (cMapUrl)
  ["standard_fonts", "standard_fonts"],   // the 14 standard fonts when a PDF does not embed them
  ["iccs", "iccs"],                       // ICC profile for CMYK colours (iccUrl)
  ["LICENSE", "LICENSE"],
  ["package.json", "package.json"],       // keeps name, version and licence next to the files
];
// wasm image decoders (JBIG2, JPEG 2000) and colour management, with their licences.
// quickjs-eval (running JavaScript inside PDFs) is left out: scripting stays disabled.
const WASM = /^(jbig2|openjpeg|qcms)|^LICENSE_(JBIG2|OPENJPEG|QCMS|PDFJS_JBIG2|PDFJS_OPENJPEG|PDFJS_QCMS)$/;

if (!fs.existsSync(SRC)){ console.error("pdfjs-dist is not installed: run npm install first"); process.exit(1); }
fs.rmSync(OUT, {recursive: true, force: true});
fs.mkdirSync(path.join(OUT, "wasm"), {recursive: true});
for (const [from, to] of COPY) fs.cpSync(path.join(SRC, from), path.join(OUT, to), {recursive: true});
for (const f of fs.readdirSync(path.join(SRC, "wasm"))) if (WASM.test(f)) fs.copyFileSync(path.join(SRC, "wasm", f), path.join(OUT, "wasm", f));

const version = JSON.parse(fs.readFileSync(path.join(SRC, "package.json"), "utf8")).version;
let files = 0, bytes = 0;
(function walk(d){ for (const e of fs.readdirSync(d, {withFileTypes: true})){ const p = path.join(d, e.name); if (e.isDirectory()) walk(p); else { files++; bytes += fs.statSync(p).size; } } })(OUT);
console.log(`pdfjs-dist ${version} (${BUILD}) -> static/vendor/pdfjs: ${files} files, ${(bytes / 1048576).toFixed(1)} MB`);
