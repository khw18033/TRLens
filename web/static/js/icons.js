// Inline SVG icons (no icon font, no external files).
import { t } from "./i18n.js";

export const IC = {
  met:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.5 8.5l3 3 6-7"/></svg>`,
  notmet:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>`,
  insuff:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M3.5 8h9"/></svg>`,
  notassessed:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="5.5" stroke-dasharray="2.5 2.5"/></svg>`,
  run:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M8 2a6 6 0 1 0 6 6"/></svg>`,
  clock:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="6"/><path d="M8 5v3l2 1.5"/></svg>`,
  shield:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 1.5l5 2v4c0 3.2-2.2 5.6-5 7-2.8-1.4-5-3.8-5-7v-4z"/><path d="M5.8 8l1.6 1.6 3-3.2"/></svg>`,
  plus:`<svg class="plus" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>`,
  arrow:`<svg class="arrow" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 8h11M9 4l4 4-4 4"/></svg>`,
  file:`<svg class="fi" viewBox="0 0 30 36" aria-hidden="true"><path d="M3 1h17l8 8v24a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V3a2 2 0 0 1 2-2z" fill="#fff" stroke="#c9cdd2"/><path d="M20 1v8h8" fill="none" stroke="#c9cdd2"/><rect x="4" y="21" width="20" height="9" rx="2" fill="#dc3c3d"/><text x="14" y="28" text-anchor="middle" font-size="6.5" font-weight="700" fill="#fff" font-family="Arial">PDF</text></svg>`,
  case:`<svg class="fi" viewBox="0 0 30 36" aria-hidden="true"><path d="M7 5h15l6 6v20a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2z" fill="#fff" stroke="#c9cdd2"/><path d="M3 9v22a3 3 0 0 0 3 3h17" fill="none" stroke="#c9cdd2"/><rect x="8" y="20" width="16" height="8" rx="2" fill="#1765c7"/><text x="16" y="26.4" text-anchor="middle" font-size="6" font-weight="700" fill="#fff" font-family="Arial">CASE</text></svg>`,
  badfile:`<svg class="fi" viewBox="0 0 30 36" aria-hidden="true"><path d="M3 1h17l8 8v24a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V3a2 2 0 0 1 2-2z" fill="#fff" stroke="#e8a5a2"/><path d="M20 1v8h8" fill="none" stroke="#e8a5a2"/><path d="M10 18l10 10M20 18L10 28" stroke="#dc3c3d" stroke-width="2.2" stroke-linecap="round"/></svg>`,
  warn:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2l6.5 11.5h-13z"/><path d="M8 6.5v3M8 11.8h.01"/></svg>`,
  info:`<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="8" cy="8" r="6"/><path d="M8 7.5v3.5M8 5h.01"/></svg>`,
  stateFail:`<svg class="state-ico" viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r="30" fill="#fdeceb"/><path d="M23 23l18 18M41 23L23 41" stroke="#b3261e" stroke-width="5" stroke-linecap="round"/></svg>`,
  empty:`<svg class="empty-ill" viewBox="0 0 72 72" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true"><path d="M18 8h26l12 12v40a4 4 0 0 1-4 4H18a4 4 0 0 1-4-4V12a4 4 0 0 1 4-4z"/><path d="M44 8v12h12M24 36h24M24 44h24M24 52h14"/></svg>`,
  check:`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7"/></svg>`,
};
export const SKEY = {met:"s.met",notmet:"s.notmet",insuff:"s.insuff",notassessed:"s.notassessed"};
export const statusChip = s => `<span class="chip ${s}">${IC[s]}${t(SKEY[s])}</span>`;
