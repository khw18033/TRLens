export const UI_VERSION = "0.2.0";
// Gateway limits (contract Config: max_documents, max_document_bytes, max_total_pages) and the
// total size of one request ("80 MiB total maximum").
export const LIMITS = {docs: 3, bytes: 50 * 1024 * 1024, totalBytes: 80 * 1024 * 1024, pages: 300};
// PDFs that can be added at once when each is assessed on its own (one gateway job per PDF).
export const MAX_BATCH = 10;
// TRLens server list refresh while a case is in flight; first gateway poll when no Retry-After was given.
// A submission the gateway refuses with 429 (too many requests) is sent again by itself, with the same key,
// after Retry-After (at least 1 s, at most RATE_WAIT_MAX_S), up to RATE_RETRIES times; then it shows the error.
export const RATE_RETRIES = 3, RATE_WAIT_MAX_S = 60;
export const POLL_MS = 1500, POLL_HIDDEN_MS = 5000, RETRY_DOWN_MS = 3000, DEFAULT_RETRY_S = 2;
// A job that stays queued or running longer than this is shown as slow (the screen keeps polling).
export const SLOW_MS = 15 * 60 * 1000;
// TTO officer mode PIN (role.js). A demo access check only: there are no accounts, so this is
// not authentication; officer accounts are future work.
export const TTO_PIN = "2026";
