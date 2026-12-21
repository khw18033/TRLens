// TRL criteria table (step 3, "View TRL criteria").
import { S, active } from "./state.js";
import { $, esc } from "./util.js";
import { t } from "./i18n.js";
import { CRIT, CHECKLIST_VERSION, levelId, critInfo } from "./checklist.js";

export function renderCriteria(){
  const c = active(), cur = c?.result?.predicted_trl ?? null;
  const other = c?.result && !c.result.official ? c.result.criteria : [];
  const lvRows = [1,2,3,4,5,6,7,8,9].map(n => { const id = levelId(n);
    return `<tr class="${n === cur ? "cur" : ""}"><td class="n">${n}</td><td>${esc(CRIT[id][S.lang])}</td><td class="mono">${id}</td><td>${esc(CRIT[id].d)}</td></tr>`; }).join("");
  const qRows = Object.keys(CRIT).filter(k => !CRIT[k].lv).map(k => `<tr><td class="mono">${k}</td><td>${esc(CRIT[k][S.lang])}</td><td>${esc(CRIT[k].d)}</td></tr>`).join("");
  $("critBody").innerHTML = `<p class="small muted" style="margin-top:0">${t("ct.sub", {v: CHECKLIST_VERSION})}</p>
    <table class="ct"><thead><tr><th>${t("ct.trl")}</th><th>${t("ct.level")}</th><th>${t("ct.id")}</th><th>${t("ct.desc")}</th></tr></thead><tbody>${lvRows}</tbody></table>
    <h3 style="font-size:16px;margin:18px 0 8px">${t("ct.quality")}</h3>
    <table class="ct"><thead><tr><th>${t("ct.id")}</th><th>${t("ct.level")}</th><th>${t("ct.desc")}</th></tr></thead><tbody>${qRows}</tbody></table>
    ${other.length ? `<h3 style="font-size:16px;margin:18px 0 8px">${t("ct.other", {v: esc(c.result.checklist_version || "-")})}</h3><table class="ct"><thead><tr><th>${t("ct.id")}</th><th>${t("ct.desc")}</th></tr></thead><tbody>${other.map(x => `<tr><td class="mono">${esc(x.id)}</td><td>${esc(critInfo(x.id).d || "-")}</td></tr>`).join("")}</tbody></table>` : ""}
    <p class="small muted">${t("ct.src")}</p>`;
}

export function init(){
  $("actCriteria").onclick = () => { renderCriteria(); $("critDlg").showModal(); };
  $("cClose").onclick = () => $("critDlg").close();
}
