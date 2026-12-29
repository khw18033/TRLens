// Browser test of the whole screen against the fake gateway. Node 22+, no npm packages:
// headless Chrome is driven through the DevTools protocol. It starts the TRLens server and the fake
// gateway itself, with a temporary data and reports folder.
//
//   node web/tests/e2e.mjs [--chrome <path>] [--only samples,live,roles,review,reports,accounts] [--keep]
//
// Pass: every check below, no uncaught page error, and no request to a host other than the TRLens server
// and the (fake) gateway.
import { spawn, spawnSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync, readFileSync, existsSync, readdirSync, copyFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(here, ".."), ROOT = resolve(WEB, "..");
const FIX = join(ROOT, "samples");
const args = Object.fromEntries(process.argv.slice(2).reduce((a, x, i, all) => { if (x.startsWith("--")) a.push([x.slice(2), all[i + 1] && !all[i + 1].startsWith("--") ? all[i + 1] : "1"]); return a; }, []));
const CHROME = args.chrome || ["C:/Program Files/Google/Chrome/Application/chrome.exe", "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/usr/bin/google-chrome", "/usr/bin/chromium", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find(existsSync);
const PY = [join(WEB, ".venv", "Scripts", "python.exe"), join(WEB, ".venv", "bin", "python")].find(existsSync) || "python";
const ONLY = args.only ? new Set(args.only.split(",")) : null;
const APP_PORT = 18090, GW_PORT = 18081, SAMPLE_PORT = 18092, ACCT_PORT = 18093;
const sleep = ms => new Promise(r => setTimeout(r, ms));

// ------------------------------------------------------------------------------ servers
const tmp = mkdtempSync(join(tmpdir(), "trlens-e2e-"));
writeFileSync(join(tmp, "config.json"), JSON.stringify({gateway_url: `http://127.0.0.1:${GW_PORT}`,
  data_dir: join(tmp, "data"), reports_dir: join(tmp, "reports"), fixtures_dir: FIX}));
const procs = [];
function run(cmd, argv, env = {}){
  const p = spawn(cmd, argv, {cwd: WEB, env: {...process.env, ...env}, stdio: ["ignore", "pipe", "pipe"]});
  let log = ""; p.stdout.on("data", d => log += d); p.stderr.on("data", d => log += d);
  p.log = () => log; procs.push(p); return p;
}
async function waitHttp(url, ms = 20000){
  const end = Date.now() + ms;
  for (;;){ try { if ((await fetch(url)).ok) return; } catch {} if (Date.now() > end) throw new Error("no answer: " + url); await sleep(200); }
}
const link = run(PY, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(APP_PORT)], {TRLENS_SETTINGS: join(tmp, "config.json")});
// The TRLens server sends to the gateway's POST /stage2/v1/assess without sign-in (--open: no session needed).
const gw = run(PY, [join(here, "fake_gateway.py"), "--port", String(GW_PORT), "--tick", "1.2", "--open"]);
const BASE = `http://127.0.0.1:${APP_PORT}/`;
// a second TRLens server in sample mode (scripts/start_sample.sh sets TRLENS_SAMPLES=1), with its own store
writeFileSync(join(tmp, "config_sample.json"), JSON.stringify({gateway_url: "", data_dir: join(tmp, "sdata"),
  reports_dir: join(tmp, "sreports"), fixtures_dir: FIX}));
const linkSample = run(PY, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(SAMPLE_PORT)],
  {TRLENS_SETTINGS: join(tmp, "config_sample.json"), TRLENS_SAMPLES: "1"});
const SBASE = `http://127.0.0.1:${SAMPLE_PORT}/`;
// a third TRLens server with accounts "server" and its own store; the first administrator is made first,
// as on a real server (python -m app.accounts create-admin)
const ACCT_PW = "e2e password 123";
writeFileSync(join(tmp, "config_accounts.json"), JSON.stringify({gateway_url: `http://127.0.0.1:${GW_PORT}`, accounts: "server",
  data_dir: join(tmp, "adata"), reports_dir: join(tmp, "areports"), fixtures_dir: FIX}));
const made = spawnSync(PY, ["-m", "app.accounts", "create-admin", "--email", "admin@example.org", "--name", "Admin", "--password-stdin"],
  {cwd: WEB, input: ACCT_PW + "\n", env: {...process.env, TRLENS_SETTINGS: join(tmp, "config_accounts.json")}, encoding: "utf8"});
if (made.status !== 0) console.error("create-admin failed:", made.stdout, made.stderr);
const linkAcct = run(PY, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(ACCT_PORT)],
  {TRLENS_SETTINGS: join(tmp, "config_accounts.json")});
const ABASE = `http://127.0.0.1:${ACCT_PORT}/`;

// ------------------------------------------------------------------------------ minimal CDP client
async function launch(){
  const profile = mkdtempSync(join(tmpdir(), "trlens-e2e-chrome-"));
  const proc = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-component-update",
    "--disable-sync", "--no-sandbox", "--window-size=1400,1000", "about:blank"], {stdio: ["ignore", "ignore", "pipe"]});
  const ws = await new Promise((ok, fail) => {
    let buf = "";
    proc.stderr.on("data", d => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) ok(m[1]); });
    proc.on("exit", c => fail(new Error("chrome exited " + c + "\n" + buf)));
    setTimeout(() => fail(new Error("chrome did not start\n" + buf)), 20000);
  });
  procs.push(proc);
  return {ws, profile};
}
class Cdp {
  constructor(url){ this.url = url; this.id = 0; this.wait = new Map(); this.handlers = []; }
  open(){ return new Promise((ok, fail) => {
    this.sock = new WebSocket(this.url);
    this.sock.onopen = () => ok(); this.sock.onerror = e => fail(e);
    this.sock.onmessage = ev => {
      const m = JSON.parse(ev.data);
      if (m.id && this.wait.has(m.id)){ const w = this.wait.get(m.id); this.wait.delete(m.id); m.error ? w.fail(new Error(m.error.message)) : w.ok(m.result); }
      else if (m.method) for (const h of this.handlers) h(m);
    };
  }); }
  send(method, params = {}, sessionId){ const id = ++this.id; this.sock.send(JSON.stringify({id, method, params, sessionId})); return new Promise((ok, fail) => this.wait.set(id, {ok, fail})); }
  on(h){ this.handlers.push(h); }
  close(){ try { this.sock.close(); } catch {} }
}

// ------------------------------------------------------------------------------ test helpers
const results = [], errors = [], hosts = new Set();
let cdp, s;
const send = (m, p) => cdp.send(m, p, s);
async function ev(expr){
  const r = await send("Runtime.evaluate", {expression: expr, awaitPromise: true, returnByValue: true});
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
}
async function until(expr, ms, what){
  const end = Date.now() + ms;
  for (;;){ const v = await ev(expr).catch(() => null); if (v) return v; if (Date.now() > end) throw new Error("timeout: " + what); await sleep(100); }
}
// TTO officer mode opens only with the officer PIN (role.js), never from the address: "role=tto" in a
// path here means "open the page, then switch with the PIN through the screen".
const PIN = readFileSync(join(WEB, "static", "js", "config.js"), "utf8").match(/TTO_PIN = "(\w+)"/)[1];
async function open(path){
  const want = /role=tto/.test(path) ? "tto" : /role=developer/.test(path) ? "developer" : null;
  await send("Page.navigate", {url: BASE + path});
  await until(`document.readyState === "complete" && !!document.getElementById("queue")`, 15000, "page load");
  await sleep(600);
  if (want && await ev(`document.body.dataset.role`) !== want) await switchRole(want);
  // the list of assessments is folded by default: open it, as a user would
  await ev(`(() => { const b = document.getElementById("qToggle"); if (b && b.getAttribute("aria-expanded") !== "true") b.click(); return true; })()`);
}
async function switchRole(want, pin = PIN){
  await click("#roleBtn");
  if (want === "tto"){
    await until(`document.getElementById("pinDlg").open`, 3000, "PIN dialog");
    await ev(`document.getElementById("pinIn").value = ${JSON.stringify(pin)}; document.getElementById("pinForm").requestSubmit(); true`);
  }
  await until(`document.body.dataset.role === ${JSON.stringify(want)}`, 3000, "role " + want);
  await sleep(300);
}
const click = sel => ev(`(() => { const e = document.querySelector(${JSON.stringify(sel)}); if (!e) throw new Error("no element ${sel.replace(/"/g, "'")}"); e.click(); return true; })()`);
const text = sel => ev(`document.querySelector(${JSON.stringify(sel)})?.innerText || ""`);
const api = async (method, path, body) => { const r = await fetch(BASE + path.replace(/^\//, ""), {method, headers: body ? {"Content-Type": "application/json"} : {}, body: body ? JSON.stringify(body) : undefined}); return r.status === 204 ? null : r.json(); };
async function check(name, fn){
  try { await fn(); results.push([name, true]); console.log("ok   -", name); }
  catch (e){ results.push([name, false, e.message]); console.log("FAIL -", name, "\n       ", e.message); }
}
const assert = (cond, msg) => { if (!cond) throw new Error(msg); };
async function setFiles(paths){
  const {result} = await send("Runtime.evaluate", {expression: `document.getElementById("file")`});
  await send("DOM.setFileInputFiles", {objectId: result.objectId, files: paths});
}
const viewerDocPage = () => ev(`(() => { const p = document.querySelector("#vPage .pdfpage"); return p ? p.dataset.doc + "|" + p.dataset.page : null; })()`);

// ------------------------------------------------------------------------------ run
let exitCode = 1;
try {
  await waitHttp(BASE + "api/settings"); await waitHttp(`http://127.0.0.1:${GW_PORT}/health/live`);
  if (!CHROME) throw new Error("no Chrome or Edge found (--chrome <path>)");
  const {ws} = await launch();
  cdp = new Cdp(ws); await cdp.open();
  const {targetId} = await cdp.send("Target.createTarget", {url: "about:blank"});
  ({sessionId: s} = await cdp.send("Target.attachToTarget", {targetId, flatten: true}));
  cdp.on(m => {
    if (m.sessionId !== s) return;
    if (m.method === "Network.requestWillBeSent"){
      const u = m.params.request.url;
      if (!/^(data|blob|about|chrome|devtools):/.test(u)) hosts.add(new URL(u).host);
    } else if (m.method === "Runtime.exceptionThrown") errors.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  });
  for (const d of ["Page", "Runtime", "Network", "DOM"]) await send(d + ".enable");

  // - live flow against the fake gateway
  let liveId = null;
  if (!ONLY || ONLY.has("live") || ONLY.has("review") || ONLY.has("reports")){
    await open("?role=developer&lang=en");
    await check("live: no team ID or access code on the screen; the gateway panel shows the TRLens server reaches it", async () => {
      assert(await ev(`!document.querySelector("#session input") && document.body.dataset.src === "live"
        && getComputedStyle(document.querySelector(".sample-row")).display === "none" && document.getElementById("dataBadge").hidden`), "sign-in or sample controls shown");
      await until(`/Reachable/.test(document.getElementById("session").innerText)`, 8000, "gateway reachable");
    });
    await check("gateway: its configuration (GET /stage2/v1/config) is read and shown; limits and criteria come from it", async () => {
      await until(`/Gateway configuration/.test(document.getElementById("session").innerText)`, 8000, "configuration line");
      const line = await text("#session .gw-cfg");
      assert(/1\.0\.0-fake/.test(line) && /12 criteria/.test(line) && /up to 3 PDFs/.test(line), line);
      const cfg = await ev(`(async () => { const st = await import("/static/js/state.js"); return JSON.stringify({n: st.S.gw.cfg?.criteria?.length, d: st.S.gw.cfg?.max_documents}); })()`);
      assert(cfg === '{"n":12,"d":3}', cfg);
    });
    await check("upload: a scan without text and a non-English PDF are flagged at once, and can still be started", async () => {
      // drafts are removed even when a step fails, so later checks start from an empty list
      const clearDrafts = async () => {
        for (let i = 0; i < 6 && await ev(`!!document.querySelector("#draftList [data-rmd]")`); i++) await click(`#draftList [data-rmd]`);
        await until(`document.querySelectorAll("#draftList .qitem").length === 0`, 3000, "drafts removed");
      };
      try {
        await setFiles([join(WEB, "tests", "pdfs", "scanned.pdf"), join(WEB, "tests", "pdfs", "non_english.pdf")]);
        await until(`document.querySelectorAll("#draftList .qitem.draft").length === 2 && document.querySelectorAll("#draftList .warnline").length === 2`, 15000, "two warnings");
        const lines = await ev(`[...document.querySelectorAll("#draftList .qitem.draft")].map(q => q.innerText.replace(/\\s+/g, " ")).join(" | ")`);
        assert(/scanned\.pdf.*Little or no text/.test(lines) && /non_english\.pdf.*not look like an English/.test(lines), lines);
        assert(await ev(`!document.getElementById("startWarn").hidden && !document.getElementById("startBtn").disabled`), "start blocked or no summary");
        await clearDrafts();
        assert(await ev(`document.getElementById("startWarn").hidden`), "summary stays after the drafts are removed");
        await setFiles([join(FIX, "leak-sensor-bench-test.pdf")]);
        await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 8000, "draft");
        assert(await ev(`document.querySelectorAll("#draftList .warnline").length === 0`), "an English text PDF is flagged");
      } finally {
        await clearDrafts().catch(() => {});
      }
    });
    await check("live: two PDFs as one technology, no sign-in, queued -> running -> completed TRL 4", async () => {
      await setFiles([join(FIX, "leak-sensor-bench-test.pdf"), join(FIX, "leak-sensor-site-plan.pdf")]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 2`, 8000, "draft rows");
      // two PDFs: the screen asks how to assess them, each on its own by default; these two are one technology
      assert(!(await ev(`document.getElementById("batchBox").hidden`)), "no choice shown for two PDFs");
      assert(await ev(`document.querySelector('#batchBox input[value="separate"]').checked`), "default is not 'separately'");
      await click(`#batchBox input[value="together"]`);
      await until(`!document.getElementById("startBtn").disabled`, 5000, "start enabled");
      await click("#startBtn");
      await until(`/Assessing the report/.test(document.getElementById("result").innerText)`, 8000, "progress");
      await until(`/TRL 4/.test(document.getElementById("result").innerText)`, 20000, "result");
      const cases = (await api("GET", "/api/cases")).cases, c = cases[cases.length - 1];
      liveId = c.id;
      assert(c.status === "completed" && c.uploaded_by === "developer", "stored " + c.status);
      assert(/^[0-9a-f]{32}$/.test(c.job_id) && !c.link_error, "job " + c.job_id);
      assert(JSON.stringify(c.documents.map(d => d.document_id)) === '["leak-sensor-bench-test","leak-sensor-site-plan"]', "doc ids");
    });
    await check("live: evidence opens the uploaded copy of the right PDF", async () => {
      await click(`[data-open="SITE"][data-i="0"]`);
      await until(`document.getElementById("viewer").open`, 3000, "viewer");
      assert(await viewerDocPage() === "leak-sensor-site-plan|1", await viewerDocPage());
      await until(`document.querySelector("#vPage .pdfpage.ready")`, 15000, "drawn");
      await click("#vClose");
    });
    await check("live: a gateway error is shown as such, with a new-request button", async () => {
      const tmpPdf = join(tmp, "stall [fixture:error].pdf"); copyFileSync(join(WEB, "tests", "pdfs", "ok_short.pdf"), tmpPdf);
      await setFiles([tmpPdf]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 8000, "draft");
      await click("#startBtn");
      await until(`/assessment server could not complete/.test(document.getElementById("result").innerText)`, 20000, "error screen");
      assert(/SERVICE_INTERRUPTED/.test(await text("#result")), "code");
      assert(await ev(`!!document.querySelector("#result [data-new]")`), "no new-request button");
      assert(!/TRL\s*\d/.test(await text("#result")), "TRL shown");
    });
    for (const [fx, title, re] of [["abstained", "Not determined", /insufficient evidence/], ["failed", "assessment failed", /ASSESSMENT_FAILED/]]){
      await check(`live: ${fx} is its own screen with no TRL number`, async () => {
        const pdf = join(tmp, `case [fixture:${fx}].pdf`); copyFileSync(join(WEB, "tests", "pdfs", "ok_short.pdf"), pdf);
        await setFiles([pdf]);
        await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 8000, "draft");
        await click("#startBtn");
        await until(`${JSON.stringify(title.toLowerCase())} && document.getElementById("result").innerText.toLowerCase().includes(${JSON.stringify(title.toLowerCase())})`, 20000, fx + " screen");
        const res = await text("#result");
        assert(re.test(res), "detail missing"); assert(!/TRL\s*\d/.test(res), "a TRL number is shown");
      });
    }
    {
      await check("live: solar-pump gives TRL 6 and the C06 quotation is located on page 4", async () => {
        await setFiles([join(FIX, "solar-pump-report.pdf")]);
        await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 15000, "draft");
        await click("#startBtn");
        await until(`/TRL 6/.test(document.getElementById("result").innerText)`, 20000, "TRL 6");
        try { await until(`[...document.querySelectorAll("#evidence .lv.open .evblock")].some(b => b.querySelector(".crop") && /page 4/.test(b.innerText))`, 40000, "crop on p.4"); }
        catch (e){ throw new Error(e.message + " | " + await ev(`(async () => JSON.stringify({open: [...document.querySelectorAll("#evidence .lv.open .lvname")].map(x => x.textContent),
          blocks: [...document.querySelectorAll("#evidence .lv.open .evblock")].slice(0, 4).map(b => b.innerText.replace(/\s+/g, " ").slice(0, 160)),
          docs: (await import("/static/js/state.js")).active()?.docs}))()`)); }
      });
    }
    await check("live: a criterion not met shows the documents that would show it, and the next level", async () => {
      await until(`!!document.querySelector("#evidence .need-next")`, 8000, "next-step line in the gaps box");
      const nx = await text("#evidence .need-next");
      assert(/To reach TRL 7/.test(nx) && /TRLens guidance/.test(nx), nx);
      await ev(`document.querySelector("#evidence .need-next [data-goto]").click(); true`);
      await until(`!!document.querySelector("#evidence .need .need-doc")`, 4000, "guidance under the criterion");
    });
    await check("live: an answer the contract does not define (HTTP 500) offers the same request again", async () => {
      const tmpPdf = join(tmp, "once [http-500].pdf"); copyFileSync(join(WEB, "tests", "pdfs", "ok_short.pdf"), tmpPdf);
      await setFiles([tmpPdf]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 8000, "draft");
      await click("#startBtn");
      await until(`/was not started/.test(document.getElementById("result").innerText)`, 15000, "not-sent screen");
      assert(/HTTP 500/.test(await text("#result")), "HTTP 500 not shown");
      assert(await ev(`!!document.querySelector("#result [data-same]")`), "no same-request button");
      assert(await ev(`!!document.querySelector("#result [data-new]")`), "no new-request button");
      await click("#result [data-same]");
      await until(`/TRL 6/.test(document.getElementById("result").innerText)`, 20000, "sent again with the same key and finished");
    });
    await check("live: a gateway error with retryable false still offers a new assessment", async () => {
      const tmpPdf = join(tmp, "final [error-not-retryable].pdf"); copyFileSync(join(WEB, "tests", "pdfs", "ok_short.pdf"), tmpPdf);
      await setFiles([tmpPdf]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 1`, 8000, "draft");
      await click("#startBtn");
      await until(`/assessment server could not complete/.test(document.getElementById("result").innerText)`, 20000, "error screen");
      assert(/will not help/.test(await text("#result")), "retryable false not shown");
      assert(await ev(`!!document.querySelector("#result [data-new]")`), "no new-request button");
      assert(!/TRL\s*\d/.test(await text("#result")), "TRL shown");
    });
    await check("upload: several PDFs are assessed one by one by default (one case and one job per PDF)", async () => {
      const before = (await api("GET", "/api/cases")).cases.length;
      const pdfs = ["multi_a.pdf", "multi_b.pdf", "multi_c.pdf", "ok_short.pdf"].map(f => join(WEB, "tests", "pdfs", f));
      await setFiles(pdfs);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 4`, 8000, "draft");
      assert(/Start 4 assessments/.test(await text("#startBtn")), "start label: " + await text("#startBtn"));
      await click(`#batchBox input[value="together"]`);
      assert(await ev(`document.getElementById("startBtn").disabled`), "4 PDFs together allowed (limit 3)");
      assert(/Up to 3 PDFs/.test(await text("#startHint")), "no limit message: " + await text("#startHint"));
      await click(`#batchBox input[value="separate"]`);
      await click("#startBtn");
      await until(`document.querySelectorAll("#draftList .qitem").length === 0`, 20000, "draft emptied");
      const cases = (await api("GET", "/api/cases")).cases.slice(before);
      assert(cases.length === 4, "cases " + cases.length);
      assert(cases.every(c => c.documents.length === 1), "a case holds more than one PDF: " + cases.map(c => c.documents.length));
      assert(new Set(cases.map(c => c.idempotency_key)).size === 4, "the jobs share a key");
    });
    await check("upload: a PDF refused with 429 is sent again after Retry-After, and the next PDF follows", async () => {
      const before = (await api("GET", "/api/cases")).cases.length;
      const busy = join(tmp, "busy [http-429].pdf"); copyFileSync(join(WEB, "tests", "pdfs", "multi_a.pdf"), busy);
      await setFiles([busy, join(WEB, "tests", "pdfs", "multi_b.pdf")]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 2`, 8000, "draft");
      await click("#startBtn");
      await until(`document.querySelectorAll("#draftList .qitem").length === 0`, 20000, "draft emptied");
      const cases = (await api("GET", "/api/cases")).cases.slice(before);
      assert(cases.length === 2, "cases " + cases.length);
      const end = Date.now() + 30000;
      let now = cases;
      while (Date.now() < end && !now.every(c => c.status === "completed")){ await sleep(300); now = (await api("GET", "/api/cases")).cases.slice(before); }
      assert(now.every(c => c.status === "completed" && !c.link_error), "not assessed: " + JSON.stringify(now.map(c => [c.status, c.link_error])));
    });
  }

  // - roles and review
  if (!ONLY || ONLY.has("roles") || ONLY.has("review") || ONLY.has("reports")){
    await check("list: folded by default with a count, opens and folds again", async () => {
      await open("?role=tto&lang=en");                       // TTO mode through the PIN; it stays on reload in this tab
      await ev(`localStorage.removeItem("trlens.listOpen"); true`);
      await send("Page.reload", {}); await until(`!!document.getElementById("qToggle") && /[0-9]/.test(document.getElementById("qToggle").textContent)`, 15000, "toggle");
      assert(await ev(`document.getElementById("queue").hidden`), "list not folded");
      assert(await ev(`document.getElementById("ttoTools").hidden`), "filters shown while the list is folded");
      await click("#qToggle");
      assert(!(await ev(`document.getElementById("queue").hidden`)), "list did not open");
      await click("#qToggle");
      assert(await ev(`document.getElementById("queue").hidden`), "list did not fold");
    });
    await check("roles: the developer screen has no review, feedback or reports", async () => {
      await open("?role=developer&lang=en");
      assert(await ev(`document.getElementById("review").hidden`), "review visible");
      assert(await ev(`document.getElementById("stepActions").hidden`), "actions visible");
      assert(await ev(`getComputedStyle(document.getElementById("notesBtn")).display === "none"`), "feedback button visible");
      assert(await ev(`document.querySelectorAll(".rv-ev").length === 0`), "verification controls visible");
      assert(await ev(`document.getElementById("ttoTools").hidden`), "TTO tools visible");
    });
    await check("roles: no toggle; a wrong PIN keeps the developer screen, the right PIN opens TTO mode, the button goes back", async () => {
      await open("?role=developer&lang=en");
      assert(await ev(`document.querySelectorAll("button[data-role]").length === 0`), "old role toggle still there");
      assert(/TTO officer/.test(await text("#roleBtn")), "button: " + await text("#roleBtn"));
      await click("#roleBtn");
      await until(`document.getElementById("pinDlg").open`, 3000, "PIN dialog");
      await ev(`document.getElementById("pinIn").value = "0000"; document.getElementById("pinForm").requestSubmit(); true`);
      await sleep(200);
      assert(await ev(`document.getElementById("pinDlg").open`), "dialog closed on a wrong PIN");
      assert(/not correct/.test(await text("#pinErr")), "no wrong-PIN message");
      assert(await ev(`document.body.dataset.role`) === "developer", "wrong PIN opened TTO mode");
      await ev(`document.getElementById("pinIn").value = ${JSON.stringify(PIN)}; document.getElementById("pinForm").requestSubmit(); true`);
      await until(`document.body.dataset.role === "tto"`, 3000, "TTO mode");
      assert(/TTO mode/.test(await text("#roleBtn")) && /Exit/.test(await text("#roleBtn")), "button in TTO mode: " + await text("#roleBtn"));
      await open("?lang=en");
      assert(await ev(`document.body.dataset.role`) === "tto", "TTO mode not kept on reload in the same tab");
      await switchRole("developer");
      assert(/TTO officer/.test(await text("#roleBtn")), "button after exit");
      await send("Page.navigate", {url: BASE + "?role=tto&lang=en"});
      await until(`document.readyState === "complete" && !!document.getElementById("queue")`, 15000, "page load"); await sleep(600);
      assert(await ev(`document.body.dataset.role`) === "developer", "?role=tto in the address opened TTO mode");
    });
    await check("roles: the TTO sees every assessment, with uploader and review columns", async () => {
      await open("?role=tto&lang=en");
      const rows = await ev(`document.querySelectorAll("#queue .qrow").length`);
      assert(rows >= 3, "rows " + rows);
      assert(/Developer/.test(await text("#queue")), "uploader column");
    });
    await check("roles: the TTO can upload too, and the case is marked as uploaded by the TTO", async () => {
      await setFiles([join(FIX, "leak-sensor-bench-test.pdf"), join(FIX, "leak-sensor-site-plan.pdf")]);
      await until(`document.querySelectorAll("#draftList .qitem.draft").length === 2`, 8000, "draft");
      await click(`#batchBox input[value="together"]`);
      await click("#startBtn");
      await until(`/TRL 4/.test(document.getElementById("result").innerText)`, 20000, "result");
      const cases = (await api("GET", "/api/cases")).cases;
      assert(cases[cases.length - 1].uploaded_by === "tto", "uploaded_by");
      assert(await ev(`!document.getElementById("review").hidden`), "review card hidden after TTO upload");
    });
  }
  if ((!ONLY || ONLY.has("review") || ONLY.has("reports")) && liveId){
    await check("tto: progress bar under the top bar, N jumps to the next unverified evidence, document summary", async () => {
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.S.activeId = ${JSON.stringify(liveId)}; st.render(); return true; })()`);
      await sleep(400);
      assert(await ev(`!document.getElementById("ttoBar").hidden`), "no progress bar");
      assert(/Evidence 0\/\d+/.test(await text("#ttoBar")) && /Decision:\s+not yet/.test(await text("#ttoBar")), await text("#ttoBar"));
      await ev(`document.activeElement?.blur(); document.dispatchEvent(new KeyboardEvent("keydown", {key: "n", bubbles: true})); true`);
      // the flashing block and its focused verdict button; read at once (a later render may move the focus)
      await until(`!!document.querySelector(".evblock.flash [data-rv-eid]") && (window.__eid = document.activeElement?.closest(".rv-ev")?.dataset.rvEid || window.__eid, !!window.__eid)`, 4000, "focus on the first unverified evidence");
      const eid = await ev(`window.__eid`);
      assert(eid === "BENCH-E1", "first unverified: " + eid);
      await until(`document.querySelectorAll("#docSum .ds-doc").length === 2 && !/Looking for the abstract/.test(document.getElementById("docSum").innerText)`, 15000, "summary of two PDFs");
      const ds = await text("#docSum");
      assert(/leak-sensor-bench-test/.test(ds) && /leak-sensor-site-plan/.test(ds) && /quotations on/.test(ds), ds.slice(0, 300));
      assert(/Topic \(frequent terms\)/.test(ds), "no topic line");
      await click(`#docSum .pgchip`);
      await until(`document.getElementById("viewer").open`, 3000, "cited page opens");
      await click("#vClose");
    });
    await check("review: verify evidence, record a different TRL, finish; kept after reload", async () => {
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.S.activeId = ${JSON.stringify(liveId)}; st.render(); return true; })()`);
      await sleep(400);
      await click(`[data-rv="ev"][data-eid="BENCH-E1"][data-v="confirmed"]`);
      await click(`[data-rv="ev"][data-eid="SITE-E1"][data-v="insufficient"]`);
      await ev(`(() => { const r = document.querySelector('input[data-rv="dec"][value="different"]'); r.checked = true; r.dispatchEvent(new Event("change", {bubbles: true})); return true; })()`);
      await sleep(200);
      await ev(`(() => { const s = document.querySelector('select[data-rv="trl"]'); s.value = "3"; s.dispatchEvent(new Event("change", {bubbles: true}));
                        const t = document.querySelector('textarea[data-rv="why"]'); t.value = "Only bench evidence; no field trial."; t.dispatchEvent(new Event("input", {bubbles: true})); return true; })()`);
      await click(`button[data-rv="finish"]`);
      await until(`/Review done/.test(document.getElementById("review").innerText)`, 8000, "done");
      const c = await api("GET", `/api/cases/${liveId}`);
      assert(c.review_state === "done" && c.review.decision === "different" && c.review.trl === 3, JSON.stringify(c.review));
      assert(c.review.evidence["BENCH-E1"].verdict === "confirmed" && c.review.evidence["SITE-E1"].verdict === "insufficient", "verdicts");
      assert(c.job.result.predicted_trl === 4, "AI result changed");
      await open("?role=tto&lang=en");
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.S.activeId = ${JSON.stringify(liveId)}; st.render(); return true; })()`);
      await sleep(400);
      assert(/TRL 3 \(differs from AI\)/.test(await text("#queue")), "list shows the TTO judgement");
      assert(await ev(`document.querySelector('[data-eid="BENCH-E1"][data-v="confirmed"]').getAttribute("aria-pressed")`) === "true", "verdict kept");
      assert(/Evidence 2\/\d+/.test(await text("#ttoBar")) && /TRL 3/.test(await text("#ttoBar")) && /Review done/.test(await text("#ttoBar")), "bar: " + await text("#ttoBar"));
    });
    await check("dashboard: the TTO's finished review is compared with the AI; a case opens on the page", async () => {
      await open("?role=tto&lang=en");
      await click("#dashBtn");
      await until(`/TTO review dashboard/.test(document.getElementById("dash").innerText) && document.querySelector("#dash .dash-sec")`, 10000, "TTO dashboard");
      assert(!(await ev(`document.getElementById("stepUpload").offsetParent`)), "the page is still shown under the dashboard");
      const d = await api("GET", "/api/me/dashboard");
      assert(d.reviewer.comparison.counts.ai_higher >= 1, "AI 4 against TTO 3 not counted: " + JSON.stringify(d.reviewer.comparison));
      assert(/AI higher/.test(await text("#dash")) && /counts only/.test(await text("#dash")), "comparison not shown: " + await text("#dash"));
      await click(`#dash [data-open="${liveId}"]`);
      await until(`!document.body.dataset.view && document.getElementById("dash").hidden`, 5000, "dashboard closed");
      assert(await ev(`(async () => (await import("/static/js/state.js")).S.activeId)()`) === liveId, "the case did not open");
      await open("?role=developer&lang=en");
      await click("#dashBtn");
      await until(`/My dashboard/.test(document.getElementById("dash").innerText) && document.querySelector("#dash .dash-cards")`, 10000, "developer dashboard");
      assert(/Evidence that is missing/.test(await text("#dash")) && /SITE|site/i.test(await text("#dash")), "missing evidence not shown");
      assert(!(await ev(`!!document.querySelector("#dash .dash-act")`)), "activity shown without accounts");
      await click("#dashBack");
      await open("?role=tto&lang=en");     // the checks below go on from the TTO screen
    });
  }

  if ((!ONLY || ONLY.has("review") || ONLY.has("reports")) && liveId){
    await check("contents: still reachable in feedback mode (moved beside the feedback panel)", async () => {
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.S.activeId = ${JSON.stringify(liveId)}; st.render(); return true; })()`); await sleep(300);
      // the TTO sees how to give feedback above the review card; its button starts feedback mode
      assert(await ev(`!document.getElementById("fbHowto").hidden && document.querySelectorAll("#fbHowto .fh-steps li").length === 4`), "no feedback guide");
      await click("#fbHowto [data-fbh-start]");
      await until(`document.body.classList.contains("panel-open") && document.getElementById("fbHowto").hidden`, 3000, "feedback mode from the guide");
      await click("#fbExit"); await sleep(200);
      await click("#actFeedback");
      await until(`document.body.classList.contains("panel-open")`, 3000, "feedback panel open");
      const shown = await ev(`[document.getElementById("toc"), document.getElementById("tocFab")].some(e => getComputedStyle(e).display !== "none")`);
      assert(shown, "neither the contents rail nor the Contents button is shown");
      await click("#fbExit");
    });
    await check("contents: TTO steps and one button per criterion; a folded level opens and scrolls to the top", async () => {
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.S.activeId = ${JSON.stringify(liveId)}; st.render(); return true; })()`); await sleep(400);
      const items = await ev(`[...document.querySelectorAll("#toc [data-toc]")].map(b => b.dataset.toc).join()`);
      assert(items === "stepUpload,stepResult,review,evidence,stepActions", "steps: " + items);
      const lv = await ev(`[...document.querySelectorAll("#toc [data-toc-lv]")].map(b => b.dataset.tocLv + ":" + b.className.split(" ").pop()).join()`);
      assert(/^BENCH:\w+,SITE:\w+$/.test(lv), "levels: " + lv);
      await ev(`(async () => { const st = await import("/static/js/state.js"); st.active().ui.open = new Set(); st.render(); return true; })()`);
      await click(`#toc [data-toc-lv="SITE"]`);
      await until(`document.querySelector('[data-toggle="SITE"]').closest(".lv").classList.contains("open")`, 3000, "SITE opened");
      await until(`(() => { const t = document.querySelector('[data-toggle="SITE"]').getBoundingClientRect().top; return t >= 0 && t < 200; })()`, 4000, "SITE at the top");
      await until(`document.querySelector('#toc [data-toc-lv="SITE"]').hasAttribute("aria-current")`, 3000, "SITE marked current");
      await click(`#toc [data-toc="stepUpload"]`);
      await until(`(() => { const t = document.getElementById("stepUpload").getBoundingClientRect().top; return t >= 0 && t < 200; })()`, 4000, "upload at the top");
    });
  }

  // - reports saved automatically
  if ((!ONLY || ONLY.has("reports")) && liveId){
    await check("reports: self-assessment and reviewed reports are saved, AI and TTO apart, original job unchanged", async () => {
      try { await until(`/Reviewed report saved/.test(document.getElementById("review").innerText)`, 60000, "report saved"); }
      catch (e){ throw new Error(e.message + " | " + await ev(`(async () => { const st = await import("/static/js/state.js"), r = await import("/static/js/reports.js");
        const c = st.S.cases.find(x => x.id === st.S.activeId); return JSON.stringify({active: c?.id, info: r._info.get(c?.id), saved: c?.review?.saved_at,
        state: c?.review_state, list: await (await fetch("/api/cases/" + c?.id + "/reports")).json()}); })()`)); }
      const dir = join(tmp, "reports"), folder = readdirSync(dir).find(f => f.startsWith(liveId + "_"));
      assert(folder, "no report folder");
      const files = readdirSync(join(dir, folder));
      for (const f of ["self_assessment.html", "self_assessment.json", "reviewed_final.html", "reviewed_final.json"]) assert(files.includes(f), "missing " + f + " in " + files);
      const c = await api("GET", `/api/cases/${liveId}`);
      const data = JSON.parse(readFileSync(join(dir, folder, "reviewed_final.json"), "utf8"));
      assert(JSON.stringify(data.original_job) === JSON.stringify(c.job), "original_job differs");
      assert(data.tto_review.trl === 3 && data.tto_review.source === "TTO officer", "tto_review");
      assert(data.data_label.startsWith("Live"), "label");
      const html = readFileSync(join(dir, folder, "reviewed_final.html"), "utf8");
      assert(/TTO review/.test(html) && /Assessment result/.test(html), "sections");
      assert(/<img[^>]+data:image\/png/.test(html), "no evidence crop image in the report");
      assert(!/https?:\/\/(?!127\.0\.0\.1)/.test(html.replace(/http:\/\/www\.w3\.org\/2000\/svg/g, "")), "external URL in report");
      const self = JSON.parse(readFileSync(join(dir, folder, "self_assessment.json"), "utf8"));
      assert(!("tto_review" in self), "self report carries TTO input");
      // AI result and TTO judgement side by side, in the page and in the JSON
      assert(/AI result and TTO judgement/.test(html) && /Different/.test(html), "no comparison in the reviewed report");
      const k = data.tto_review.comparison;
      assert(k && k.ai_trl === 4 && k.tto_trl === 3 && k.trl_differs && k.evidence_verified === 2 && k.evidence_verdicts.confirmed === 1, JSON.stringify(k));
      // the server's text-only self-assessment report was replaced by the screen's (with crops)
      const list = (await api("GET", `/api/cases/${liveId}/reports`)).reports;
      assert(list.find(f => f.file === "self_assessment.html")?.auto === false, "self-assessment still the server's text-only page");
    });
    await check("reports: in the saved report the highlight layer lines up with the crop image", async () => {
      const files = (await api("GET", `/api/cases/${liveId}/reports`)).reports.map(f => f.file);
      assert(files.includes("reviewed_final.html"), "no final report");
      await send("Page.navigate", {url: BASE + `api/cases/${liveId}/reports/reviewed_final.html`});
      await until(`document.readyState === "complete" && document.querySelector(".crop-print img")`, 15000, "report loaded");
      const d = await ev(`[...document.querySelectorAll(".crop-print .pdfpage")].map(p => { const i = p.querySelector("img").getBoundingClientRect(), v = p.querySelector("svg").getBoundingClientRect();
        return Math.max(Math.abs(i.width - v.width), Math.abs(i.left - v.left), Math.abs(i.height - v.height)); })`);
      assert(d.length && d.every(x => x < 2), "image and highlights differ by " + JSON.stringify(d));
      await open("?lang=en");
    });
  }

  // - sample mode (a second server)
  if (!ONLY || ONLY.has("sample")){
    await check("sample: only with the sample start; sample jobs labelled Sample data, nothing sent", async () => {
      await waitHttp(SBASE + "api/settings");
      await send("Page.navigate", {url: SBASE + "?lang=en"});
      await until(`document.readyState === "complete" && document.querySelectorAll("#sampleSel option").length > 3`, 15000, "sample list");
      assert(await ev(`document.body.dataset.src === "sample" && !document.getElementById("dataBadge").hidden
        && document.getElementById("drop").offsetParent === null`), "sample mode not shown, or the upload is offered");
      await ev(`(() => { const s = document.getElementById("sampleSel"); s.value = "leak-sensor"; return true; })()`);
      await click("#sampleOpen");
      await until(`/TRL 4/.test(document.getElementById("result").innerText) && /Sample data/.test(document.getElementById("result").innerText)`, 10000, "sample result");
      const r = await fetch(SBASE + "api/cases", {method: "POST", body: new FormData()});
      assert(r.status === 409, "upload in sample mode: HTTP " + r.status);
      const live = await (await fetch(BASE + "api/samples")).json();
      assert(live.code === "SAMPLE_MODE_OFF", "samples offered by the normal server");
      const list = (await (await fetch(SBASE + "api/cases")).json()).cases;
      const rep = await (await fetch(SBASE + `api/cases/${list[list.length - 1].id}/reports`)).json();
      assert(rep.reports.some(f => f.file === "self_assessment.json"), "no automatic report for the sample");
      await send("Page.navigate", {url: BASE + "?lang=en"});
      await sleep(800);
    });
  }

  // - accounts (a third server, accounts "server")
  if (!ONLY || ONLY.has("accounts")){
    const shown = sel => `(() => { const e = document.querySelector(${JSON.stringify(sel)}); return !!e && e.offsetParent !== null; })()`;
    const fill = (id, v) => ev(`(() => { const e = document.getElementById(${JSON.stringify(id)}); e.value = ${JSON.stringify(v)}; return true; })()`);
    const gate = async () => {
      await send("Page.navigate", {url: ABASE + "?lang=en"});
      await until(`document.readyState === "complete" && document.body.dataset.auth`, 15000, "accounts page");
      await sleep(300);
    };
    const signIn = async (email, pw = ACCT_PW) => {
      await gate();
      await until(shown("#loginForm"), 5000, "sign-in form");
      await fill("liEmail", email); await fill("liPw", pw);
      await ev(`document.getElementById("loginForm").requestSubmit(), true`);
      await until(`document.body.dataset.auth === "in" && document.getElementById("acctName").textContent`, 10000, "signed in as " + email);
      await sleep(400);
    };
    const signUp = async (email, name, type) => {
      await gate();
      await click("#authTabUp");
      await fill("suEmail", email); await fill("suName", name); await fill("suOrg", "Hanbat");
      await fill("suPw", ACCT_PW); await fill("suPw2", ACCT_PW);
      await click(`input[name="suType"][value="${type}"]`);
      await ev(`document.getElementById("signupForm").requestSubmit(), true`);
      await until(`document.body.dataset.auth === "in"`, 10000, "signed up as " + email);
      await sleep(400);
    };
    const signOut = async () => {
      await click("#acctBtn"); await click('#acctList [data-acct="signout"]');
      await until(`document.body.dataset.auth === "out"`, 10000, "signed out");
    };
    const menu = async () => { await click("#acctBtn"); const m = await text("#acctList"); await click("#acctBtn"); return m; };

    await check("accounts: the sign-in screen replaces the page; there is no PIN button", async () => {
      await waitHttp(ABASE + "api/settings");
      await gate();
      assert(await ev(shown("#authGate")) && !(await ev(shown("#stepUpload"))), "sign-in screen not shown instead of the page");
      assert(!(await ev(shown("#roleBtn"))) && !(await ev(shown("#acctMenu"))), "role button or account menu shown before sign-in");
      assert(await ev(shown("#authTabUp")), "sign-up not offered");
    });
    await check("accounts: a wrong password is refused with a message, and no session starts", async () => {
      await gate();
      await fill("liEmail", "admin@example.org"); await fill("liPw", "not the password");
      await ev(`document.getElementById("loginForm").requestSubmit(), true`);
      await until(`/not right/.test(document.getElementById("liErr").textContent)`, 5000, "error message");
      assert(await ev(`document.body.dataset.auth === "out"`), "signed in with a wrong password");
    });
    await check("accounts: a developer signs up and uses the page; no TTO button, uploads are its own", async () => {
      await signUp("dev@example.org", "Dev One", "developer");
      assert(await ev(shown("#stepUpload")) && !(await ev(shown("#authGate"))), "the page did not open after sign-up");
      assert(await text("#acctName") === "Dev One", "account name not shown");
      assert(!(await ev(shown("#roleBtn"))), "a developer account has the TTO button");
      assert(/Technology developer/.test(await menu()), "the menu does not show the account type");
      await setFiles([join(WEB, "tests", "pdfs", "ok_short.pdf")]);
      await until(`!document.getElementById("startBtn").disabled`, 10000, "start enabled");
      await click("#startBtn");
      await until(`document.querySelectorAll("#queue .qitem").length >= 1`, 15000, "the case listed");
      const r = await ev(`fetch("/api/cases").then(r => r.json())`);
      assert(r.cases.length === 1 && r.cases[0].owner_id, "the case has no owner: " + JSON.stringify(r.cases.map(c => c.owner_id)));
      await signOut();
    });
    await check("accounts: a TTO request waits for the administrator, who approves it in the account list", async () => {
      await signUp("tto@example.org", "Tto One", "tto");
      assert(!(await ev(shown("#roleBtn"))), "a waiting TTO request already has the TTO button");
      assert(/waits for an administrator/.test(await menu()), "the waiting state is not shown");
      await signOut();
      await signIn("admin@example.org");
      await click("#acctBtn"); await click('#acctList [data-acct="admin"]');
      await until(`document.getElementById("adminDlg").open && document.querySelector('#adminBody [data-act="approve_tto"]')`, 10000, "account list");
      assert(/1 TTO officer request/.test(await text("#adminBody")), "the waiting request is not counted");
      await click('#adminBody [data-act="approve_tto"]');
      await until(`!document.querySelector('#adminBody [data-act="approve_tto"]') && /Remove TTO role/.test(document.getElementById("adminBody").innerText)`, 10000, "approved");
      await ev(`document.getElementById("adminDlg").close(), true`);
      await signOut();
      await signIn("tto@example.org");
      assert(await ev(shown("#roleBtn")), "the approved TTO has no TTO button");
      await click("#roleBtn");
      await until(`document.body.dataset.role === "tto"`, 5000, "TTO screen");
      assert(!(await ev(`document.getElementById("pinDlg").open`)), "the PIN was asked with accounts");
      await ev(`(() => { const b = document.getElementById("qToggle"); if (b && b.getAttribute("aria-expanded") !== "true") b.click(); return true; })()`);
      // the TTO screen lists the cases as table rows, with the name of the account that uploaded them
      await until(`document.querySelectorAll("#queue .qrow").length >= 1 && /Dev One/.test(document.getElementById("queue").innerText)`,
        10000, "the TTO sees the developer's case");
    });
    await check("accounts: the TTO's dashboard lists the others' cases and its own activity", async () => {
      await click("#dashBtn");
      await until(`/TTO review dashboard/.test(document.getElementById("dash").innerText) && document.querySelector("#dash .dash-act")`, 10000, "TTO dashboard");
      assert(/Signed in/.test(await text("#dash")), "activity does not show the sign-in");
      const d = await ev(`fetch("/api/me/dashboard").then(r => r.json())`);
      assert(d.cases.length === 0 && d.reviewer, "the TTO part is missing or the TTO owns cases: " + JSON.stringify(d.summary));
      await click("#dashBack");
    });
    await check("accounts: when the session ends, the next request returns to the sign-in screen with a note", async () => {
      await send("Network.clearBrowserCookies");
      await ev(`import("/static/js/api.js").then(m => m.api.listCases()).catch(() => 0).then(() => true)`);
      await until(`document.readyState === "complete" && document.body.dataset.auth === "out"`, 10000, "back to sign-in");
      await until(`/session ended/.test(document.getElementById("authNote").textContent)`, 5000, "the note");
      await send("Page.navigate", {url: BASE + "?lang=en"});
      await sleep(800);
    });
  }

  await check("no page errors, and the browser talks only to the TRLens server (it never calls the gateway)", async () => {
    assert(!errors.length, errors.join("\n"));
    const allowed = new Set([`127.0.0.1:${APP_PORT}`, `127.0.0.1:${SAMPLE_PORT}`, `127.0.0.1:${ACCT_PORT}`]);
    const other = [...hosts].filter(h => !allowed.has(h));
    assert(!other.length, "hosts: " + other.join(", "));
  });
  exitCode = results.every(r => r[1]) ? 0 : 1;
} catch (e){
  console.error("e2e aborted:", e);
  console.error("--- TRLens server log ---\n" + link.log().slice(-3000));
} finally {
  await cdp?.send("Browser.close").catch(() => {});
  cdp?.close();
  for (const p of procs) try { p.kill(); } catch {}
  await sleep(500);
  if (!args.keep) try { rmSync(tmp, {recursive: true, force: true}); } catch {} else console.log("kept", tmp);
  const failed = results.filter(r => !r[1]).length;
  console.log(`\n${results.length - failed} passed, ${failed} failed`);
  process.exit(exitCode);
}
