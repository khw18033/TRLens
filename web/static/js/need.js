// For a criterion that is not met: what it asks for (checklist wording) and the kind of document
// that would show it. Fixed TRLens guidance, labelled apart from the AI output; the AI's own missing-evidence
// text is shown unchanged above it.
import { esc } from "./util.js";
import { t, I18N } from "./i18n.js";
import { critInfo } from "./checklist.js";

export const hasNeed = id => !!(I18N.en && I18N.en["need." + id]);

export function needHTML(id){
  if (!hasNeed(id)) return "";
  const info = critInfo(id);
  return `<div class="need"><div class="lbl2">${t("need.title")} <span class="src-note">| ${t("need.src")}</span></div>
    ${info.d ? `<p class="small"><b>${t("need.req")}:</b> ${esc(info.d)}</p>` : ""}
    <p class="need-doc">${esc(t("need." + id))}</p></div>`;
}

// The next level above the proposed TRL that is not met, with the documents that would show it.
export function nextStep(r){
  if (r.status !== "completed" || r.predicted_trl == null || r.predicted_trl >= 9) return null;
  const n = r.predicted_trl + 1;
  const cr = r.criteria.find(x => critInfo(x.id).lv === n);
  if (!cr || cr.status === "met" || !hasNeed(cr.id)) return null;
  return {n, id: cr.id, doc: t("need." + cr.id)};
}
