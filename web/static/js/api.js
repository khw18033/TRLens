// Calls to the local TRLens server (web/app/main.py): the store of cases, PDFs, reviews and reports.
// The TRLens server sends the PDFs to the assessment gateway and stores its answer (web/app/assess.py).
// With accounts (accounts "server") every change carries the session's CSRF token (auth.js sets it from
// GET /api/me), and an answer "sign in required" while the screen is in use hands over to auth.js.
const enc = encodeURIComponent;
let csrf = "", onSignedOut = () => {};
export function setCsrf(token){ csrf = token || ""; }
export function whenSignedOut(fn){ onSignedOut = fn; }

async function call(method, url, body){
  let res;
  const headers = {};
  if (body && !(body instanceof FormData)) headers["Content-Type"] = "application/json";
  if (csrf && method !== "GET") headers["X-TRLens-CSRF"] = csrf;
  try {
    res = await fetch(url, {method, body, headers});
  } catch (e){
    throw Object.assign(new Error("network error"), {status: 0, code: "NETWORK", details: null});
  }
  let data = null;
  try { data = await res.json(); } catch (e) {}
  if (res.status === 401 && data?.code === "SIGN_IN_REQUIRED" && csrf) onSignedOut();
  if (!res.ok){
    const err = new Error(data?.message || `${res.status} ${res.statusText}`);
    Object.assign(err, {status: res.status, code: data?.code || null, details: data?.details || null});
    throw err;
  }
  return data;
}

export const api = {
  settings: () => call("GET", "/api/settings"),
  me: () => call("GET", "/api/me"),
  signup: fields => call("POST", "/api/auth/signup", JSON.stringify(fields)),
  login: (email, password) => call("POST", "/api/auth/login", JSON.stringify({email, password})),
  logout: () => call("POST", "/api/auth/logout"),
  adminUsers: async () => (await call("GET", "/api/admin/users")).users,
  adminAction: (id, action) => call("PATCH", `/api/admin/users/${enc(id)}`, JSON.stringify({action})),
  adminResetPassword: async id => (await call("POST", `/api/admin/users/${enc(id)}/password`)).password,
  dashboard: () => call("GET", "/api/me/dashboard"),
  samples: async () => (await call("GET", "/api/samples")).samples,
  openSample: (name, role) => call("POST", `/api/samples/${enc(name)}`, JSON.stringify({uploaded_by: role})),
  listCases: async () => (await call("GET", "/api/cases")).cases,
  // files: [{file, name}] in upload order (= the order of the parts sent to the gateway)
  createCase: (meta, files) => {
    const fd = new FormData();
    fd.append("case", JSON.stringify(meta));
    files.forEach(f => fd.append("documents", f.file, f.name));
    return call("POST", "/api/cases", fd);
  },
  updateCase: (id, fields) => call("PATCH", `/api/cases/${enc(id)}`, JSON.stringify(fields)),
  sendCase: (id, sameKey) => call("POST", `/api/cases/${enc(id)}/send`, JSON.stringify({same_key: !!sameKey})),
  gateway: () => call("GET", "/api/gateway"),
  deleteCase: id => call("DELETE", `/api/cases/${enc(id)}`),
  documentUrl: (id, docId) => `/api/cases/${enc(id)}/documents/${enc(docId)}`,
  saveReview: (id, review, state) => call("PUT", `/api/cases/${enc(id)}/review`, JSON.stringify({review, review_state: state})),
  saveReport: (id, kind, html, final = false) => call("POST", `/api/cases/${enc(id)}/reports`, JSON.stringify({kind, html, final})),
  listReports: async id => (await call("GET", `/api/cases/${enc(id)}/reports`)),
  reportUrl: (id, file) => `/api/cases/${enc(id)}/reports/${enc(file)}`,
  listFeedback: async assessmentId => (await call("GET", "/api/feedback" + (assessmentId ? `?assessment_id=${enc(assessmentId)}` : ""))).feedback,
  createFeedback: note => call("POST", "/api/feedback", JSON.stringify(note)),
  updateFeedback: (id, fields) => call("PATCH", `/api/feedback/${enc(id)}`, JSON.stringify(fields)),
  deleteFeedback: id => call("DELETE", `/api/feedback/${enc(id)}`),
  feedbackExportUrl: (format, assessmentId) => `/api/feedback/export?format=${enc(format)}` + (assessmentId ? `&assessment_id=${enc(assessmentId)}` : ""),
};
