// About and Licenses dialogs, opened from the top bar and the footer ([data-dlg]).
// Their text is the backend's pages GET /about and GET /licenses (templates/about.html, licenses.html):
// the first open reads the page's <main id="content"> into the dialog. Every screen language is in it (data-l);
// main.js setLang shows one.
import { S } from "./state.js";
import { LANGS } from "./i18n.js";
import { $ } from "./util.js";

const SRC = {aboutDlg: ["/about", "aboutBody"], licDlg: ["/licenses", "licBody"]};

const MSG = {
  missing: {en: f => `The ${f} file is not included in this installation.`, ko: f => `이 설치본에는 ${f} 파일이 들어 있지 않습니다.`,
            fil: f => `Hindi kasama sa installation na ito ang file na ${f}.`, hi: f => `इस इंस्टॉलेशन में ${f} फ़ाइल शामिल नहीं है।`},
  failed: {en: () => "This could not be loaded from the TRLens server. Close and open this window to try again.",
           ko: () => "TRLens 서버에서 내용을 불러오지 못했습니다. 창을 닫았다가 다시 열면 다시 시도합니다.",
           fil: () => "Hindi ito ma-load mula sa TRLens server. Isara at buksan muli ang window na ito para subukang muli.",
           hi: () => "इसे TRLens सर्वर से लोड नहीं किया जा सका। फिर से कोशिश करने के लिए यह विंडो बंद करके दोबारा खोलें।"},
};

// a message in every screen language (main.js setLang and show() pick one)
function note(kind, file){
  return LANGS.map(l => {
    const p = document.createElement("p");
    p.className = "muted"; p.dataset.l = l; p.textContent = MSG[kind][l](file);
    return p;
  });
}

function show(box, nodes){
  box.replaceChildren(...nodes);
  box.querySelectorAll("[data-l]").forEach(el => { el.hidden = el.dataset.l !== S.lang; });
}

const loaded = {};
function load(id){
  const [url, boxId] = SRC[id], box = $(boxId);
  loaded[id] ??= fetch(url, {cache: "no-store"})
    .then(r => { if (!r.ok) throw new Error(url + " " + r.status); return r.text(); })
    .then(html => {
      const main = new DOMParser().parseFromString(html, "text/html").getElementById("content");
      if (!main) throw new Error(url + ": no <main id=\"content\">");
      main.querySelectorAll("h1").forEach(h => h.remove());          // the dialog has its own title
      // a licence file the backend could not read comes empty: say so instead of an empty box
      main.querySelectorAll("pre[data-file]").forEach(pre => {
        const text = pre.textContent.trim();
        if (!text || /^\{\{.*\}\}$/.test(text)) pre.replaceWith(...note("missing", pre.getAttribute("aria-label")));
      });
      show(box, [...main.childNodes].map(n => document.importNode(n, true)));
    })
    .catch(e => { delete loaded[id]; console.warn("could not load " + url, e); show(box, note("failed")); });
  return loaded[id];
}

export function openInfo(id){
  load(id);
  $(id).showModal();
}

export function init(){
  document.querySelectorAll("[data-dlg]").forEach(b => b.addEventListener("click", () => openInfo(b.dataset.dlg)));
  document.querySelectorAll("dialog [data-close]").forEach(b => b.addEventListener("click", () => b.closest("dialog").close()));
}
