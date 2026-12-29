// Shared UI state. Modules read and change S; after a change they call render().
// cases come from the TRLens server (GET /api/cases) and are rebuilt on every refresh; per-case UI state
// that must survive a refresh (open accordion rows, preview page) lives in S.ui[case id].

export const S = {
  lang: "en",
  role: "developer",    // developer | tto: the screen shown (one app: PPT "two users, in one workflow")
  accounts: "off",      // off: no accounts, the demo PIN opens TTO mode | server: signed-in accounts (auth.js)
  me: null,             // accounts "server": GET /api/me's user {id, role, email, display_name, tto_status}
  allowSignup: false,   // accounts "server": the sign-in screen offers to create an account
  gw: {url: null, cfg: null, cfgErr: null, err: null},   // cfg: the gateway's GET /stage2/v1/config (via /api/gateway)
  sampleMode: false,    // the server was started in sample mode (scripts/start_sample.sh): sample jobs only
  samples: [],          // GET /api/samples in sample mode
  draft: [],            // files being prepared: {uid, file, name, size, pages, sha256, err}
  batch: "separate",    // several PDFs: "separate" = one assessment per PDF, "together" = one job of up to 3 PDFs
  cases: [],            // UI cases, see queue.js toUi()
  activeId: null,
  ui: {},               // case id -> {open:Set|null, pv:number}
  filter: {review: "all", by: "all"},
  listOpen: false,      // the list of earlier assessments is folded until opened (keeps the page short)
  lastErr: null, submitting: false, startErr: null, inspecting: 0,
  backendDown: false,
  fbMode: false, panelOpen: false, includeNotes: true,
  seq: 0,
};

// The developer sees the assessments started on the developer screen; the TTO sees all. Sample mode shows
// only samples and the normal mode only live cases: the two are never mixed in one list.
export const visible = c => S.sampleMode === !!c.sample && (S.role === "tto" || c.uploaded_by === "developer");
export const active = () => { const c = S.cases.find(x => x.id === S.activeId); return c && visible(c) ? c : undefined; };
export const inFlight = c => !!c && ["submitting", "queued", "running"].includes(c.status);
export const isFinal = c => !!c && ["completed", "abstained", "failed", "error"].includes(c.status);
// The criteria view: a finished job whose result has an assessment (completed or abstained).
export const hasResult = c => !!(c && c.result && (c.status === "completed" || c.status === "abstained"));
export const canReview = c => S.role === "tto" && isFinal(c) && !!c.result;
// accounts "server": an account with the TTO functions (an approved TTO officer or an administrator)
export const ttoAccount = () => ["tto", "admin"].includes(S.me?.role);
export const docOf = (c, id) => c?.docs.find(d => d.document_id === id || d.local_id === id)
  || {document_id: id, local_id: null, name: id, title: id, pages: null, available: false};

let renderFn = () => {};
export function setRenderer(fn){ renderFn = fn; }
export function render(){ renderFn(); }
