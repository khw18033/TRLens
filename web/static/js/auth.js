// Accounts (accounts "server", docs/DESIGN_F2_F3_ko.md 6): the sign-in screen, shown instead of the page
// until the user is signed in; the account menu in the top bar; the administrator's list of accounts.
// With accounts "off" nothing here is shown and the screen works as before (demo PIN, role.js).
// The screen only shows what the account may do: the server checks the account on every request.
import { S, ttoAccount } from "./state.js";
import { api, setCsrf, whenSignedOut } from "./api.js";
import { t } from "./i18n.js";
import { $, esc } from "./util.js";

const ENDED = "trlens.signedOut";      // sessionStorage: the session ended while the page was open
const MIN_PASSWORD = 10;               // as the server (app/accounts.py)
let ending = false;

// ---------------------------------------------------------------- start: signed in or the sign-in screen

// true: signed in (or accounts off), the page may start. false: the sign-in screen is shown instead.
export async function load(){
  document.body.dataset.accounts = S.accounts;
  if (S.accounts !== "server") return true;
  whenSignedOut(sessionEnded);
  try {
    const r = await api.me();
    S.me = r.user; setCsrf(r.user.csrf_token);
    document.body.dataset.auth = "in";
    return true;
  } catch (e){
    showGate(e.status === 401 ? null : "auth.err.network");
    return false;
  }
}

// A request answered "sign in required" while the page was in use: the session ended (unused for too
// long, signed out in another tab, or the account was disabled). Reload into the sign-in screen.
function sessionEnded(){
  if (ending) return;
  ending = true;
  try { sessionStorage.setItem(ENDED, "1"); } catch {}
  location.reload();
}

function showGate(noteKey){
  document.body.dataset.auth = "out";
  $("authGate").hidden = false;
  let ended = false;
  try { ended = sessionStorage.getItem(ENDED) === "1"; sessionStorage.removeItem(ENDED); } catch {}
  const key = noteKey || (ended ? "auth.ended" : null);
  $("authNote").hidden = !key;
  $("authNote").dataset.key = key || "";
  $("authTabUp").hidden = !S.allowSignup;
  setTab("in");
}

export function renderGate(){
  const n = $("authNote");
  if (n.dataset.key) n.textContent = t(n.dataset.key);
}

function setTab(which){
  const up = which === "up" && S.allowSignup;
  $("authTabIn").setAttribute("aria-selected", String(!up));
  $("authTabUp").setAttribute("aria-selected", String(up));
  $("loginForm").hidden = up;
  $("signupForm").hidden = !up;
  $("liErr").textContent = ""; $("suErr").textContent = "";
  (up ? $("suEmail") : $("liEmail")).focus();
}

function errorText(e){
  if (e.status === 0) return t("auth.err.network");
  const known = ["BAD_CREDENTIALS", "TOO_MANY_ATTEMPTS", "EMAIL_TAKEN", "SIGNUP_CLOSED", "INVALID_SIGNUP"];
  return known.includes(e.code) ? t("auth.err." + e.code) : t("auth.err.other", {msg: e.message});
}

async function submit(form, errEl, run){
  const btn = form.querySelector("button[type=submit]");
  errEl.textContent = "";
  btn.disabled = true;
  try {
    await run();
    location.reload();                 // start the page again, signed in
  } catch (e){
    errEl.textContent = e.local ? t(e.local) : errorText(e);
    btn.disabled = false;
  }
}

const refuse = key => Object.assign(new Error(key), {local: key});

// ---------------------------------------------------------------- account menu (top bar)

export function renderAccount(){
  const m = $("acctMenu");
  m.hidden = !S.me;
  if (!S.me) return;
  const u = S.me;
  $("acctName").textContent = u.display_name;
  const status = u.role === "developer" && u.tto_status === "pending" ? "acct.pending"
    : u.role === "developer" && u.tto_status === "rejected" ? "acct.rejected" : null;
  $("acctList").innerHTML = `
    <div class="acct-who"><b>${esc(u.display_name)}</b><span>${esc(u.email)}</span>
      <span class="chip acct-role">${esc(t("acct.role." + u.role))}</span></div>
    ${status ? `<p class="acct-note">${esc(t(status))}</p>` : ""}
    ${ttoAccount() ? `<p class="acct-note">${esc(t("acct.seesAll"))}</p>` : ""}
    ${u.role === "admin" ? `<button type="button" data-acct="admin">${esc(t("acct.manage"))}</button>` : ""}
    <button type="button" data-acct="signout">${esc(t("acct.signOut"))}</button>`;
}

function menuOpen(on){
  $("acctList").hidden = !on;
  $("acctBtn").setAttribute("aria-expanded", String(on));
}

async function signOut(){
  try { await api.logout(); } catch (e){ console.warn("sign-out failed", e); }
  setCsrf("");
  location.reload();
}

// ---------------------------------------------------------------- accounts (administrator)

let users = [], temp = null, adminErr = "";

async function openAdmin(){
  temp = null; adminErr = "";
  $("adminBody").innerHTML = `<p class="muted">${esc(t("adm.loading"))}</p>`;
  if (!$("adminDlg").open) $("adminDlg").showModal();
  await loadUsers();
}

async function loadUsers(){
  try { users = await api.adminUsers(); }
  catch (e){ adminErr = t("adm.err", {msg: e.message}); }
  renderAdmin();
}

// TTO requests waiting first, then in the order the accounts were made
const order = list => [...list].sort((a, b) => (b.tto_status === "pending" && b.role === "developer")
  - (a.tto_status === "pending" && a.role === "developer") || Number(a.id.slice(1)) - Number(b.id.slice(1)));

function actions(u){
  const out = [];
  if (u.role !== "admin"){
    if (u.tto_status === "pending" || u.tto_status === "rejected") out.push(["approve_tto", "adm.approve", "primary"]);
    if (u.tto_status === "pending") out.push(["reject_tto", "adm.reject", ""]);
    else if (u.role === "tto") out.push(["reject_tto", "adm.revoke", ""]);
  }
  if (u.disabled) out.push(["enable", "adm.enable", ""]);
  else if (u.id !== S.me?.id) out.push(["disable", "adm.disable", "danger"]);
  out.push(["reset", "adm.reset", ""]);
  return out;
}

export function renderAdmin(){
  if (!$("adminDlg").open) return;
  const waiting = users.filter(u => u.role === "developer" && u.tto_status === "pending").length;
  const rows = order(users).map(u => `
    <tr data-user="${esc(u.id)}" class="${u.disabled ? "off" : ""}">
      <td><b>${esc(u.display_name)}</b>${u.id === S.me?.id ? ` <span class="muted">(${esc(t("adm.you"))})</span>` : ""}
        <div class="muted small">${esc(u.email)}${u.organization ? " | " + esc(u.organization) : ""}</div></td>
      <td><span class="chip">${esc(t("acct.role." + u.role))}</span></td>
      <td>${esc(t("adm.tto." + u.tto_status))}</td>
      <td>${esc(t(u.disabled ? "adm.disabled" : "adm.active"))}</td>
      <td class="adm-acts">${actions(u).map(([act, key, cls]) =>
        `<button type="button" class="btn sm ${cls}" data-act="${act}" data-id="${esc(u.id)}">${esc(t(key))}</button>`).join("")}</td>
    </tr>
    ${temp && temp.id === u.id ? `<tr class="adm-temp"><td colspan="5">${esc(t("adm.tempPw", {name: u.display_name}))}
      <code id="admTempPw">${esc(temp.password)}</code> ${esc(t("adm.tempOnce"))}</td></tr>` : ""}`).join("");
  $("adminBody").innerHTML = `
    ${waiting ? `<p class="adm-waiting">${esc(t("adm.pendingN", {n: waiting}))}</p>` : ""}
    <p class="pin-err" role="alert">${esc(adminErr)}</p>
    <table class="adm-table"><thead><tr><th>${esc(t("adm.colUser"))}</th><th>${esc(t("adm.colAccount"))}</th>
      <th>${esc(t("adm.colTto"))}</th><th>${esc(t("adm.colState"))}</th><th>${esc(t("adm.colAct"))}</th></tr></thead>
      <tbody>${rows}</tbody></table>`;
}

async function adminAct(act, id){
  adminErr = ""; temp = null;
  try {
    if (act === "reset") temp = {id, password: await api.adminResetPassword(id)};
    else await api.adminAction(id, act);
  } catch (e){ adminErr = t("adm.err", {msg: e.message}); }
  await loadUsers();
}

// ---------------------------------------------------------------- wiring

export function init(){
  $("authTabIn").addEventListener("click", () => setTab("in"));
  $("authTabUp").addEventListener("click", () => setTab("up"));
  $("loginForm").addEventListener("submit", e => {
    e.preventDefault();
    submit($("loginForm"), $("liErr"), () => api.login($("liEmail").value.trim(), $("liPw").value));
  });
  $("signupForm").addEventListener("submit", e => {
    e.preventDefault();
    submit($("signupForm"), $("suErr"), () => {
      const pw = $("suPw").value;
      if (pw.length < MIN_PASSWORD) throw refuse("auth.err.pwShort");
      if (pw !== $("suPw2").value) throw refuse("auth.err.pwMatch");
      return api.signup({email: $("suEmail").value.trim(), display_name: $("suName").value.trim(),
        organization: $("suOrg").value.trim() || null, password: pw,
        account_type: document.querySelector('input[name="suType"]:checked')?.value || "developer"});
    });
  });
  $("acctBtn").addEventListener("click", () => menuOpen($("acctList").hidden));
  $("acctList").addEventListener("click", e => {
    const b = e.target.closest("[data-acct]");
    if (!b) return;
    menuOpen(false);
    if (b.dataset.acct === "signout") signOut();
    if (b.dataset.acct === "admin") openAdmin();
  });
  document.addEventListener("click", e => { if (!e.target.closest("#acctMenu")) menuOpen(false); });
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("acctList").hidden){ menuOpen(false); $("acctBtn").focus(); } });
  $("adminBody").addEventListener("click", e => {
    const b = e.target.closest("[data-act]");
    if (b){ b.disabled = true; adminAct(b.dataset.act, b.dataset.id); }
  });
}
