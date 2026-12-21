// The screen's reading of the sample PublicJob jobs (static/js/job.js).
//   node web/tests/test_publicjob.mjs
import { readFileSync, readdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import assert from "node:assert/strict";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "..", "..");
const fixDir = join(root, "samples");
const { fromPublicJob, defaultOpen, cleanSpan } = await import(pathToFileURL(join(here, "..", "static", "js", "job.js")));
const load = n => JSON.parse(readFileSync(join(fixDir, n + ".json"), "utf8"));

let n = 0;
const ok = (name, fn) => { fn(); n++; console.log("ok -", name); };

ok("queued and running have no result", () => {
  for (const status of ["queued", "running"]) assert.equal(fromPublicJob({...load("leak-sensor"), status, result: null}), null);
});

ok("two PDFs, criteria outside the built-in checklist: shown, not dropped", () => {
  const r = fromPublicJob(load("leak-sensor"));
  assert.equal(r.status, "completed");
  assert.equal(r.predicted_trl, 4);
  assert.equal(r.official, false);
  assert.deepEqual(r.criteria.map(c => c.id), ["BENCH", "SITE"]);
  const lab = r.criteria[0], field = r.criteria[1];
  assert.equal(lab.status, "met");
  assert.deepEqual(lab.ev, [{document_id: "leak-sensor-bench-test", page: 1, span: "The unit detected 46 of 50 artificial leaks on a laboratory pipe loop, with 2 false alarms in 100 hours of normal flow."}]);
  assert.equal(field.status, "insuff");
  assert.equal(field.ev[0].document_id, "leak-sensor-site-plan");
  assert.equal(field.ev[0].page, 1);
  assert.equal(field.missing, "Detection results from sensors installed on a real water network.");
  assert.deepEqual([...defaultOpen(r)], ["BENCH", "SITE"]);
});

ok("abstained, failed and error never carry a TRL number", () => {
  const a = fromPublicJob(load("abstained"));
  assert.equal(a.status, "abstained"); assert.equal(a.predicted_trl, null); assert.equal(a.abstention_reason, "insufficient evidence");
  const f = fromPublicJob(load("failed"));
  assert.equal(f.status, "failed"); assert.equal(f.predicted_trl, null); assert.equal(f.error_code, "ASSESSMENT_FAILED");
  const e = fromPublicJob(load("error"));
  assert.equal(e.status, "error"); assert.equal(e.predicted_trl, null);
  assert.deepEqual(e.gatewayError, {code: "SERVICE_INTERRUPTED", message: "The assessment service stopped before it finished.", retryable: true});
  // even if a backend sent a number with an abstention, the screen does not show it
  const forged = load("abstained"); forged.result.predicted_trl = 5;
  assert.equal(fromPublicJob(forged).predicted_trl, null);
});

ok("TRL ladder, rationale and missing evidence both kept, every citation kept", () => {
  for (const [name, trl] of [["solar-pump", 6]]){
    const job = load(name), r = fromPublicJob(job), raw = job.result;
    assert.equal(r.status, "completed"); assert.equal(r.predicted_trl, trl); assert.equal(r.official, true);
    assert.equal(r.criteria.length, 12);
    assert.deepEqual(r.criteria.map(c => c.id), Object.keys(raw.criterion_status).sort());
    for (const c of r.criteria){
      assert.equal(c.rationale, raw.criterion_rationale?.[c.id] || "");
      assert.equal(c.missing, raw.missing_evidence?.[c.id] || "");
      assert.equal(c.ev.length, (raw.evidence_reference[c.id] || []).length);
      c.ev.forEach((e, i) => { assert.equal(e.document_id, "solar-pump-report"); assert.equal(e.page, raw.evidence_reference[c.id][i].page); });
    }
    assert.ok(defaultOpen(r).has(trl));
  }
});

ok("a criterion with both a rationale and missing evidence keeps both", () => {
  const job = load("solar-pump");
  job.result.missing_evidence["APCTT-C06"] = "Also needs a field demonstration.";
  const c = fromPublicJob(job).criteria.find(x => x.id === "APCTT-C06");
  assert.ok(c.rationale.length > 0); assert.equal(c.missing, "Also needs a field demonstration.");
});

ok("pdfium marks are removed from quotations", () => {
  assert.equal(cleanSpan("Precipitation\u0002Runoff sys￾tem"), "PrecipitationRunoff system");
});

ok("every sample job is read without error", () => {
  for (const f of readdirSync(fixDir).filter(f => f.endsWith(".json"))) fromPublicJob(JSON.parse(readFileSync(join(fixDir, f), "utf8")));
});
console.log(`${n} passed`);
