// The live assessment flow. The browser never calls the gateway: it stores the PDFs on the TRLens server
// with a new Idempotency-Key, and the TRLens server sends them to the assessment gateway
// (POST /stage2/v1/assess, no sign-in) and keeps waiting for the answer (web/app/assess.py), even when this
// page is reloaded or closed. The screen follows the case through GET /api/cases (queue.js) and draws the
// stored result. A request with no answer is sent again with the same key; a new assessment (after a
// gateway error, a failure or a refusal) uses a new key.
import { S } from "./state.js";
import { api } from "./api.js";
import { refreshNow } from "./queue.js";

export const newKey = () => "trlens-" + (crypto.randomUUID ? crypto.randomUUID().replace(/-/g, "") :
  [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, "0")).join(""));

// New case from the upload step: stored with its key; the TRLens server sends it right away.
export async function startNew(files, role){
  const created = await api.createCase({uploaded_by: role, idempotency_key: newKey()},
    files.map(f => ({file: f.file, name: f.name})));
  S.activeId = created.id;
  await refreshNow();
  return created;
}

// Send a stored case again: sameKey after no answer (the gateway may still hold the job), else a new assessment.
export async function resend(c, sameKey){
  await api.sendCase(c.id, sameKey);
  await refreshNow();
}
