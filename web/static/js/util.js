// Small helpers shared by every module.

export const $ = id => document.getElementById(id);

export function esc(s){
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

// FNV-1a; only for stable pseudo-random layout and ids, never for security.
export function hash(s){ let h = 2166136261; for (const c of String(s)){ h ^= c.charCodeAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
export function hex(s){ return [hash(s), hash("x"+s), hash("y"+s), hash("z"+s)].map(x => x.toString(16).padStart(8, "0")).join(""); }
export const rid = () => Math.random().toString(16).slice(2, 10).padEnd(8, "0");
export const hex32 = () => rid() + rid() + rid() + rid();

export function fmtSize(b){ return b > 1048576 ? (b/1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b/1024)) + " KB"; }
export function fmtTime(ms){ const s = Math.max(0, Math.floor(ms/1000)); return `${Math.floor(s/60)}:${String(s%60).padStart(2, "0")}`; }
export function clock(ts){ return ts ? new Date(ts).toTimeString().slice(0, 8) : "-"; }
export function firstSentence(s){ const m = String(s).match(/^.*?\.(\s|$)/); return (m ? m[0] : String(s)).trim(); }
