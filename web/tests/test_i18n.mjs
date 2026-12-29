// Every screen text key used by the code exists in every screen language, with the same {placeholders}.
//   node web/tests/test_i18n.mjs
import { readFileSync, readdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const js = join(dirname(fileURLToPath(import.meta.url)), "..", "static", "js");
const { I18N, LANGS } = await import(pathToFileURL(join(js, "i18n.js")));
await import(pathToFileURL(join(js, "i18n_gateway.js")));
await import(pathToFileURL(join(js, "i18n_extra.js")));
const html = readFileSync(join(js, "..", "..", "templates", "index.html"), "utf8");

const used = new Set();
for (const f of readdirSync(js, {recursive: true}).filter(f => f.endsWith(".js"))){
  const s = readFileSync(join(js, f), "utf8");
  for (const m of s.matchAll(/\bt\("([a-zA-Z][\w.\- ]*)"/g)) if (!m[1].endsWith(".")) used.add(m[1]);   // "cat." + x: listed below
}
for (const m of html.matchAll(/data-i18n(?:-ph|-aria|-title)?="([^"]+)"/g)) used.add(m[1]);
// keys built from values: t("rv.state." + x), t("q." + x), t("abs." + x), t("cat." + x), t("tt." + x), t("by." + x), t("rv.v." + x), t("rv.cs." + x), t("rv.dec." + x)
const dynamic = {"rv.state.": ["none", "in_progress", "done"], "abs.": ["insufficient evidence", "conflicting evidence", "ambiguous scope", "out of scope"],
  "cat.": ["evidence_mismatch", "wrong_status", "wrong_trl", "missing_evidence", "crop_location", "clarification_request", "other"],
  "tt.": ["component", "subsystem", "system", "technology"], "by.": ["developer", "tto", "sample"],
  "rv.v.": ["confirmed", "insufficient", "mismatch"], "rv.cs.": ["met", "not met", "insufficient evidence"], "rv.dec.": ["agree", "withhold"],
  "s.": ["met", "notmet", "insuff", "notassessed"], "gwe.net.": ["refused", "timeout", "unreachable"],
  "warn.": ["noText", "notEnglish"],
  // auth.js: account roles and TTO request states, error codes, and keys it picks from a list
  "acct.role.": ["developer", "tto", "admin"], "adm.tto.": ["none", "pending", "approved", "rejected"],
  "auth.err.": ["BAD_CREDENTIALS", "TOO_MANY_ATTEMPTS", "EMAIL_TAKEN", "SIGNUP_CLOSED", "INVALID_SIGNUP", "pwShort", "pwMatch", "network"],
  "acct.": ["pending", "rejected"], "auth.": ["ended"], "adm.": ["approve", "reject", "revoke", "disable", "enable", "reset"],
  // dashboard.js: status groups, comparison kinds, keys it picks from a list (its ACTIONS are added below)
  "dash.g.": ["in_progress", "completed", "abstained", "failed"], "dash.cmp.": ["same", "ai_higher", "ai_lower", "withheld"],
  "dash.": ["title", "titleTto", "sub", "subSample", "noCases", "nothingToReview", "noReviews", "compareFew", "compareSub",
            "all", "sort.new", "sort.old", "sort.trl"]};
const { ACTIONS } = await import(pathToFileURL(join(js, "dashboard.js"))).catch(() => ({ACTIONS: null}));
for (const [p, vals] of Object.entries(dynamic)) vals.forEach(v => used.add(p + v));
if (!ACTIONS){ console.log("dashboard.js could not be read for its ACTIONS"); process.exit(1); }
ACTIONS.forEach(a => used.add("dash.act." + a));

const vars = s => (String(s).match(/\{\w+\}/g) || []).sort().join();
let bad = 0;
for (const k of [...used].sort()){
  for (const l of LANGS){
    const v = I18N[l][k];
    if (v === undefined){ console.log(`missing ${l}: ${k}`); bad++; }
    else if (vars(v) !== vars(I18N.en[k])){ console.log(`placeholders differ ${l}: ${k}`); bad++; }
  }
}
console.log(`${used.size} keys × ${LANGS.length} languages: ${bad ? bad + " problems" : "ok"}`);
process.exit(bad ? 1 : 0);
