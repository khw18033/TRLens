// Who is using the screen: technology developer (default) or TTO officer. One button at the right of the
// top bar: for the developer it opens TTO mode; in TTO mode it shows the mode and goes back to the
// developer screen. TTO mode lasts for this tab only.
// accounts "off": the button asks for the officer PIN, a demo access check, not security.
// accounts "server": no PIN. The button is there only for an account with the TTO functions, and the
// server checks the account on every request whatever the screen shows (docs/DESIGN_F2_F3_ko.md, 6).
import { S, render, ttoAccount } from "./state.js";
import { TTO_PIN } from "./config.js";
import { t } from "./i18n.js";
import { $ } from "./util.js";
import { IC } from "./icons.js";
import * as feedback from "./feedback.js";

const KEY = "trlens.tto";
const LOCK = `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="7" width="10" height="7.5" rx="1.5"/><path d="M5.2 7V5a2.8 2.8 0 0 1 5.6 0v2"/></svg>`;

export function savedRole(){
  if (S.accounts === "server" && !ttoAccount()) return "developer";
  try { return sessionStorage.getItem(KEY) === "1" ? "tto" : "developer"; } catch { return "developer"; }
}

function setRole(r){
  if (r === S.role) return;
  if (S.fbMode) feedback.setFbMode(false);
  feedback.setPanel(false);
  S.role = r;
  try { r === "tto" ? sessionStorage.setItem(KEY, "1") : sessionStorage.removeItem(KEY); } catch {}
  render();
}

export function renderRole(){
  const b = $("roleBtn"), tto = S.role === "tto";
  b.hidden = S.accounts === "server" && !ttoAccount();
  b.classList.toggle("on", tto);
  b.setAttribute("aria-pressed", String(tto));
  b.title = t(tto ? "role.exitTip" : S.accounts === "server" ? "role.enterTipAcct" : "role.enterTip");
  b.innerHTML = tto
    ? `${IC.shield}<span class="rb-mode">${t("role.ttoMode")}</span><span class="rb-act">${t("role.exit")}</span>`
    : `${LOCK}<span class="rb-mode">${t("role.tto")}</span>`;
  document.body.dataset.role = S.role;
}

function openPin(){
  $("pinIn").value = ""; $("pinErr").textContent = ""; $("pinIn").classList.remove("bad");
  $("pinDlg").showModal(); $("pinIn").focus();
}

export function init(){
  $("roleBtn").addEventListener("click", () => {
    if (S.role === "tto") setRole("developer");
    else if (S.accounts !== "server") openPin();
    else if (ttoAccount()) setRole("tto");
  });
  $("pinCancel").addEventListener("click", () => $("pinDlg").close());
  $("pinForm").addEventListener("submit", e => {
    e.preventDefault();
    const inp = $("pinIn");
    if (inp.value.trim() === TTO_PIN){ $("pinDlg").close(); setRole("tto"); return; }
    $("pinErr").textContent = t("pin.wrong");
    inp.classList.add("bad"); inp.select();
  });
  $("pinIn").addEventListener("input", () => { $("pinErr").textContent = ""; $("pinIn").classList.remove("bad"); });
}
