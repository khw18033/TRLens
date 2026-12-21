// Criteria. The APCTT checklist (original English wording, MIT) is built in; the gateway's GET
// /stage2/v1/config replaces the descriptions after sign-in. A criterion outside it (for example BENCH and
// SITE of the leak-sensor sample) is shown with its ID and the description the gateway gives,
// never hidden. Short names in each screen language are the screen's own.
import { S } from "./state.js";

export let CHECKLIST_VERSION = "APCTT-2026-CHECKLIST-v1";
export const CRIT = {
  "APCTT-C01":{lv:1,en:"Basic principles",ko:"기본 원리",fil:"Mga batayang prinsipyo",hi:"मूल सिद्धांत",d:"Basic principles (TRL 1): the report states the scientific or engineering principles on which the assessed technology is based, citing observations, studies or literature."},
  "APCTT-C02":{lv:2,en:"Concept formulated",ko:"개념 정립",fil:"Nabuong konsepto",hi:"अवधारणा तैयार",d:"Concept formulated (TRL 2): the report describes a practical application of those principles and how the assessed technology is intended to work in it."},
  "APCTT-C03":{lv:3,en:"Proof of concept",ko:"개념 증명",fil:"Patunay ng konsepto",hi:"अवधारणा का प्रमाण",d:"Proof of concept (TRL 3): the report presents analytical or laboratory results that demonstrate the critical function or characteristic of the assessed technology."},
  "APCTT-C04":{lv:4,en:"Laboratory validation",ko:"실험실 검증",fil:"Pagpapatunay sa laboratoryo",hi:"प्रयोगशाला में सत्यापन",d:"Laboratory validation (TRL 4): the report states that the assessed component or a low-fidelity breadboard was tested in a laboratory environment and reports the results."},
  "APCTT-C05":{lv:5,en:"Relevant-environment validation",ko:"유사 환경 검증",fil:"Pagpapatunay sa kaugnay na kapaligiran",hi:"प्रासंगिक परिवेश में सत्यापन",d:"Relevant-environment validation (TRL 5): the report states that the assessed component or breadboard was tested in a simulated or relevant environment representative of the intended environment, and reports the results."},
  "APCTT-C06":{lv:6,en:"Prototype in relevant environment",ko:"유사 환경에서 시제품 시연",fil:"Prototype sa kaugnay na kapaligiran",hi:"प्रासंगिक परिवेश में प्रोटोटाइप",d:"Prototype in relevant environment (TRL 6): the report states that a representative model or prototype of the assessed system or subsystem was demonstrated in a relevant environment."},
  "APCTT-C07":{lv:7,en:"Prototype in operational environment",ko:"운용 환경에서 시제품 시연",fil:"Prototype sa operational na kapaligiran",hi:"परिचालन परिवेश में प्रोटोटाइप",d:"Prototype in operational environment (TRL 7): the report states that a prototype close to the final configuration was demonstrated in the actual operational environment."},
  "APCTT-C08":{lv:8,en:"System qualified",ko:"시스템 인증",fil:"Kwalipikadong system",hi:"प्रणाली योग्य घोषित",d:"System qualified (TRL 8): the report states that the final system was completed and qualified through test and demonstration against its requirements."},
  "APCTT-C09":{lv:9,en:"Proven in operation",ko:"실제 운용 입증",fil:"Napatunayan sa aktwal na operasyon",hi:"वास्तविक संचालन में सिद्ध",d:"Proven in operation (TRL 9): the report states that the final system was used successfully in actual operations or deployment over a stated period."},
  "APCTT-C10":{lv:null,en:"Quantified results against requirements",ko:"요구사항 대비 정량 결과",fil:"Nasukat na resulta laban sa mga kinakailangan",hi:"आवश्यकताओं के सापेक्ष मापे गए परिणाम",d:"Quantified results against requirements: the report compares measured performance with stated requirements or acceptance criteria and says whether they were met."},
  "APCTT-C11":{lv:null,en:"Environment and test article defined",ko:"시험 환경과 시험 대상 정의",fil:"Natukoy ang kapaligiran at test article",hi:"परीक्षण परिवेश और परीक्षण वस्तु परिभाषित",d:"Environment and test article defined: the report describes the test conditions and the configuration or fidelity of the tested article (for example breadboard, prototype, production unit) relative to the intended application."},
  "APCTT-C12":{lv:null,en:"Evidence matches the assessment target",ko:"근거와 평가 대상 일치",fil:"Tugma ang ebidensya sa tinatasang target",hi:"साक्ष्य आकलन लक्ष्य से मेल खाता है",d:"Evidence matches the assessment target: the cited evidence concerns the assessed target itself (component, subsystem, system or technology), not a different element or only the parent project as a whole."},
};
// Descriptions the gateway gave for criteria outside CRIT (GET /stage2/v1/config).
const OTHER = {};

/* Takes the gateway's Config {checklist_version, criteria: [{criterion_id, description}]}. Known IDs get
   the gateway's description (and the TRL level it states, "(TRL n)"); other IDs are remembered. */
export function applyChecklist(cfg){
  if (!cfg || !Array.isArray(cfg.criteria)) return;
  if (cfg.checklist_version) CHECKLIST_VERSION = cfg.checklist_version;
  for (const c of cfg.criteria){
    const k = CRIT[c.criterion_id];
    if (!k){ OTHER[c.criterion_id] = c.description || ""; continue; }
    if (c.description){ k.d = c.description; const m = c.description.match(/\(TRL (\d)\)/); k.lv = m ? +m[1] : null; }
  }
}

// Any criterion ID -> {known, lv, name, d}. Never throws for an ID the screen does not know.
export function critInfo(id){
  const k = CRIT[id];
  if (k) return {known: true, lv: k.lv, name: k[S.lang] || k.en, d: k.d};
  return {known: false, lv: null, name: id, d: OTHER[id] || ""};
}
// Known criteria in checklist order, then the others in the order the result gives them.
export function critOrder(ids){
  const keys = Object.keys(CRIT);
  return [...ids.filter(id => CRIT[id]).sort((a, b) => keys.indexOf(a) - keys.indexOf(b)), ...ids.filter(id => !CRIT[id])];
}
export const levelId = n => Object.keys(CRIT).find(k => CRIT[k].lv === n);
export const levelName = n => { const id = levelId(n); return id ? critInfo(id).name : ""; };
