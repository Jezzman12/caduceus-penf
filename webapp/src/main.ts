import './style.css';
import { decodeLooksBin, encodeBundlesBin, hasTone, nameProblem, PackError, validatePack, type Problem, FW_LATEST, firmware, setFirmware, type Fw } from './format';
import {
  ARTS, HALO_CHOICES, MAX_LOOKS, MONO_FILTERS, NAME_MAX, NOTE_MAX, PACK_SCHEMA, SECTORS, SLOT_NAMES, TONE_KEYS, blankLook, cloneLook, haloChoice, haloLabel, setHaloChoice, profileHalo, setProfileHalo,
  exportable, defaultProfile, parsePack, toneIsZero, toneLimit, profileOf, type FilmGrain, type Grain, type Look, type Pack, type Sharp, type SlotName, type Tone,
  CURVES, CURVE_LABEL, MATRIX_MAX, matrixIsZero, NAMED_MIXES, type Curve,
} from './pack';
import { History } from './history';
import { fromLibrary, libraryOrigin, migratePack, originRef, replaceRetiredLooks, resetLook, standardPack } from './reset';
import { PRESETS, defaultPreset, legacyPreset, presetById, presetOf, presetsOfKind, type PresetPack } from './packs';
import { renderLook } from './preview';
import { decodeLookCode, decodePackCode, encodeLookCode, encodePackCode, isPackCode } from './sharecode';
import { makeZip } from './zip';
import { namesBin } from './om3names';
import { COLORS, OM3, PER, SHARP, profilesBin, sharpLabel, validateBank, type Fw as Om3Fw } from './om3';
import { CAMERAS, type Cam } from './cameras';
import {
  PENF_BW_DEFAULT_RGB, PENF_BW_PRESETS, PENF_GRAIN_OPTS, PENF_MAX_BW, PENF_MAX_COLOR, PENF_MAX_LOOKS,
  decodePenfPfcr, encodePenfPfcr, penfCounts, penfDialTags, penfGrainLevel, resolveBwRgb, validatePenfPack,
} from './penf_pfcr';
import { OM3_FWS, OM3_REPO, decodeOm3Code, isOm3Code, looksBinImport, om3Fw, om3LinkBank, om3LinkLook, om3PreviewLook, packToBank, setOm3Fw } from './targets/om3';
import { rrpreset } from './rapidraw';
import { TARGETS, targetById } from './targets';
import { recipeCard } from './targets/recipe';
import { previewToneLut } from './tone';
import { SPLIT_COLOURS, SPLIT_MAX, hasSplit } from './split';
import { MIX_ROWS, applyMix, fullMatrix, mixState, setMixEntry, testChart } from './colourmix';

// ---------------------------------------------------------------- state
// Standard 1.0 = the built-in library before preset packs: saved packs from then are migrated against it (below).
const LIBRARY = legacyPreset().pack;
const STORE = 'caduceus.penf.pack.v1', STORE_V1 = 'caduceus.pack.v1', STORE_LIB = 'caduceus.penf.library';
// '+m2': forces one more migration pass for packs saved before tone fingerprints were handled
const LIB_VERSION: string = (legacyPreset().stamp ?? 'dev') + '+penf1';
const SAMPLES = [
  { id: 'neon', label: 'Neon' }, { id: 'harbour', label: 'Harbour' }, { id: 'portrait', label: 'Portrait' },
  { id: 'forest', label: 'Forest' }, { id: 'brasserie', label: 'Night' },
];
const SWATCH = ['#e3c22f', '#e8932e', '#e0602a', '#d03434', '#c43c92', '#8a52c6', '#3d5bd0', '#3d8bd0', '#2fb2c6',
  '#2fb28c', '#45a845', '#9fc63b'];
type Tab = 'hue' | 'light' | 'sat';

let libNotice = '';   // before S: startPack() sets it
const S = {
  pack: startPack(),
  sel: 0,
  tab: 'hue' as Tab,
  image: 'harbour',
  advice: true,
  compare: false,
  grain: 'off' as FilmGrain,   // preview only: the COLOR profile's Grain (E-P7)
  browse: false,               // the editor pane shows the preset pack browser
  peek: null as { look: Look; from: string } | null,   // a preset look shown in the preview without adding it
  split: loadSplit(),          // preview: before / after divider on the photo
  cut: 50,                     // its position, % of the preview width (original on the left)
};
function loadSplit() { try { return localStorage.getItem('caduceus-pv-split') !== '0'; } catch { return true; } }
const GRAIN_OPTS: [FilmGrain, string][] = [['off', 'Off'], ['low', 'Low'], ['med', 'Med'], ['high', 'High']];
const NR_OPTS: [Grain, string][] = [['off', 'Camera'], ['standard', 'Std'], ['fine', 'Low'], ['film', 'Off']];
const SHARP_OPTS: [Sharp, string][] = [['camera', 'Camera'], ['off', 'Off']];
// v0.36: the camera's one Halo dial (Yellow High .. Off .. Red High), plus Look (follow the look). A bare Low / Med / High
// from an older pack (no colour: the look's) shows as its own choice until changed.
const HALO_OPTS: [string, string][] = [['look', 'Look'], ['amber-high', 'Yellow High'], ['amber-med', 'Yellow Med'], ['amber-low', 'Yellow Low'],
  ['off', 'Off'], ['red-low', 'Red Low'], ['red-med', 'Red Med'], ['red-high', 'Red High']];
const HALO_BARE: [string, string][] = [['low', 'Low (look colour)'], ['med', 'Med (look colour)'], ['high', 'High (look colour)']];

/** The saved pack brought up to the current built-in library (or the default preset pack for a first visit). */
function startPack(): Pack {
  const stored = loadStored();
  const swap = stored ? replaceRetiredLooks(stored, LIBRARY) : null;
  const saved = swap ? swap.pack : stored;
  if (swap?.replaced) {
    libNotice = 'Nostalgic has been replaced by Provia 400 in your saved pack.';
    try { localStorage.setItem(STORE, JSON.stringify(swap.pack)); } catch { /* private mode */ }
  }
  let prev: { version?: string; names?: string[] } = {};
  try { prev = JSON.parse(localStorage.getItem(STORE_LIB) ?? '{}'); } catch { /* none */ }
  const stamp = () => { try { localStorage.setItem(STORE_LIB, JSON.stringify({ version: LIB_VERSION, names: LIBRARY.looks.map((l) => l.name) })); } catch { /* private mode */ } };
  if (!saved) { stamp(); return standardPack(defaultPreset().pack); }
  if (prev.version === LIB_VERSION) return saved;
  const m = migratePack(saved, LIBRARY, prev.names);
  stamp();
  if (m.updated || m.added)
    libNotice = (libNotice ? libNotice + ' ' : '') + `Film library updated to v${LIB_VERSION}: ${m.updated} look${m.updated === 1 ? '' : 's'} refreshed` +
      (m.added ? `, ${m.added} added` : '') + '. Your own and edited looks are unchanged.';
  try { localStorage.setItem(STORE, JSON.stringify(m.pack)); } catch { /* private mode */ }
  return m.pack;
}

function loadStored(): Pack | null {
  try {
    const s = localStorage.getItem(STORE);
    if (s) return parsePack(JSON.parse(s));
    // v1 storage predates Look.origin: looks named like a library look are taken to be that look (for Reset look).
    const old = localStorage.getItem(STORE_V1);
    if (!old) return null;
    const p = parsePack(JSON.parse(old));
    for (const l of p.looks) if (LIBRARY.looks.some((o) => o.name === l.name)) l.origin = l.name;
    return p;
  } catch { return null; }
}
let saveTimer = 0;
function flush() { clearTimeout(saveTimer); try { localStorage.setItem(STORE, JSON.stringify(S.pack)); } catch { /* private mode */ } }
function persist() { clearTimeout(saveTimer); saveTimer = window.setTimeout(flush, 250); }
window.addEventListener('pagehide', flush);

// ---------------------------------------------------------------- undo / redo
// Every edit calls save(). Continuous edits (slider drags, typing) run inside draft(): they are saved but only become
// an undo step at the end of the gesture (the input's change event: pointer-up, blur or Enter) via checkpoint().
const hist = new History(JSON.stringify(S.pack), 200);
let drafting = false;
function save() { persist(); if (!drafting) checkpoint(); }
function draft(f: () => void) { drafting = true; try { f(); } finally { drafting = false; } }
function checkpoint() { hist.commit(JSON.stringify(S.pack)); undoUi(); }
function undoUi() {
  const u = document.getElementById('undo') as HTMLButtonElement | null, r = document.getElementById('redo') as HTMLButtonElement | null;
  if (u) u.disabled = !hist.canUndo;
  if (r) r.disabled = !hist.canRedo;
}
function step(dir: 'undo' | 'redo') {
  checkpoint();
  const s = dir === 'undo' ? hist.undo() : hist.redo();
  if (s === null) return;
  const prev = S.pack;
  S.pack = parsePack(JSON.parse(s));
  const n = S.pack.looks.length;
  const k = S.pack.looks.findIndex((l, i) => JSON.stringify(l) !== JSON.stringify(prev.looks[i]));
  S.sel = Math.max(0, Math.min(k >= 0 ? k : S.sel, n - 1));
  persist(); renderAll(); undoUi();
}
const isTextField = (t: EventTarget | null) => t instanceof HTMLTextAreaElement || (t instanceof HTMLElement && t.isContentEditable) ||
  (t instanceof HTMLInputElement && !['range', 'checkbox', 'radio', 'button', 'submit', 'reset', 'color', 'file'].includes(t.type));
document.addEventListener('keydown', (e) => {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || isTextField(e.target) || document.querySelector('dialog[open]')) return;
  const k = e.key.toLowerCase();
  if (k === 'z') step(e.shiftKey ? 'redo' : 'undo');
  else if (k === 'y' && !e.shiftKey) step('redo');
  else return;
  e.preventDefault();
});
const cur = (): Look | undefined => S.pack.looks[S.sel];

// ---------------------------------------------------------------- DOM helpers
type Attrs = Record<string, unknown>;
function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Attrs = {}, ...kids: (Node | string | null | false | undefined)[]): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2).toLowerCase(), v as EventListener);
    else if (k === 'class') el.className = String(v);
    else if (k === 'value') (el as HTMLInputElement).value = String(v);
    else if (k === 'checked') (el as HTMLInputElement).checked = Boolean(v);
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of kids) if (c !== null && c !== false && c !== undefined) el.append(c);
  return el;
}
const $ = <T extends HTMLElement>(sel: string) => document.querySelector(sel) as T;

/** Line icons (24-unit grid, drawn with currentColor). Static markup only. */
const ICONS: Record<string, string> = {
  undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
  redo: '<path d="m15 14 5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
  up: '<path d="m18 15-6-6-6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  grip: '<g fill="currentColor" stroke="none"><circle cx="9" cy="6" r="1.5"/><circle cx="15" cy="6" r="1.5"/><circle cx="9" cy="12" r="1.5"/><circle cx="15" cy="12" r="1.5"/><circle cx="9" cy="18" r="1.5"/><circle cx="15" cy="18" r="1.5"/></g>',
  packs: '<rect x="3" y="4" width="18" height="6" rx="1.5"/><rect x="3" y="14" width="18" height="6" rx="1.5"/>',
  check: '<path d="M20 6 9 17l-5-5"/>',
  camera: '<path d="M14.5 4h-5L7.5 7H4a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h16a1 1 0 0 0 1-1V8a1 1 0 0 0-1-1h-3.5z"/><circle cx="12" cy="13" r="3.5"/>',
};
function icon(name: string): HTMLElement {
  const s = h('span', { class: 'ic', 'aria-hidden': 'true' });
  s.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">${ICONS[name]}</svg>`;
  return s;
}
function brandMark(): HTMLElement {
  return h('span', { class: 'mark', 'aria-hidden': 'true' },
    h('img', { src: './penf-logo.png', alt: 'LookPenF', width: 28, height: 28 }));
}

function download(name: string, data: Uint8Array | string, type = 'application/octet-stream') {
  const url = URL.createObjectURL(new Blob([data as BlobPart], { type }));
  const a = h('a', { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

let toastTimer = 0;
function toast(msg: string, kind: 'ok' | 'err' = 'ok') {
  const t = $('#toast');
  t.textContent = msg;
  t.className = `toast show ${kind}`;
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => (t.className = 'toast'), 3200);
}

function modal(title: string, body: Node, actions: (HTMLElement | null)[] = []): HTMLDialogElement {
  const dlg = h('dialog', { class: 'modal' },
    h('form', { method: 'dialog', class: 'modal-head' }, h('h2', {}, title), h('button', { class: 'icon', 'aria-label': 'Close' }, '×')),
    h('div', { class: 'modal-body' }, body),
    actions.length ? h('div', { class: 'modal-actions' }, ...actions) : null);
  dlg.addEventListener('close', () => dlg.remove());
  document.body.append(dlg);
  dlg.showModal();
  return dlg;
}

async function copy(text: string, what = 'Copied') {
  try { await navigator.clipboard.writeText(text); toast(what); } catch { toast('Copy failed: select the text and copy it by hand', 'err'); }
}

const shareBase = () => location.origin + location.pathname;

// ---------------------------------------------------------------- layout
function shell() {
  const app = $('#app');
  app.replaceChildren(
    h('div', { class: 'ambient', id: 'ambient', 'aria-hidden': 'true' }),
    h('header', { class: 'top' },
      h('div', { class: 'brand' }, brandMark(), h('span', { class: 'word' }, 'LookPenF'),
        h('span', { class: 'sub' }, 'Caduceus for Pen F')),
      h('nav', { class: 'actions', 'aria-label': 'Pack' },
        h('span', { class: 'tb-group undo-btns' },
          h('button', { id: 'undo', class: 'icon', title: 'Undo (Ctrl+Z)', 'aria-label': 'Undo', disabled: true, onclick: () => step('undo') }, icon('undo')),
          h('button', { id: 'redo', class: 'icon', title: 'Redo (Ctrl+Shift+Z)', 'aria-label': 'Redo', disabled: true, onclick: () => step('redo') }, icon('redo'))),
        h('span', { class: 'tb-group' },
          menu('New', [
            ...PRESETS.map((p): [string, () => void] => [`Start from ${p.label}${p === defaultPreset() ? ' (default)' : ''}`, () => newPack(p)]),
            ['Mix looks from packs…', () => openBrowser()],
            ['Empty pack', () => newPack(null)],
          ], 'ghost'),
          h('button', { class: 'ghost', onclick: openFile }, 'Open…'),
          h('button', { class: 'ghost', onclick: pasteDialog }, 'Paste code'),
          h('button', { class: 'ghost', onclick: sharePack }, 'Share pack')),
        h('span', { class: 'tb-group' },
          h('button', { class: 'ghost', onclick: () => (CAM === 'penf' ? penfInstallDialog() : CAM === 'om3' ? om3InstallDialog() : installDialog()) }, 'Install firmware'),
          h('button', { class: 'ghost', onclick: aboutDialog }, 'About'))),
      h('div', { class: 'top-end' },
        h('button', { id: 'fw-btn', class: 'cam-chip', title: 'Your camera and firmware', onclick: () => setupDialog() }, ...fwChip()),
        h('button', { class: 'primary', onclick: exportDialog }, 'Export'))),
    h('main', { class: 'layout' },
      h('aside', { class: 'pane list-pane', id: 'list' }),
      h('section', { class: 'pane preview-pane', id: 'preview' }),
      h('section', { class: 'pane editor-pane', id: 'editor' })),
    h('footer', { class: 'foot' },
      h('span', {}, 'Caduceus is an unofficial, community firmware mod. Files are made in your browser; nothing is uploaded.'),
      h('a', { href: './samples/CREDITS.md', target: '_blank', rel: 'noopener' }, 'Image credits (CC0)')),
    h('div', { id: 'toast', class: 'toast', role: 'status', 'aria-live': 'polite' }),
    h('input', { type: 'file', id: 'file', accept: '.json,application/json,.bin,.BIN', hidden: true, onchange: onFile }),
    h('input', { type: 'file', id: 'photo', accept: 'image/*', hidden: true, onchange: onPhoto }));
  buildPreview();
}

function menu(label: string, items: [string, () => void][], cls = ''): HTMLElement {
  const d = h('details', { class: `menu ${cls}` }, h('summary', {}, label, icon('down')),
    h('div', { class: 'menu-items' }, ...items.map(([t, f]) => h('button', { onclick: () => { d.open = false; f(); } }, t))));
  document.addEventListener('click', (e) => { if (!d.contains(e.target as Node)) d.open = false; });
  return d;
}

function renderAll() {
  renderList();
  renderEditor();
  schedulePreview();
}

// ---------------------------------------------------------------- look list
const SLOT_SHORT = (s: SlotName) => (s.startsWith('COLOR') ? 'C' : 'M') + s.slice(-1);
/** Can look `l` go in starter slot `s`? COLOR slots take colour looks; MONO slots take any look without a tone. */
const slotOk = (s: SlotName, l: Look) => (s.startsWith('COLOR') ? l.kind !== 'mono' : !hasTone(l));
const slotsVisible = () => CAM === 'ep7';   // BUNDLES.BIN starter slots are an E-P7 file
const maxLooks = () => (CAM === 'penf' ? PENF_MAX_LOOKS : MAX_LOOKS);
const validateCurPack = (p: Pack) => (CAM === 'penf' ? validatePenfPack(p) : validatePack(p));

function renderList() {
  const el = $('#list');
  const p = S.pack;
  const problems = validateCurPack(p);
  const bad = new Set(problems.map((x) => x.look).filter((x) => x !== undefined));
  const n = p.looks.length;
  const penfTags = CAM === 'penf' ? penfDialTags(p.looks) : null;
  const penfCnt = CAM === 'penf' ? penfCounts(p) : null;
  const mixed = new Set(p.looks.map((l) => presetOf(l)?.id).filter(Boolean)).size > 1;   // tag each look with its pack
  const inSlots = (i: number) => SLOT_NAMES.filter((s) => p.slots[s] === i);
  const ol = h('ol', { class: 'looks', 'data-drop': 'list', 'aria-label': 'Looks in this pack' }, ...p.looks.map((l, i) => {
    const slots = inSlots(i);
    const pt = penfTags?.[i];
    const li = h('li', {
      class: `look${i === S.sel ? ' sel' : ''}${bad.has(i) || pt?.over ? ' bad' : ''}`, tabindex: 0, 'data-drop': 'row', 'data-i': i,
      'aria-current': i === S.sel ? 'true' : undefined,
      onclick: () => { S.sel = i; S.browse = false; S.peek = null; renderAll(); },
      onkeydown: (e: KeyboardEvent) => {
        if (e.target !== li) return;
        if (e.key === 'ArrowUp' && e.altKey) { move(i, i - 1); e.preventDefault(); }
        else if (e.key === 'ArrowDown' && e.altKey) { move(i, i + 1); e.preventDefault(); }
        else if (e.key === 'ArrowUp' && i > 0) { S.sel = i - 1; renderAll(); focusSel(); e.preventDefault(); }
        else if (e.key === 'ArrowDown' && i < n - 1) { S.sel = i + 1; renderAll(); focusSel(); e.preventDefault(); }
        else if (e.key === 'Enter' && S.browse) { S.browse = false; S.peek = null; renderAll(); e.preventDefault(); }
      },
    },
    h('span', { class: 'grip', title: 'Drag to reorder, or onto a slot' }, icon('grip')),
    h('span', { class: 'idx', title: pt ? (l.kind === 'mono' ? `PEN-F CRT Vivid -4, Hue ${pt.bwCount}` : `PEN-F CRT Hue ${pt.colorCount}`) : undefined }, pt ? pt.tag : String(i + 1)),
    h('span', { class: 'nm' }, l.name || '(no name)', mixed && presetOf(l) ? h('span', { class: 'from', title: `From ${presetOf(l)!.label}` }, presetOf(l)!.version) : null),
    h('span', { class: 'tags' },
      l.kind === 'mono' ? h('span', { class: 'kind mono', title: 'Monochrome look' }, 'B&W') : null,
      ...(slotsVisible() ? slots.map((s) => h('span', { class: 'kind slot-tag', title: `In starter slot ${s}` }, SLOT_SHORT(s))) : [])),
    h('span', { class: 'row-btns no-drag' },
      h('button', { class: 'icon', title: 'Move up (Alt+↑)', 'aria-label': `Move ${l.name} up`, disabled: i === 0, onclick: (e: Event) => { e.stopPropagation(); move(i, i - 1); } }, icon('up')),
      h('button', { class: 'icon', title: 'Move down (Alt+↓)', 'aria-label': `Move ${l.name} down`, disabled: i === n - 1, onclick: (e: Event) => { e.stopPropagation(); move(i, i + 1); } }, icon('down')),
      h('button', { class: 'icon danger', title: 'Remove', 'aria-label': `Remove ${l.name}`, onclick: (e: Event) => { e.stopPropagation(); remove(i); } }, icon('x'))));
    dragSource(li, () => ({ kind: 'row', i, look: l }), () => l.name);
    return li;
  }));
  const countOver = penfCnt ? (penfCnt.color > PENF_MAX_COLOR || penfCnt.bw > PENF_MAX_BW) : n > maxLooks();
  const countText = penfCnt ? `${penfCnt.color}/${PENF_MAX_COLOR} Col · ${penfCnt.bw}/${PENF_MAX_BW} B&W` : `${n} / ${maxLooks()}`;
  el.replaceChildren(
    h('label', { class: 'field' }, h('span', { class: 'lbl' }, 'Pack name'),
      h('input', { type: 'text', value: p.name, maxlength: 60, oninput: (e: Event) => draft(() => { p.name = (e.target as HTMLInputElement).value; save(); }), onchange: checkpoint, onkeydown: enterCommits })),
    ...(slotsVisible() ? [slotStrip(), profilePanel()] : []),
    h('div', { class: 'list-head' }, h('span', { class: 'lbl' }, 'Looks'), h('span', { class: countOver ? 'count over' : 'count' }, countText)),
    ol,
    ...(n === 0 ? [h('p', { class: 'empty', 'data-drop': 'list' }, 'No looks yet. Add one below, or drag one in from a preset pack.')] : []),
    h('div', { class: 'add-row' },
      menu('Add look', [
        ['Blank colour look', () => addLook(blankLook('colour', uniqueName('New Look')))],
        ['Blank mono look', () => addLook(blankLook('mono', uniqueName('New Mono')))],
        ['From a preset pack…', () => openBrowser()],
        ['Duplicate selected', () => { const l = cur(); if (l) addLook({ ...cloneLook(l), name: uniqueName(l.name) }); }],
        ['Paste a look code…', pasteDialog],
      ]),
      h('button', { class: `browse-btn${S.browse ? ' on' : ''}`, 'aria-pressed': String(S.browse), onclick: () => (S.browse ? closeBrowser() : openBrowser()) },
        icon('packs'), 'Preset packs')));
}

/** The 8 starter slots of BUNDLES.BIN: drop targets, and a menu each (the keyboard and touch way to fill them). */
function slotStrip(): HTMLElement {
  const p = S.pack;
  const tile = (s: SlotName) => {
    const k = p.slots[s], l = k === undefined ? undefined : p.looks[k];
    const sel = h('select', {
      'aria-label': `${s} starter look`, title: l ? `${s}: ${l.name}` : `${s}: stock`,
      onchange: (e: Event) => {
        const v = (e.target as HTMLSelectElement).value;
        if (v === '') delete p.slots[s]; else p.slots[s] = Number(v);
        save(); renderList();
      },
    }, h('option', { value: '' }, 'Stock'),
    ...p.looks.map((o, i) => (slotOk(s, o) || p.slots[s] === i ? h('option', { value: i, selected: k === i }, o.name) : null)));
    return h('div', { class: `slot-tile${l ? ' filled' : ''}`, 'data-drop': 'slot', 'data-slot': s },
      h('span', { class: 'slot-k' }, s.slice(-1)), sel, icon('down'));
  };
  return h('section', { class: 'slot-strip', 'aria-label': 'Starter slots' },
    h('div', { class: 'list-head' }, h('span', { class: 'lbl' }, 'Starter slots'),
      h('span', { class: 'count', title: 'Written to EP7MOD/BUNDLES.BIN when you include it on export' }, 'BUNDLES.BIN')),
    h('div', { class: 'slot-cols' },
      h('div', { class: 'slot-col' }, h('span', { class: 'slot-h' }, 'Colour'), ...SLOT_NAMES.filter((s) => s.startsWith('COLOR')).map(tile)),
      h('div', { class: 'slot-col' }, h('span', { class: 'slot-h' }, 'Mono'), ...SLOT_NAMES.filter((s) => s.startsWith('MONO')).map(tile))));
}

/** The E-P7's per-COLOR-profile settings (pack.profiles, written to the starter BUNDLES.BIN): the user's own choices,
 *  never set by a look, so they live here beside the slots rather than in the look editor. */
function profileSelect(s: SlotName, label: string, opts: [string, string][], key: 'grain' | 'nr' | 'sharp' | 'halo', dflt = ''): HTMLSelectElement {
  const cur = key === 'halo' ? profileHalo(profileOf(S.pack, s)) : profileOf(S.pack, s)[key] ?? dflt;
  const all = key === 'halo' ? [...opts, ...HALO_BARE.filter(([v]) => v === cur)] : opts;
  return h('select', {
    'aria-label': `${s} ${label}`,
    onchange: (e: Event) => {
      const v = (e.target as HTMLSelectElement).value;
      const p = profileOf(S.pack, s);
      S.pack.profiles = { ...S.pack.profiles, [s]: key === 'halo' ? setProfileHalo(p, v) : { ...p, [key]: v } };
      save();
    },
  }, ...all.map(([v, t]) => h('option', { value: v, selected: cur === v }, t)));
}
const PROFILE_COLS = () => [
  ['Grain', GRAIN_OPTS, 'grain', ''], ['NR', NR_OPTS, 'nr', ''],
  ...(firmware() >= 28 ? [['Sharp', SHARP_OPTS, 'sharp', 'camera']] : []),
  ...(firmware() >= 31 ? [['Halo', HALO_OPTS, 'halo', 'look']] : []),
] as [string, [string, string][], 'grain' | 'nr' | 'sharp' | 'halo', string][];
/** One line for the folded Profile settings: what differs from the defaults. */
function profileSummary(cols: ReturnType<typeof PROFILE_COLS>, colour: SlotName[]): string {
  const bits: string[] = [];
  for (const s of colour) for (const [t, o, k, df] of cols) {
    const v = (k === 'halo' ? profileHalo(profileOf(S.pack, s)) : profileOf(S.pack, s)[k]) ?? df, d = (defaultProfile() as unknown as Record<string, string | undefined>)[k] ?? (df || o[0][0]);
    if (v !== d) bits.push(`C${s.slice(-1)} ${t} ${[...o, ...HALO_BARE].find(([x]) => x === v)?.[1] ?? v}`);
  }
  return bits.length ? (bits.length > 2 ? `${bits.slice(0, 2).join(' · ')} +${bits.length - 2}` : bits.join(' · ')) : 'C1–C4 at defaults';
}
let profilesOpen = (() => { try { return localStorage.getItem('caduceus-profiles-open') === '1'; } catch { return false; } })();
function profilePanel(): HTMLElement {
  const cols = PROFILE_COLS();
  const colour = SLOT_NAMES.filter((s) => s.startsWith('COLOR'));
  const d = h('details', { class: 'prof-panel', open: profilesOpen || undefined },
    h('summary', {}, h('span', { class: 'lbl' }, 'Profile settings'), h('span', { class: 'count' }, profileSummary(cols, colour))),
    h('div', { class: 'prof-grid', style: `--cols:${cols.length}`, role: 'table', 'aria-label': 'Settings for each COLOR profile' },
      h('div', { class: 'prof-row prof-h', role: 'row' }, h('span', { role: 'columnheader' }), ...cols.map(([t]) => h('span', { role: 'columnheader' }, t))),
      ...colour.map((s) => h('div', { class: 'prof-row', role: 'row' },
        h('span', { class: 'slot-k', role: 'rowheader', title: s }, `C${s.slice(-1)}`),
        ...cols.map(([t, o, k, df]) => profileSelect(s, t, o, k, df))))),
    h('p', { class: 'help' }, h('b', {}, 'Yours, not the look\'s. '), 'Grain, NR, Sharp and Halo belong to each COLOR profile (C1–C4), not to a look: picking a look keeps them. ',
      'Written to the starter BUNDLES.BIN on export. On the camera: Extras › Effects 1 Grain, 3 Halo (one dial, Yellow High … Off … Red High, v0.36), 5 Sharp and 6 NR. Grain needs v0.27 or later. ',
      'The preview\'s Profile grain shows one of these.'));
  d.addEventListener('toggle', () => { profilesOpen = d.open; try { localStorage.setItem('caduceus-profiles-open', d.open ? '1' : '0'); } catch { /* private mode */ } });
  return d;
}

// ---------------------------------------------------------------- drag and drop
// One pointer-based system for mouse, pen and touch (HTML5 drag and drop does not work on most touch screens).
// Sources: looks in the pack list (reorder, or onto a slot) and looks in the preset browser (into the list or onto a
// slot). Targets carry data-drop: "row" (insert before/after), "list" (append) or "slot". Every drop has a click or
// keyboard equivalent: Alt+arrows / move buttons, the slot menus, and the browser's Add button and slot menu.
type DragSrc = { kind: 'row'; i: number; look: Look } | { kind: 'preset'; pack: PresetPack; look: Look };
interface Drag { src: DragSrc; label: string; x0: number; y0: number; x: number; y: number; on: boolean; ghost?: HTMLElement; over?: HTMLElement; after?: boolean; timer?: number; touch: boolean }
let drag: Drag | null = null;
let swallowClick = false;
const blockTouch = (e: TouchEvent) => { if (drag?.on) e.preventDefault(); };
document.addEventListener('touchmove', blockTouch, { passive: false });
document.addEventListener('click', (e) => { if (swallowClick) { e.stopPropagation(); e.preventDefault(); swallowClick = false; } }, true);

function dragSource(el: HTMLElement, src: () => DragSrc, label: () => string) {
  el.addEventListener('pointerdown', (e) => {
    if (e.button !== 0 || drag || (e.target as Element).closest('select, input, textarea, .no-drag')) return;
    const touch = e.pointerType !== 'mouse';
    const fromGrip = !!(e.target as Element).closest('.grip');
    drag = { src: src(), label: label(), x0: e.clientX, y0: e.clientY, x: e.clientX, y: e.clientY, on: false, touch };
    // Touch: the grip starts a drag at once (it has touch-action: none); anywhere else needs a long press, so the
    // page still scrolls under a finger.
    if (touch && !fromGrip) drag.timer = window.setTimeout(() => { if (drag && !drag.on) startDrag(); }, 380);
    if (touch && fromGrip) startDrag();
    document.addEventListener('pointermove', onDragMove);
    document.addEventListener('pointerup', onDragEnd);
    document.addEventListener('pointercancel', onDragCancel);
  });
}
function startDrag() {
  if (!drag) return;
  drag.on = true;
  clearTimeout(drag.timer);
  window.getSelection()?.removeAllRanges();
  drag.ghost = h('div', { class: 'drag-ghost', 'aria-hidden': 'true' }, icon('grip'), drag.label,
    drag.src.look.kind === 'mono' ? h('span', { class: 'kind mono' }, 'B&W') : null);
  document.body.append(drag.ghost);
  document.body.classList.add('dragging');
  for (const t of document.querySelectorAll<HTMLElement>('[data-drop="slot"]'))
    t.classList.toggle('cannot', !slotOk(t.dataset.slot as SlotName, drag.src.look));
  if (drag.src.kind === 'row') document.querySelectorAll('#list li.look')[drag.src.i]?.classList.add('lifted');
  try { navigator.vibrate?.(8); } catch { /* not supported */ }
  placeGhost();
  requestAnimationFrame(autoScroll);
}
function placeGhost() {
  if (!drag?.ghost) return;
  // above the finger on touch (so it stays visible), beside the cursor with a mouse
  drag.ghost.style.transform = drag.touch ? `translate(${drag.x - drag.ghost.offsetWidth / 2}px, ${drag.y - 64}px)` : `translate(${drag.x + 14}px, ${drag.y - 16}px)`;
}
const dropTarget = (x: number, y: number) => document.elementFromPoint(x, y)?.closest<HTMLElement>('[data-drop]') ?? undefined;
function onDragMove(e: PointerEvent) {
  if (!drag) return;
  drag.x = e.clientX; drag.y = e.clientY;
  if (!drag.on) {
    const d = Math.hypot(drag.x - drag.x0, drag.y - drag.y0);
    if (drag.touch) { if (d > 10) cancelDrag(); return; }     // finger moved before the long press: a scroll
    if (d < 5) return;
    startDrag();
  }
  placeGhost();
  const t = dropTarget(drag.x, drag.y);
  if (t !== drag.over) { drag.over?.classList.remove('drop-over', 'ins-before', 'ins-after'); drag.over = t; t?.classList.add('drop-over'); }
  if (t?.dataset.drop === 'row') {
    const r = t.getBoundingClientRect();
    drag.after = drag.y > r.top + r.height / 2;
    t.classList.toggle('ins-after', drag.after); t.classList.toggle('ins-before', !drag.after);
  }
}
function autoScroll() {
  if (!drag?.on) return;
  const edge = 56, list = document.querySelector<HTMLElement>('#list .looks');
  if (list && list.scrollHeight > list.clientHeight) {
    const r = list.getBoundingClientRect();
    if (drag.x >= r.left && drag.x <= r.right) {
      if (drag.y < r.top + 28 && drag.y > r.top - 40) list.scrollTop -= 8;
      else if (drag.y > r.bottom - 28 && drag.y < r.bottom + 40) list.scrollTop += 8;
    }
  }
  if (drag.y < edge) window.scrollBy(0, -12); else if (drag.y > innerHeight - edge) window.scrollBy(0, 12);
  requestAnimationFrame(autoScroll);
}
function cancelDrag() {
  if (!drag) return;
  clearTimeout(drag.timer);
  drag.ghost?.remove();
  drag.over?.classList.remove('drop-over', 'ins-before', 'ins-after');
  document.body.classList.remove('dragging');
  document.querySelectorAll('.cannot, .lifted').forEach((x) => x.classList.remove('cannot', 'lifted'));
  document.removeEventListener('pointermove', onDragMove);
  document.removeEventListener('pointerup', onDragEnd);
  document.removeEventListener('pointercancel', onDragCancel);
  drag = null;
}
function onDragCancel() { cancelDrag(); }
function onDragEnd(e: PointerEvent) {
  const d = drag;
  if (!d) return;
  const on = d.on, t = on ? dropTarget(e.clientX, e.clientY) : undefined, after = d.after;
  cancelDrag();
  if (!on) return;
  swallowClick = true;
  setTimeout(() => { swallowClick = false; }, 0);
  if (t) dropOn(d.src, t, !!after);
}
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && drag?.on) { cancelDrag(); e.preventDefault(); } });

function dropOn(src: DragSrc, t: HTMLElement, after: boolean) {
  const n = S.pack.looks.length;
  if (t.dataset.drop === 'slot') {
    const s = t.dataset.slot as SlotName;
    if (src.kind === 'row') setSlot(s, src.i);
    else presetToSlot(src.pack, src.look, s);
    return;
  }
  const at = t.dataset.drop === 'row' ? Number(t.dataset.i) + (after ? 1 : 0) : n;
  if (src.kind === 'row') { const to = at > src.i ? at - 1 : at; if (to !== src.i) move(src.i, Math.min(to, n - 1)); }
  else addPresetLook(src.pack, src.look, at);
}

/** Put look `i` of the pack in starter slot `s` (one undo step). */
function setSlot(s: SlotName, i: number) {
  const l = S.pack.looks[i];
  if (!l) return;
  if (!slotOk(s, l)) { toast(s.startsWith('COLOR') ? `"${l.name}" is a mono look: it can only go in a MONO slot.` : `"${l.name}" has a tone, so it can only go in a COLOR slot.`, 'err'); return; }
  S.pack.slots[s] = i;
  save(); renderAll();
  toast(`${s}: ${l.name}`);
}
/** Where this preset look already is in the pack (added from that pack, edited or not), or -1. */
const copyIndex = (p: PresetPack, l: Look) => S.pack.looks.findIndex((x) => { const o = originRef(x); return o?.pack === p.id && o.name === l.name; });
const presetCopy = (p: PresetPack, l: Look): Look => ({ ...fromLibrary(l, p.id), name: uniqueName(l.name) });

/** Insert a copy of a preset look at `at` (end of the list by default). */
function addPresetLook(p: PresetPack, l: Look, at = S.pack.looks.length): boolean {
  if (S.pack.looks.length >= maxLooks()) { toast(`A pack holds at most ${maxLooks()} looks. Remove one first.`, 'err'); return false; }
  const c = presetCopy(p, l);
  capNames([c]);
  at = Math.max(0, Math.min(at, S.pack.looks.length));
  S.pack.looks.splice(at, 0, c);
  remapSlots((k) => (k >= at ? k + 1 : k));
  S.sel = at;
  save(); renderAll();
  toast(`Added "${c.name}" from ${p.label}`);
  return true;
}
/** A preset look into a starter slot: uses the copy already in the pack, or adds one at the end. */
function presetToSlot(p: PresetPack, l: Look, s: SlotName) {
  if (!slotOk(s, l)) { toast(s.startsWith('COLOR') ? `"${l.name}" is a mono look: it can only go in a MONO slot.` : `"${l.name}" has a tone, so it can only go in a COLOR slot.`, 'err'); return; }
  let i = copyIndex(p, l);
  if (i < 0) {
    if (S.pack.looks.length >= maxLooks()) { toast(`A pack holds at most ${maxLooks()} looks. Remove one first.`, 'err'); return; }
    S.pack.looks.push(presetCopy(p, l));
    i = S.pack.looks.length - 1;
  }
  S.pack.slots[s] = i;
  S.sel = i;
  save(); renderAll();
  toast(`${s}: ${S.pack.looks[i].name}`);
}
/** Load a whole preset pack: add its looks that are not in the pack yet and apply its suggested slots (one undo step).
 *  When they don't fit in the limit, offer to start from that pack instead. */
function loadWholePack(p: PresetPack) {
  const missing = p.pack.looks.filter((l) => copyIndex(p, l) < 0);
  if (S.pack.looks.length + missing.length > maxLooks()) {
    if (!confirm(`${p.label} adds ${missing.length} looks, more than fit (${maxLooks()} at most). Replace your pack with ${p.label} instead? Undo brings yours back.`)) return;
    S.pack = standardPack(p.pack);
    S.sel = 0;
    save(); renderAll();
    toast(`Pack set to ${p.label}`);
    return;
  }
  for (const l of missing) { const c = presetCopy(p, l); capNames([c]); S.pack.looks.push(c); }
  let slots = 0;
  for (const [s, k] of Object.entries(p.pack.slots) as [SlotName, number][]) {
    const l = p.pack.looks[k];
    const i = l ? copyIndex(p, l) : -1;
    if (i >= 0 && slotOk(s, S.pack.looks[i])) { S.pack.slots[s] = i; slots++; }
  }
  if (missing.length) S.sel = S.pack.looks.length - missing.length;
  save(); renderAll();
  toast(`${p.label}: ${missing.length} look${missing.length === 1 ? '' : 's'} added${slots ? `, ${slots} slot${slots === 1 ? '' : 's'} set` : ''}. Undo reverts it.`);
}

function enterCommits(e: KeyboardEvent) { if (e.key === 'Enter') checkpoint(); }
function focusSel() { ($('#list li.sel') as HTMLElement | null)?.focus(); }

/** Look names are at most NAME_MAX (12) characters on every camera (LOOKS.BIN v0.32 keeps split toning in the name
 *  tail). Longer names from files, codes or links are cut; returns how many were cut. */
function capNames(looks: Look[]): number {
  let cut = 0;
  for (const l of looks) if (l.name.length > NAME_MAX) { l.name = l.name.slice(0, NAME_MAX).trimEnd(); cut++; }
  return cut;
}
const capNote = (cut: number) => (cut ? ` ${cut} name${cut > 1 ? 's were' : ' was'} longer than ${NAME_MAX} characters and ${cut > 1 ? 'were' : 'was'} shortened.` : '');

function uniqueName(base: string): string {
  base = base.length > NAME_MAX ? base.slice(0, NAME_MAX).trimEnd() : base;
  const names = new Set(S.pack.looks.map((l) => l.name.toLowerCase()));
  if (!names.has(base.toLowerCase())) return base;
  for (let k = 2; k < 100; k++) {
    const suf = ` ${k}`, nm = base.slice(0, NAME_MAX - suf.length).trimEnd() + suf;
    if (!names.has(nm.toLowerCase())) return nm;
  }
  return base;
}

function addLook(l: Look) {
  if (S.pack.looks.length >= maxLooks()) { toast(`A pack holds at most ${maxLooks()} looks. Remove one first.`, 'err'); return false; }
  if (CAM === 'penf') {
    const c = penfCounts(S.pack);
    if (l.kind === 'mono' && c.bw >= PENF_MAX_BW) { toast(`PEN-F holds at most ${PENF_MAX_BW} B&W looks (Vivid -4 Hue 1..10). Remove a B&W look first.`, 'err'); return false; }
    if (l.kind !== 'mono' && c.color >= PENF_MAX_COLOR) { toast(`PEN-F holds at most ${PENF_MAX_COLOR} colour looks (CRT Hue 1..29). Remove a colour look first.`, 'err'); return false; }
    if (l.kind === 'mono' && !l.bw_rgb) l.bw_rgb = [...PENF_BW_DEFAULT_RGB];
  }
  const cut = capNames([l]);
  S.pack.looks.push(l);
  S.sel = S.pack.looks.length - 1;
  save(); renderAll();
  if (cut) toast(`Added "${l.name}".${capNote(cut)}`, 'err');
  return true;
}
function remove(i: number) {
  const l = S.pack.looks[i];
  S.pack.looks.splice(i, 1);
  remapSlots((k) => (k === i ? undefined : k > i ? k - 1 : k));
  S.sel = Math.max(0, Math.min(S.sel, S.pack.looks.length - 1));
  save(); renderAll();
  toast(`Removed "${l.name}"`);
}
function move(from: number, to: number) {
  const n = S.pack.looks.length;
  if (to < 0 || to >= n || from === to) return;
  const [l] = S.pack.looks.splice(from, 1);
  S.pack.looks.splice(to, 0, l);
  const old = [...Array(n).keys()];               // new position -> old index
  old.splice(from, 1); old.splice(to, 0, from);
  const map = new Map(old.map((o, k) => [o, k] as [number, number]));
  remapSlots((k) => map.get(k));
  S.sel = to;
  save(); renderAll(); focusSel();
}
function remapSlots(f: (k: number) => number | undefined) {
  for (const s of SLOT_NAMES) {
    const k = S.pack.slots[s];
    if (k === undefined) continue;
    const v = f(k);
    if (v === undefined) delete S.pack.slots[s]; else S.pack.slots[s] = v;
  }
}

function newPack(preset: PresetPack | null) {
  if (!confirm(preset ? `Start from the ${preset.label} preset pack? Your current pack is replaced (Undo brings it back).`
    : 'Start an empty pack? The current pack is replaced (Undo brings it back).')) return;
  S.pack = preset ? standardPack(preset.pack) : { schema: PACK_SCHEMA, name: 'My pack', looks: [blankLook('colour', 'My Look')], slots: {} };
  S.sel = 0;
  save(); renderAll();
  toast(preset ? `Pack set to ${preset.label}` : 'Started an empty pack');
}

function resetSelected() {
  const i = S.sel, l = cur();
  if (!l) return;
  const lib = presetOf(l)?.pack ?? LIBRARY;
  S.pack.looks[i] = resetLook(l, lib, S.pack.looks.filter((_, k) => k !== i).map((o) => o.name));
  save(); renderAll();
  toast(libraryOrigin(l, lib) ? `"${S.pack.looks[i].name}" restored to its ${presetOf(l)!.label} values` : `"${l.name}" reset to neutral`);
}

// ---------------------------------------------------------------- preset pack browser
// Shown in the editor pane. Mix looks from any preset pack: drag them in, or use Add / the slot menu; a click shows a
// look in the preview without adding it.
let pickerPack = '';
function openBrowser() { S.browse = true; renderAll(); document.querySelector<HTMLElement>('#editor')?.scrollIntoView({ block: 'nearest' }); }
function closeBrowser() { S.browse = false; S.peek = null; renderAll(); }

const thumbCache = new Map<string, HTMLCanvasElement>();
let thumbSrc: { key: string; data: ImageData } | null = null;
let userPhotoN = 0;
function lookThumb(p: PresetPack, l: Look): HTMLCanvasElement {
  const key = `${S.image}${S.image === 'user' ? userPhotoN : ''}:${CAM}:${p.id}:${l.name}`;
  let c = thumbCache.get(key);
  if (c) return c;
  c = h('canvas', { class: 'pc-thumb', width: 96, height: 64, 'aria-hidden': 'true' });
  if (srcData) {
    const sk = `${S.image}${userPhotoN}`;
    if (thumbSrc?.key !== sk) {
      const t = document.createElement('canvas'), k = Math.max(96 / srcData.width, 64 / srcData.height);
      t.width = 96; t.height = 64;
      const ctx = t.getContext('2d', { willReadFrequently: true })!, w = srcData.width * k, hh = srcData.height * k;
      const full = document.createElement('canvas'); full.width = srcData.width; full.height = srcData.height;
      full.getContext('2d')!.putImageData(srcData, 0, 0);
      ctx.drawImage(full, (96 - w) / 2, (64 - hh) / 2, w, hh);
      thumbSrc = { key: sk, data: ctx.getImageData(0, 0, 96, 64) };
    }
    const ctx = c.getContext('2d')!, out = ctx.createImageData(96, 64);
    renderLook(thumbSrc.data, out, CAM === 'om3' ? om3PreviewLook(l) : l, { advice: true, nr: cam().lookNr, grain: 'off', penfGrain: cam().lookGrain });
    ctx.putImageData(out, 0, 0);
    thumbCache.set(key, c);
  }
  return c;
}

function renderBrowser(el: HTMLElement) {
  const p = presetById(pickerPack) ?? defaultPreset();
  const names = new Set(S.pack.looks.map((l) => l.name.toLowerCase()));
  const full = S.pack.looks.length >= maxLooks();
  const nSlots = Object.keys(p.pack.slots).length;
  const card = (l: Look) => {
    const at = copyIndex(p, l);
    const peeked = S.peek?.look === l;
    const slotSel = slotsVisible() ? h('select', {
      class: 'pc-slot', 'aria-label': `Put ${l.name} in a starter slot`,
      onchange: (e: Event) => { const v = (e.target as HTMLSelectElement).value as SlotName; if (v) presetToSlot(p, l, v); },
    }, h('option', { value: '' }, 'Slot…'), ...SLOT_NAMES.filter((s) => slotOk(s, l)).map((s) => h('option', { value: s }, s))) : null;
    const li = h('li', { class: `pcard${peeked ? ' peek' : ''}` },
      h('button', {
        class: 'pc-main', 'aria-pressed': String(peeked), title: 'Show in the preview (drag to add)',
        onclick: () => { S.peek = peeked ? null : { look: l, from: p.label }; renderEditor(); schedulePreview(); },
      },
      lookThumb(p, l),
      h('span', { class: 'pc-text' },
        h('span', { class: 'pc-name' }, l.name,
          l.kind === 'mono' ? h('span', { class: 'kind mono' }, 'B&W') : null,
          at >= 0 ? h('span', { class: 'tag' }, `in pack · ${at + 1}`) : names.has(l.name.toLowerCase()) ? h('span', { class: 'tag' }, 'name in use') : null),
        h('span', { class: 'pc-notes' }, l.notes))),
      h('span', { class: 'pc-acts no-drag' },
        h('button', { class: 'icon', title: full ? `Your pack is full (${maxLooks()})` : 'Add to your pack', 'aria-label': `Add ${l.name} to your pack`, disabled: full, onclick: () => addPresetLook(p, l) }, icon('plus')),
        slotSel));
    dragSource(li, () => ({ kind: 'preset', pack: p, look: l }), () => l.name);
    return li;
  };
  el.replaceChildren(
    h('div', { class: 'pane-head' },
      h('h2', { class: 'pane-title' }, 'Preset packs'),
      h('button', { class: 'ghost', onclick: closeBrowser }, 'Back to editor')),
    h('div', { class: 'pb-packs', role: 'radiogroup', 'aria-label': 'Preset pack' },
      ...([['library', 'Libraries'], ['mood', 'Moods'], ['extra', 'Extras']] as const).flatMap(([kind, title]) => {
        const list = presetsOfKind(kind);
        return list.length ? [h('span', { class: 'pb-group' }, title), h('div', { class: `pb-row ${kind}` }, ...list.map((q) => h('button', {
          class: `pb-pack${q.id === p.id ? ' on' : ''}`, role: 'radio', 'aria-checked': String(q.id === p.id), title: q.notes,
          onclick: () => { pickerPack = q.id; S.peek = null; renderEditor(); schedulePreview(); },
        }, h('span', { class: 'pb-name' }, kind === 'library' ? q.label : q.name), h('span', { class: 'pb-meta' }, `${q.pack.looks.length}`))))] : [];
      })),
    h('div', { class: 'pb-info' },
      h('div', {},
        h('b', {}, p.label),
        h('p', { class: 'help' }, p.notes || ' ')),
      h('button', { class: 'primary-soft', title: 'Adds the looks you don\'t have yet and fills the starter slots this pack suggests', onclick: () => loadWholePack(p) },
        'Load whole pack'),
      h('span', { class: 'help pb-sum' }, `${p.pack.looks.length} looks${slotsVisible() && nSlots ? ` · ${nSlots} suggested slots` : ''}`)),
    h('p', { class: 'help pb-how' }, slotsVisible()
      ? 'Drag a look onto a starter slot or into your list (on touch: hold, then drag). Or use + and Slot…. Click a look to preview it.'
      : 'Drag a look into your list (on touch: hold, then drag), or use +. Click a look to preview it.'),
    h('ul', { class: 'pb-looks' }, ...p.pack.looks.map(card)));
}

// ---------------------------------------------------------------- editor
function renderEditor() {
  const el = $('#editor');
  el.classList.toggle('browser', S.browse);
  document.querySelector('.layout')?.classList.toggle('browsing', S.browse);
  if (S.browse) { renderBrowser(el); return; }
  const l = cur();
  if (!l) { el.replaceChildren(h('p', { class: 'empty' }, 'Add a look to start editing.')); return; }
  const i = S.sel;
  const changed = () => { save(); schedulePreview(); refreshProblems(); refreshLookCode(); };
  const np = nameProblem(l.name);
  const nameInput = h('input', {
    type: 'text', value: l.name, maxlength: NAME_MAX, spellcheck: 'false', autocomplete: 'off', 'aria-describedby': 'name-help',
    onchange: checkpoint, onkeydown: enterCommits,
    oninput: (e: Event) => draft(() => {
      l.name = (e.target as HTMLInputElement).value;
      const p = nameProblem(l.name) ?? dupName(l, i);
      $('#name-help').textContent = p ?? `${l.name.length} / ${NAME_MAX}`;
      $('#name-help').className = p ? 'help err' : 'help';
      const row = document.querySelectorAll('#list li .nm')[i];
      if (row) row.textContent = l.name || '(no name)';
      changed();
    }),
  });
  const notesBytes = () => new TextEncoder().encode(l.notes).length;
  el.replaceChildren(
    h('div', { class: 'ed-head' },
      h('label', { class: 'field grow' }, h('span', { class: 'lbl' }, 'Name'), nameInput,
        h('span', { id: 'name-help', class: np || dupName(l, i) ? 'help err' : 'help' }, np ?? dupName(l, i) ?? `${l.name.length} / ${NAME_MAX}`)),
      h('div', { class: 'ed-btns' },
        h('button', {
          class: 'share-btn', onclick: resetSelected,
          title: presetOf(l) && libraryOrigin(l, presetOf(l)!.pack) ? `Restore the ${presetOf(l)!.label} "${libraryOrigin(l, presetOf(l)!.pack)!.name}" values` : 'Set every value to neutral',
        }, 'Reset look'),
        h('button', { class: 'share-btn', onclick: () => shareLook(l), title: 'Share this look as a short code' }, 'Share'))),
    h('div', { class: 'ed-view' }, h('button', {
      class: 'link', 'aria-pressed': String(compactPref),
      title: 'Fold every group to a one-line summary (always on at phone width)',
      onclick: () => { compactPref = !compactPref; lsSet('caduceus-compact', compactPref ? '1' : '0'); renderEditor(); },
    }, compactPref ? 'Show all groups open' : 'Compact view: fold groups')),
    ...(!cam().mono && l.kind === 'mono' ? [h('p', { class: 'warn' }, `The ${cam().short} editor is colour only: this look stays in your pack but is left out of the export.`)] : []),
    ...(!cam().mono && l.kind === 'colour' ? [] : [seg('Type', [['colour', 'Colour'], ['mono', 'Monochrome']], l.kind, (v) => {
      l.kind = v as Look['kind'];
      if (l.kind === 'mono') {
        l.art_effect = 'off';
        l.advice.mono_filter ??= { colour: 'none', strength: 1 };
        if (CAM === 'penf' && !l.bw_rgb) l.bw_rgb = resolveBwRgb(l);
      }
      renderList(); renderEditor(); changed();
    })]),
    ...(CAM === 'penf'
      ? [edSection('Tone', '', penfCurvePanel(l, changed))]
      : l.kind === 'colour' ? [edSection('Tone', '', tonePanel(l, changed))] : []),
    edSection('Colour', '',
      wbPanel(l, changed),
      ...(l.kind === 'colour'
        ? [cam().lookHw ? colourMixPanel(l, changed) : null, sectorPanel(l, changed), splitPanel(l, changed)]
        : CAM === 'penf'
          ? [penfBwMixerPanel(l, changed), splitPanel(l, changed)]
          : [monoPanel(l, changed)])),
    edSection('Effects', '',
      effectPanel(l, changed),
      ...(cam().lookGrain ? [penfGrainPanel(l, changed)] : []),
      ...(l.kind === 'colour' && cam().lensCorrection ? [group('Lens vignette correction', [],
        segCtl('Lens vignette correction', [['off', 'Off (default)'], ['on', 'Keep camera\'s']], l.lens_correction ? 'on' : 'off', (v) => {
          if (v === 'on') l.lens_correction = true; else delete l.lens_correction;
          renderEditor(); changed();
        }),
        h('p', { class: 'help' }, CAM === 'om3'
          ? 'Picking this look on the camera turns the lens\'s vignette correction off, unless you keep it here. Needs Caduceus for OM-3 v0.21 or later. Not shown in the preview.'
          : 'Picking this look on the camera turns the lens\'s vignette correction off, so corners stay natural, unless you keep it here. Needs Caduceus v0.25 or later. Change it on the camera in Extras sector 8. Not shown in the preview.'))] : []),
      ...(l.kind === 'colour' && cam().arts.length > 1 ? [group('Art Effect', [],
        pickRow('Art Effect', h('select', { onchange: (e: Event) => { l.art_effect = (e.target as HTMLSelectElement).value as Look['art_effect']; changed(); } },
          ...ARTS.filter((a) => cam().arts.includes(a) || a === l.art_effect).map((a) =>
            h('option', { value: a, selected: a === l.art_effect }, CAM === 'om3' ? artLabel(a).replace(/ \(.*\)$/, '') : artLabel(a))))),
        h('p', { class: 'help' }, CAM === 'om3' ? 'Saved in LOOKS.BIN. Not shown in the preview.' : 'Kept in the pack file, share codes and the starter BUNDLES.BIN (COLOR slots). LOOKS.BIN has no Art Effect field. Not shown in the preview.'))] : [])),
    // OM-3: NR, contrast, sharpness and shading are saved in each look there (on the E-P7 Grain, NR and Sharp are the
    // user's per-profile settings: the Profile settings panel beside the starter slots).
    ...(cam().lookNr || (l.kind === 'colour' && cam().settings) ? [edSection('Camera settings', `saved in the look on the ${cam().short}`,
      ...(cam().lookNr ? [group('Noise reduction', [],
        segCtl('Noise reduction', [['off', 'Camera'], ['standard', 'Standard'], ['fine', 'Low'], ['film', 'Off (most texture)'], ...(CAM === 'om3' ? [['high', 'High']] as [string, string][] : [])], l.grain, (v) => { l.grain = v as Look['grain']; renderEditor(); changed(); }))] : []),
      ...(l.kind === 'colour' && cam().settings ? [settingsPanel(l, changed)] : []))] : []),
    edSection('Notes and sharing', '',
      group('Notes', [],
        h('textarea', {
          rows: 3, maxlength: 400, placeholder: 'What the look is for, settings advice…', onchange: checkpoint, 'aria-label': 'Notes',
          oninput: (e: Event) => draft(() => {
            l.notes = (e.target as HTMLTextAreaElement).value;
            const b = notesBytes();
            $('#notes-help').textContent = `${b} / ${NOTE_MAX} bytes · kept in the pack file (not on the card)`;
            $('#notes-help').className = b > NOTE_MAX ? 'help err' : 'help';
            changed();
          }),
        }, l.notes),
        h('p', { id: 'notes-help', class: notesBytes() > NOTE_MAX ? 'help err' : 'help' }, `${notesBytes()} / ${NOTE_MAX} bytes · kept in the pack file (not on the card)`)),
      lookCodePanel(l)),
    h('div', { id: 'problems' }));
  foldGroups(el, l);
  refreshProblems();
  refreshLookCode();
}

// ---- compact editor: on phones (or by choice on desktop) every group folds to its header plus a one-line summary.
// Open / closed state is remembered per browser; on phones opening one group closes the others (accordion).
const phoneMq = window.matchMedia('(max-width: 760px)');
const lsGet = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const lsSet = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } };
let compactPref = lsGet('caduceus-compact') === '1';
const isCompact = () => phoneMq.matches || compactPref;
let foldOpen: Record<string, boolean> = (() => { try { return JSON.parse(lsGet('caduceus-fold') ?? '{}') ?? {}; } catch { return {}; } })();
const foldDefault = (id: string) => id === (cam().lookHw ? 'colour-mix' : 'hsl');
const foldIsOpen = (id: string) => foldOpen[id] ?? foldDefault(id);
phoneMq.addEventListener?.('change', () => renderEditor());

/** The one-line summary a folded group shows. */
function foldSummary(id: string, l: Look): string {
  const sgn = (v: number) => (v > 0 ? `+${v}` : String(v));
  switch (id) {
    case 'base-curve': return l.curve ? CURVE_LABEL[l.curve] : 'Camera';
    case 'b-w-channel-mixer': { const [r, g, b] = resolveBwRgb(l); return `R ${r} · G ${g} · B ${b}`; }
    case 'film-grain': return (['Off', 'Fine', 'Film', 'Heavy'] as const)[penfGrainLevel(l)];
    case 'curve-and-levels': {
      const t = TONE_KEYS.filter((k) => l.tone[k]).map((k) => `${TONE_LABEL[k]} ${sgn(l.tone[k])}`);
      return [cam().lookHw ? `Curve ${l.curve ? CURVE_LABEL[l.curve] : 'Camera'}` : '', ...t].filter(Boolean).join(' · ') || 'No change';
    }
    case 'white-balance': return l.wb ? `A–B ${sgn(l.wb.a_b)} · G–M ${sgn(l.wb.g_m)}` : 'Off';
    case 'colour-mix': {
      if (matrixIsZero(l.matrix)) return 'Off';
      const st = mixState(l.matrix, mixPick.get(l));
      return st ? `${st.name} ${st.pct} %` : 'Own numbers';
    }
    case 'hsl': {
      const n = SECTORS.filter((_, k) => l.hue[k] || l.light[k] || l.sat[k]).length;
      return n ? `${n} sector${n > 1 ? 's' : ''} changed` : 'No change';
    }
    case 'split-tone': {
      const sp = l.split;
      if (!hasSplit(l) || !sp) return 'Off';
      return [sp.sh ? `Shadows ${SPLIT_COLOURS[sp.sh_color]?.[0]} ${sgn(sp.sh)}` : '', sp.hl ? `Highlights ${SPLIT_COLOURS[sp.hl_color]?.[0]} ${sgn(sp.hl)}` : ''].filter(Boolean).join(' / ');
    }
    case 'mono-colour-filter': { const f = l.advice.mono_filter; return f && f.colour !== 'none' ? `${f.colour[0].toUpperCase()}${f.colour.slice(1)} ${f.strength}` : 'None'; }
    case 'glow-clarity-and-halo': case 'glow-and-clarity': {
      const e = l.effect, base = !e ? 'Off' : e.type === 'clarity' ? `Clarity ${e.strength}` : `Glow ${e.strength}`;
      const halo = cam().halo ? haloChoice(l) : 'off';
      return halo !== 'off' ? `${base} · Halo ${haloLabel(halo)}` : base;
    }
    case 'lens-vignette-correction': return l.lens_correction ? 'Keep camera\'s' : 'Off';
    case 'art-effect': return artLabel(l.art_effect).replace(/ \(.*\)$/, '');
    case 'noise-reduction': return ({ off: 'Camera', standard: 'Standard', fine: 'Low', film: 'Off', high: 'High' } as Record<string, string>)[l.grain] ?? l.grain;
    case 'contrast-sharpness-shading': return `Contrast ${sgn(l.advice.contrast ?? 0)} · Sharp ${sgn(l.advice.sharpness ?? 0)} · Shading ${sgn(l.vignette)}`;
    case 'notes': return l.notes ? (l.notes.length > 40 ? `${l.notes.slice(0, 40)}…` : l.notes) : 'Empty';
    default: return '';
  }
}
function foldGroups(root: HTMLElement, l: Look) {
  const compact = isCompact();
  root.classList.toggle('compact', compact);
  const groups = [...root.querySelectorAll<HTMLElement>('.group')].filter((g) => g.querySelector(':scope > .g-head'));
  for (const g of groups) {
    const head = g.querySelector<HTMLElement>(':scope > .g-head')!, h3 = head.querySelector('h3')!;
    const id = (h3.textContent ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
    g.dataset.fold = id;
    if (!compact) { g.classList.remove('closed'); continue; }
    const sum = h('span', { class: 'g-sum' });
    const btn = h('button', { class: 'g-fold', type: 'button', 'aria-controls': `fold-${id}` }, h('span', { class: 'g-chev', 'aria-hidden': 'true' }), h3.textContent ?? '', sum);
    g.id = `fold-${id}`;
    h3.replaceChildren(btn);
    const paint = (open: boolean) => {
      g.classList.toggle('closed', !open);
      btn.setAttribute('aria-expanded', String(open));
      sum.textContent = open ? '' : foldSummary(id, l);
    };
    paint(foldIsOpen(id));
    btn.addEventListener('click', () => {
      const open = g.classList.contains('closed');
      foldOpen[id] = open;
      if (open && phoneMq.matches) for (const o of groups) if (o !== g && !o.classList.contains('closed')) {
        foldOpen[o.dataset.fold!] = false;
        o.classList.add('closed');
        o.querySelector('.g-fold')?.setAttribute('aria-expanded', 'false');
        const os = o.querySelector('.g-sum'); if (os) os.textContent = foldSummary(o.dataset.fold!, l);
      }
      lsSet('caduceus-fold', JSON.stringify(foldOpen));
      paint(open);
      if (open && phoneMq.matches) g.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    });
  }
}

/** Per-look share code: live code with copy buttons, and a box to paste a code into this look. */
function lookCodePanel(l: Look): HTMLElement {
  const code = h('code', { id: 'look-code' });
  const help = h('span', { id: 'look-code-help', class: 'help' });
  const inp = h('input', { type: 'text', placeholder: 'Paste a look code to load it into this look', spellcheck: 'false', autocomplete: 'off' });
  const msg = h('span', { class: 'help' });
  const apply = () => {
    const t = inp.value.trim();
    if (!t) return;
    if (isPackCode(t)) { msg.className = 'help err'; msg.textContent = 'That is a pack link: use Paste code at the top.'; return; }
    try {
      const n = decodeLookCode(t), i = S.sel;
      n.notes = l.notes;                                    // codes carry no notes: keep this look's
      S.pack.looks[i] = { ...l, name: '' };                 // so the incoming name may reuse this look's
      n.name = uniqueName(n.name);
      S.pack.looks[i] = n;
      save(); renderAll();
      toast(`Loaded "${n.name}" into look ${i + 1} (Undo brings the old one back)`);
    } catch (e) { msg.className = 'help err'; msg.textContent = (e as Error).message; }
  };
  inp.addEventListener('input', () => { msg.textContent = ''; });
  inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') apply(); });
  const raw = () => { try { return encodeLookCode(cur()!); } catch { return null; } };
  return h('div', { class: 'group look-code' },
    groupHead('Look code'),
    h('div', { class: 'code-box' }, code,
      h('button', { onclick: () => { const c = raw(); if (c) copy(c, 'Code copied'); } }, 'Copy code'),
      h('button', { onclick: () => { const c = raw(); if (c) copy(`${shareBase()}#${c}`, 'Link copied'); } }, 'Copy link')),
    help,
    h('div', { class: 'code-box' }, inp, h('button', { onclick: apply }, 'Load code')),
    msg);
}
function refreshLookCode() {
  const code = document.getElementById('look-code'), help = document.getElementById('look-code-help'), l = cur();
  if (!code || !help || !l) return;
  try {
    code.textContent = encodeLookCode(l, true);
    help.className = 'help';
    help.textContent = 'Share just this look: anyone can paste the code (or open the link) in the control panel. Notes are not included.';
  } catch (e) {
    code.textContent = '—';
    help.className = 'help err';
    help.textContent = (e as Error).message;
  }
}

function dupName(l: Look, i: number): string | null {
  const j = S.pack.looks.findIndex((o, k) => k !== i && o.name.toLowerCase() === l.name.toLowerCase());
  return j >= 0 ? `Same name as look ${j + 1}.` : null;
}
const artLabel = (a: string) => ({ off: 'Off', star_light: 'Star Light', pin_hole: 'Pin Hole', blur: 'Blur (legacy: Off on v0.21+, issue #20)', white_edge: 'White Edge (legacy: Off on v0.15+)', frame: 'Frame (legacy: Off on v0.15+)' } as Record<string, string>)[a] ?? a;

function seg(label: string, opts: [string, string][], value: string, on: (v: string) => void): HTMLElement {
  return h('div', { class: 'field' }, h('span', { class: 'lbl' }, label), segCtl(label, opts, value, on));
}
/** The segmented control on its own (one choice of a few, e.g. Type, Lens correction). */
function segCtl(label: string, opts: [string, string][], value: string, on: (v: string) => void): HTMLElement {
  return h('div', { class: 'seg', role: 'radiogroup', 'aria-label': label }, ...opts.map(([v, t]) =>
    h('button', { role: 'radio', 'aria-checked': String(v === value), class: v === value ? 'on' : '', onclick: () => on(v) }, t)));
}

// ---- editor building blocks: every group has the same header (title, optional hint and Reset), every slider the same
// row (label, track, readout), every select the same row (label, control).
/** A group header. `tools` go on the right (hint text, Reset link). */
function groupHead(title: string, ...tools: (Node | string | null | false | undefined)[]): HTMLElement {
  return h('div', { class: 'g-head' }, h('h3', { class: 'lbl' }, title), h('span', { class: 'g-tools' }, ...tools));
}
const gHint = (t: string) => h('span', { class: 'g-hint' }, t);
const resetLink = (on: () => void, label = 'Reset') => h('button', { class: 'link', onclick: on }, label);
function group(title: string, tools: (Node | null | false | undefined)[], ...kids: (Node | null | false | undefined)[]): HTMLElement {
  return h('div', { class: 'group' }, groupHead(title, ...tools), ...kids);
}
/** One slider row: label (with an optional colour swatch), track, readout. */
function sliderRow(label: string | Node, s: { inp: HTMLInputElement; out: HTMLOutputElement }, swatch?: string, cls = ''): HTMLElement {
  return h('div', { class: `srow${cls ? ` ${cls}` : ''}` },
    h('span', { class: 'sname' }, swatch ? h('span', { class: 'sw', style: `background:${swatch}` }) : null, label), s.inp, s.out);
}
/** One select / control row in the same grid as the sliders. */
function pickRow(label: string, ctl: HTMLElement, ...after: (Node | null)[]): HTMLElement {
  return h('label', { class: 'srow pick' }, h('span', { class: 'sname' }, label), ctl, ...after);
}
/** An editor section (Tone, Colour, Effects…): a title over its groups. */
function edSection(title: string, sub: string, ...groups: (Node | null | false | undefined)[]): HTMLElement {
  return h('section', { class: 'ed-sec', 'aria-label': title },
    h('h2', { class: 'sec-title' }, title, sub ? h('span', { class: 'sec-sub' }, sub) : null), ...groups);
}

function slider(min: number, max: number, value: number, on: (v: number) => void, fmt = (v: number) => (v > 0 ? `+${v}` : String(v)), aria = '') {
  const shown = Math.max(min, Math.min(max, value));   // another camera's wider value shows at this camera's limit
  const out = h('output', {}, fmt(shown));
  const inp = h('input', {
    type: 'range', min, max, step: 1, value: shown, 'aria-label': aria,
    oninput: (e: Event) => { const v = Number((e.target as HTMLInputElement).value); out.textContent = fmt(v); fillRange(inp, out); draft(() => on(v)); },
    onchange: checkpoint,
    ondblclick: () => { inp.value = '0'; out.textContent = fmt(0); fillRange(inp, out); on(0); },
  });
  fillRange(inp, out);
  return { inp, out };
}
/** Paints a range's filled part from its zero point (or its minimum) to the thumb, and marks a non-zero value. */
function fillRange(inp: HTMLInputElement, out?: HTMLElement) {
  const min = Number(inp.min), max = Number(inp.max), v = Number(inp.value), span = max - min || 1;
  const z = (Math.max(min, Math.min(max, 0)) - min) / span, p = (v - min) / span;
  inp.style.setProperty('--lo', `${Math.min(z, p) * 100}%`);
  inp.style.setProperty('--hi', `${Math.max(z, p) * 100}%`);
  out?.classList.toggle('nz', v !== Math.max(min, Math.min(max, 0)));
}

function sectorPanel(l: Look, changed: () => void): HTMLElement {
  const tabs: [Tab, string, number][] = [['hue', 'Hue', cam().hl], ['light', 'Lightness', cam().hl], ['sat', 'Saturation', cam().sat]];
  const lim = tabs.find((t) => t[0] === S.tab)![2];
  const arr = l[S.tab];
  // #62: the E-P7's stock label rule (guide_label) blanks the Film-page name when saturation reaches both -5 and +5.
  const satWarn = h('p', { class: 'warn' }, 'Saturation reaches both −5 and +5, so the camera\'s Film page shows a blank name for this look (the look still works). Pull one of those sectors back to ±4 to keep the name.');
  const checkSat = () => { satWarn.hidden = !(CAM === 'ep7' && l.sat.includes(5) && l.sat.includes(-5)); };
  checkSat();
  const rows = SECTORS.map((name, k) => {
    const { inp, out } = slider(-lim, lim, arr[k], (v) => { arr[k] = v; checkSat(); changed(); }, undefined, `${name} ${S.tab}`);
    return sliderRow(name, { inp, out }, SWATCH[k]);
  });
  const tabName = tabs.find((t) => t[0] === S.tab)![1];
  return h('div', { class: 'group' },
    groupHead('HSL', gHint(`±${lim} per sector on the ${cam().short}`), arr.some((v) => v !== 0) ? resetLink(() => { arr.fill(0); renderEditor(); changed(); }, `Reset ${tabName}`) : null),
    h('div', { class: 'tabs', role: 'tablist' }, ...tabs.map(([t, label]) => h('button', {
      role: 'tab', 'aria-selected': String(t === S.tab), class: t === S.tab ? 'on' : '',
      onclick: () => { S.tab = t; renderEditor(); },
    }, label, l[t].some((v) => v !== 0) ? h('span', { class: 'dot' }) : null))),
    h('div', { class: 'sectors' }, ...rows),
    satWarn,
    h('p', { class: 'help' }, ...overNote(arr, lim), CAM === 'penf' && S.tab === 'sat'
      ? 'Saved directly in PENFMOD/LOOKS.BIN (±7 per sector in Color Creator mode). '
      : CAM === 'ep7' && S.tab === 'sat'
        ? 'A Film pick sets the camera\'s saturation from these values on Caduceus v0.24 or later, for looks with a tone. It is also stored for MONO colour slots (looks without a tone). '
        : '', 'Double-click any slider to zero it.'));
}

/** Small live tone-curve graph: x = the stock rendering, y = with this look's tone (the camera LUT model). */
function toneCurve(tone: Tone): { svg: SVGSVGElement; draw: () => void } {
  const NS = 'http://www.w3.org/2000/svg', S0 = 200, P = 8, W = S0 - 2 * P;
  const el = <K extends keyof SVGElementTagNameMap>(t: K, a: Record<string, string | number>) => {
    const e = document.createElementNS(NS, t);
    for (const [k, v] of Object.entries(a)) e.setAttribute(k, String(v));
    return e;
  };
  const svg = el('svg', { viewBox: `0 0 ${S0} ${S0}`, width: S0, height: S0, class: 'tone-curve', role: 'img', 'aria-label': 'Tone curve: stock input to look output' });
  const X = (v: number) => P + v * W, Y = (v: number) => P + (1 - v) * W;
  svg.append(el('rect', { x: P, y: P, width: W, height: W, class: 'tc-frame' }));
  for (let i = 1; i < 4; i++) {
    svg.append(el('line', { x1: X(i / 4), y1: Y(0), x2: X(i / 4), y2: Y(1), class: 'tc-grid' }));
    svg.append(el('line', { x1: X(0), y1: Y(i / 4), x2: X(1), y2: Y(i / 4), class: 'tc-grid' }));
  }
  svg.append(el('line', { x1: X(0), y1: Y(0), x2: X(1), y2: Y(1), class: 'tc-ident' }));
  const path = el('path', { class: 'tc-curve', d: '' });
  const dB = el('circle', { r: 3.5, class: 'tc-end' }), dW = el('circle', { r: 3.5, class: 'tc-end' });
  svg.append(path, dB, dW);
  const draw = () => {
    const t = previewToneLut(tone, 128);
    let d = '';
    t.forEach((v, i) => { d += `${i ? 'L' : 'M'}${X(i / 128).toFixed(1)},${Y(v).toFixed(1)}`; });
    path.setAttribute('d', d);
    dB.setAttribute('cx', String(X(0))); dB.setAttribute('cy', String(Y(t[0])));
    dW.setAttribute('cx', String(X(1))); dW.setAttribute('cy', String(Y(t[128])));
    dB.classList.toggle('on', tone.blacks !== 0); dW.classList.toggle('on', tone.whites !== 0);
  };
  draw();
  return { svg, draw };
}

const TONE_LABEL: Record<keyof Tone, string> = { highlights: 'Highlights', shadows: 'Shadows', midtones: 'Midtones', blacks: 'Blacks', whites: 'Whites' };
function tonePanel(l: Look, changed: () => void): HTMLElement {
  const rows = TONE_KEYS.map((k) => {
    const lim = toneLimit(k);
    const { inp, out } = slider(-lim, lim, l.tone[k], (v) => { l.tone[k] = v; drawCurve(); changed(); }, undefined, TONE_LABEL[k]);
    return sliderRow(TONE_LABEL[k], { inp, out });
  });
  const { svg, draw: drawCurve } = toneCurve(l.tone);
  const hw = cam().lookHw;
  const curveSel = hw ? h('select', { 'aria-label': 'Base curve', onchange: (e: Event) => {
    const v = (e.target as HTMLSelectElement).value;
    if (v) l.curve = v as Curve; else delete l.curve;
    renderEditor(); changed();
  } }, h('option', { value: '', selected: !l.curve }, 'Camera'),
    ...CURVES.map((c) => h('option', { value: c, selected: l.curve === c }, CURVE_LABEL[c]))) : null;
  return h('div', { class: 'group' },
    groupHead('Curve and levels', !toneIsZero(l.tone) || l.curve ? resetLink(() => { for (const k of TONE_KEYS) l.tone[k] = 0; delete l.curve; renderEditor(); changed(); }) : null),
    curveSel ? pickRow('Base curve', curveSel) : null,
    svg,
    ...rows.slice(0, 3),
    h('div', { class: 'tone-sep' }),
    ...rows.slice(3),
    h('p', { class: 'help' },
      'Highlights / Shadows / Midtones (±7): picking the look sets the profile\'s own tone settings to these. ',
      'Blacks / Whites (±5) move the ends of the tone curve (+Blacks lifts to a matte black, −Whites rolls the white point off); ',
      'they act in COLOR slots, and a look with a tone is COLOR-only (it cannot go in a MONO slot). Needs Caduceus v0.19 or later. ',
      'The graph shows stock → this look (camera tone LUT model); dots mark the Blacks and Whites ends.',
      hw ? ' Base curve (E-P7 v0.34 or later): picking this look on the Film page sets the profile\'s base curve (LOOKS.BIN v4), and COLOR slots of the starter BUNDLES.BIN get it; older firmware: not written. Look codes leave it out; pack links keep it.' : ''),
  );
}

/** Split toning (the shared `split` field): a shadow and a highlight tint, a wheel colour and a strength each. */
function splitPanel(l: Look, changed: () => void): HTMLElement {
  const sp = () => (l.split ??= { sh_color: 0, sh: 0, hl_color: 0, hl: 0 });
  const tidy = () => { if (l.split && !l.split.sh && !l.split.hl) delete l.split; };
  const row = (label: string, ck: 'sh_color' | 'hl_color', sk: 'sh' | 'hl') => {
    const sel = h('select', { 'aria-label': `${label} colour`, onchange: (e: Event) => { sp()[ck] = Number((e.target as HTMLSelectElement).value); tidy(); changed(); } },
      ...SPLIT_COLOURS.map(([nm], k) => h('option', { value: k, selected: k === (l.split?.[ck] ?? 0) }, nm)));
    const { inp, out } = slider(-SPLIT_MAX, SPLIT_MAX, l.split?.[sk] ?? 0, (v) => { sp()[sk] = v; tidy(); changed(); }, undefined, `${label} strength`);
    return h('div', { class: 'srow split' }, h('span', { class: 'sname' }, label), sel, inp, out);
  };
  return h('div', { class: 'group' },
    groupHead('Split tone', hasSplit(l) ? resetLink(() => { delete l.split; renderEditor(); changed(); }) : null),
    row('Shadows', 'sh_color', 'sh'), row('Highlights', 'hl_color', 'hl'),
    h('p', { class: 'help' }, CAM === 'penf'
      ? 'Saved directly in PENFMOD/LOOKS.BIN (PFCR v1). Works on both Colour and B&W looks.'
      : CAM === 'om3' ? 'Saved in LOOKS.BIN (Caduceus for OM-3 v0.26 or later). A minus strength tints toward the opposite colour (written as the opposite wheel colour, as v0.28 has no minus).'
      : 'E-P7 v0.32 or later: picking this look on the camera sets the profile\'s split tone (LOOKS.BIN), and COLOR slots of the starter BUNDLES.BIN get it. Older firmware: not written. Look codes leave it out; pack links keep it.'));
}

// The preset the user last picked for a look, so a weak strength step two mixes share keeps that name.
const mixPick = new WeakMap<Look, string>();
/** v0.34 colour mix editor (shared `matrix` field): one row per output colour, presets + strength, the 3 x 3 sent. */
function colourMixPanel(l: Look, changed: () => void): HTMLElement {
  const set = (m: number[] | undefined) => { if (m) l.matrix = m; else delete l.matrix; };
  const sliders: { inp: HTMLInputElement; out: HTMLOutputElement; i: number }[] = [];
  const selfs: HTMLElement[] = [];
  const rows = MIX_ROWS.map((r) => {
    const self = h('span', { class: 'mx-self', title: `${r.out}'s own amount: 128 minus the two values below, so the row sums to 1.0` });
    selfs.push(self);
    return h('div', { class: `mx-row mx-${r.key}`, role: 'group', 'aria-label': `${r.out} output` },
      h('div', { class: 'mx-t' }, h('span', { class: 'mx-dot' }), h('span', {}, r.out), self),
      ...r.from.map(([src, i]) => {
        const { inp, out } = slider(-MATRIX_MAX, MATRIX_MAX, l.matrix?.[i] ?? 0, (v) => {
          set(setMixEntry(l.matrix, i, v)); mixPick.delete(l); sync(); changed();
        }, undefined, `${r.out} from ${src}`);
        sliders.push({ inp, out, i });
        return sliderRow(`from ${src}`, { inp, out }, undefined, 'mx-sl');
      }));
  });
  const presetBtn = (name: string, label = name) => h('button', {
    class: 'chip mx-p', 'data-mix': name, 'aria-pressed': 'false',
    onclick: () => {
      if (name === 'off') { delete l.matrix; mixPick.delete(l); }
      else { const st = mixState(l.matrix, mixPick.get(l)); set(applyMix(name, st && st.name !== name ? st.pct : 100)); mixPick.set(l, name); }
      sync(); changed();
    },
  }, label);
  const presets = h('div', { class: 'chips', role: 'group', 'aria-label': 'Named mixes' },
    presetBtn('off', 'Off'), ...NAMED_MIXES.map((m) => presetBtn(m.name)));
  const own = h('span', { class: 'badge-soft' }, 'Own numbers');
  const str = slider(1, 10, 10, (v) => {
    const st = mixState(l.matrix, mixPick.get(l));
    if (!st) return;
    set(applyMix(st.name, 10 * Math.max(1, v))); mixPick.set(l, st.name); sync(); changed();
  }, (v) => `${v * 10} %`, 'Mix strength');
  const strRow = sliderRow('Strength', str, undefined, 'mx-str');
  const grid = h('div', { class: 'mx-grid', role: 'table', 'aria-label': 'Matrix sent to the camera, in 1/128' });
  const reset = h('button', { class: 'link', onclick: () => { delete l.matrix; mixPick.delete(l); sync(); changed(); } }, 'Reset');
  const cmp = h('button', { class: 'link', onclick: () => setSplitView(!S.split) });
  function sync() {
    const M = fullMatrix(l.matrix), st = mixState(l.matrix, mixPick.get(l));
    for (const s of sliders) {
      const v = Math.max(-MATRIX_MAX, Math.min(MATRIX_MAX, l.matrix?.[s.i] ?? 0));
      if (Number(s.inp.value) !== v) s.inp.value = String(v);
      s.out.textContent = v > 0 ? `+${v}` : String(v); fillRange(s.inp, s.out);
    }
    selfs.forEach((e, r) => { e.textContent = `self ${M[r][r]}`; });
    presets.querySelectorAll<HTMLButtonElement>('.mx-p').forEach((b) => {
      const on = b.dataset.mix === 'off' ? matrixIsZero(l.matrix) : st?.name === b.dataset.mix;
      b.classList.toggle('on', on); b.setAttribute('aria-pressed', String(on));
    });
    own.hidden = !l.matrix || !!st;
    strRow.hidden = !st;
    if (st) { str.inp.value = String(st.pct / 10); str.out.textContent = `${st.pct} %`; fillRange(str.inp); }
    reset.hidden = matrixIsZero(l.matrix);
    cmp.textContent = S.split ? 'Hide before / after' : 'Before / after in preview';
    const ch = ['R', 'G', 'B'];
    grid.replaceChildren(
      h('div', { class: 'mx-h', role: 'row' }, h('span', { role: 'columnheader' }), ...ch.map((c) => h('span', { role: 'columnheader' }, `in ${c}`))),
      ...M.map((row, r) => h('div', { class: 'mx-h', role: 'row' }, h('span', { role: 'rowheader' }, `out ${ch[r]}`),
        ...row.map((v, c) => h('span', { role: 'cell', class: r === c ? 'mx-d' : v ? 'mx-o' : 'mx-z', title: (v / 128).toFixed(3) }, String(v))))));
  }
  syncMix = sync;
  sync();
  return h('div', { class: 'group mx' },
    groupHead('Colour mix', gHint('1 step = 1/128'), reset),
    h('div', { class: 'mx-top' }, presets, own),
    strRow,
    ...rows,
    h('div', { class: 'mx-gridwrap' },
      groupHead('Matrix sent to the camera', gHint('rows sum to 128')),
      grid),
    h('p', { class: 'help' }, 'The camera keeps each row summing to 1.0, so greys never pick up a cast: only the six "from" amounts are set, and each colour\'s own amount (self) follows. "Red from Green +32" moves red a quarter of the way toward green, in linear light. ',
      'The presets are the camera\'s named mixes (Extras page, v0.34b); Strength scales one 10 to 100 %, as the camera does. ',
      'E-P7 v0.34 or later: picking this look on the Film page sets the profile\'s colour mix (LOOKS.BIN v4), and COLOR slots of the starter BUNDLES.BIN get it. Older firmware: not written. Look codes leave it out; pack links keep it. ', cmp));
}
let syncMix: (() => void) | null = null;

function monoPanel(l: Look, changed: () => void): HTMLElement {
  const mf = (l.advice.mono_filter ??= { colour: 'none', strength: 1 });
  return group('Mono colour filter', [gHint('advice')],
    pickRow('Filter', h('select', { onchange: (e: Event) => { mf.colour = (e.target as HTMLSelectElement).value as typeof mf.colour; changed(); } },
      ...MONO_FILTERS.map((c) => h('option', { value: c, selected: c === mf.colour }, c[0].toUpperCase() + c.slice(1))))),
    sliderRow('Strength', slider(1, 3, mf.strength, (v) => { mf.strength = v; changed(); }, String, 'Filter strength')),
    h('p', { class: 'help' }, 'Mono looks use the camera\'s Monochrome profile; the per-sector colour sliders do not apply. The filter is advice for the camera setting (and the preview).'));
}

/** PEN-F base tone curve selector (PFCR v1 +1: works on both Colour and B&W looks). */
function penfCurvePanel(l: Look, changed: () => void): HTMLElement {
  const curveSel = h('select', {
    'aria-label': 'Base curve',
    onchange: (e: Event) => {
      const v = (e.target as HTMLSelectElement).value;
      if (v) l.curve = v as Curve; else delete l.curve;
      renderEditor(); changed();
    },
  },
  h('option', { value: '', selected: !l.curve }, 'Camera (off)'),
  ...CURVES.map((c) => h('option', { value: c, selected: l.curve === c }, CURVE_LABEL[c])));
  return group('Base curve', [l.curve ? resetLink(() => { delete l.curve; renderEditor(); changed(); }) : null],
    pickRow('Base curve', curveSel),
    h('p', { class: 'help' }, 'Saved directly in PENFMOD/LOOKS.BIN (PFCR v1). Applies to both Colour and B&W film stocks in Color Creator (CRT) mode.'));
}

/** PEN-F per-look film grain selector (PFCR v1 +4: Off / Fine / Film / Heavy). */
function penfGrainPanel(l: Look, changed: () => void): HTMLElement {
  const curGrain: Grain = (['off', 'fine', 'film', 'high'] as Grain[])[penfGrainLevel(l)];
  return group('Film grain', [curGrain !== 'off' ? resetLink(() => { l.grain = 'off'; delete l.film_grain; renderEditor(); changed(); }) : null],
    segCtl('Film grain', PENF_GRAIN_OPTS, curGrain, (v) => {
      l.grain = v as Grain;
      delete l.film_grain;
      renderEditor(); changed();
    }),
    h('p', { class: 'help' }, 'Per-look film grain saved in PENFMOD/LOOKS.BIN (Off, Fine, Film, Heavy). Rendered in-camera on JPEG capture.'));
}

/** PEN-F monochrome RGB channel mixer (PFCR v1 3x3 Q8 matrix, 3 weights summing to 128). */
function penfBwMixerPanel(l: Look, changed: () => void): HTMLElement {
  const rgb = (): [number, number, number] => {
    const v = resolveBwRgb(l);
    return [v[0], v[1], v[2]];
  };
  const setRgb = (next: [number, number, number]) => {
    l.bw_rgb = [next[0], next[1], next[2]];
  };
  const sliders: { inp: HTMLInputElement; out: HTMLOutputElement; ch: 0 | 1 | 2 }[] = [];
  const adjust = (ch: 0 | 1 | 2, val: number) => {
    const cur = rgb();
    const clamped = Math.max(0, Math.min(128, Math.round(val)));
    const rem = 128 - clamped;
    const others: (0 | 1 | 2)[] = ch === 0 ? [1, 2] : ch === 1 ? [0, 2] : [0, 1];
    const oSum = cur[others[0]] + cur[others[1]];
    const next: [number, number, number] = [...cur];
    next[ch] = clamped;
    if (oSum <= 0) {
      next[others[0]] = Math.floor(rem / 2);
      next[others[1]] = rem - next[others[0]];
    } else {
      const a = Math.round((cur[others[0]] / oSum) * rem);
      next[others[0]] = Math.max(0, Math.min(rem, a));
      next[others[1]] = rem - next[others[0]];
    }
    setRgb(next);
    sync();
    changed();
  };
  const chMeta: [0 | 1 | 2, string, string][] = [[0, 'Red', '#d03434'], [1, 'Green', '#45a845'], [2, 'Blue', '#3d5bd0']];
  const rows = chMeta.map(([ch, label, swatch]) => {
    const s = slider(0, 128, rgb()[ch], (v) => adjust(ch, v), (v) => `${v} (${Math.round((v / 128) * 100)}%)`, `B&W ${label} weight`);
    sliders.push({ ...s, ch });
    return sliderRow(label, s, swatch, 'wide-out');
  });
  const presets = h('div', { class: 'chips', role: 'group', 'aria-label': 'B&W channel presets' },
    ...PENF_BW_PRESETS.map((pr) => h('button', {
      class: 'chip mx-p', 'data-bw': pr.name,
      onclick: () => { setRgb([...pr.rgb]); sync(); changed(); },
    }, pr.name)));
  function sync() {
    const cur = rgb();
    for (const s of sliders) {
      const v = cur[s.ch];
      if (Number(s.inp.value) !== v) s.inp.value = String(v);
      s.out.textContent = `${v} (${Math.round((v / 128) * 100)}%)`;
      fillRange(s.inp, s.out);
    }
    presets.querySelectorAll<HTMLButtonElement>('.mx-p').forEach((b) => {
      const pr = PENF_BW_PRESETS.find((x) => x.name === b.dataset.bw);
      const on = !!pr && pr.rgb[0] === cur[0] && pr.rgb[1] === cur[1] && pr.rgb[2] === cur[2];
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', String(on));
    });
  }
  sync();
  const isDefault = () => {
    const cur = rgb();
    return cur[0] === PENF_BW_DEFAULT_RGB[0] && cur[1] === PENF_BW_DEFAULT_RGB[1] && cur[2] === PENF_BW_DEFAULT_RGB[2];
  };
  return group('B&W channel mixer', [gHint('sum = 128'), !isDefault() ? resetLink(() => { setRgb([...PENF_BW_DEFAULT_RGB]); sync(); changed(); }) : null],
    presets,
    ...rows,
    h('p', { class: 'help' }, 'Controls how Red, Green, and Blue light mix into monochrome luminance (written as a neutral Q8 3×3 matrix with saturation locked to −7 in PENFMOD/LOOKS.BIN). Raise Red for dramatic skies (Tri-X / Infrared), Green for smooth skin (Acros), or Blue for vintage Ortho.'));
}

function effectPanel(l: Look, changed: () => void): HTMLElement {
  const v0 = () => (!l.effect ? 0 : l.effect.type === 'clarity' ? l.effect.strength : -l.effect.strength);
  const fmt = (x: number) => (x === 0 ? 'Off' : x < 0 ? `Glow ${-x}` : `Clarity ${x}`);
  // Halo (E-P7 0.31+ halation): one control, as the camera's Halo row (v0.36): Yellow High .. Off .. Red High. It shares the
  // Glow strength: Low / Med / High = Glow 2 / 4 / 5. Yellow = the shared `amber` tint; a warm / cool look keeps its tint
  // (shown as its own choice) until another is picked. Cameras without halo colours (OM-3) offer Off and Red.
  const choices = (): string[] => {
    const cur = haloChoice(l);
    const base = cam().tints ? [...HALO_CHOICES] : HALO_CHOICES.filter((c) => c === 'off' || c.startsWith('red-'));
    return base.includes(cur as (typeof HALO_CHOICES)[number]) ? base : [cur, ...base];
  };
  const haloSel = h('select', { 'aria-label': 'Halo' }) as HTMLSelectElement;
  const fillHalo = () => {
    const cur = haloChoice(l);
    haloSel.replaceChildren(...choices().map((c) => h('option', { value: c, selected: c === cur }, haloLabel(c))));
  };
  fillHalo();
  const haloRow = pickRow('Halo', haloSel);
  haloRow.title = 'Glow around bright lights, like CineStill (Red) or a warmer Yellow. Uses the Glow channel: Low, Med and High set Glow 2, 4 and 5.';
  const show = () => { haloRow.hidden = !cam().halo; };
  const { inp, out } = slider(-5, 5, v0(), (x) => {
    if (x === 0) l.effect = null;
    else if (x > 0) l.effect = { type: 'clarity', strength: x };
    else {
      const keep = l.effect && l.effect.type !== 'clarity' ? l.effect : null;
      l.effect = { type: keep?.type ?? 'bloom', strength: -x, ...(keep?.tint ? { tint: keep.tint } : {}) };
    }
    fillHalo();
    show();
    changed();
  }, fmt, 'Glow to clarity');
  const apply = () => {
    setHaloChoice(l, haloSel.value);
    fillHalo();
    (inp as HTMLInputElement).value = String(v0());
    out.textContent = fmt(v0());
    fillRange(inp, out);
    show();
    changed();
  };
  haloSel.addEventListener('change', apply);
  show();
  return group(cam().halo ? 'Glow, clarity and halo' : 'Glow and clarity', [],
    sliderRow('Glow ↔ Clarity', { inp, out }, undefined, 'wide-out'),
    haloRow,
    h('p', { class: 'help' }, 'Left of centre: Glow (a soft bloom); right: Clarity (local contrast).', cam().tints ? ' Halo is a red or yellow glow around bright lights, one choice as on the camera (Yellow High … Off … Red High); it uses the Glow strength (Low, Med, High = Glow 2, 4, 5).'
      : cam().halo ? ' Halo is a red glow around bright lights: Caduceus for OM-3 v0.28 or later writes it as Halation at the Glow strength (older versions: Glow only).' : ''));
}

function wbPanel(l: Look, changed: () => void): HTMLElement {
  const on = l.wb !== null;
  const box = h('input', {
    type: 'checkbox', checked: on,
    onchange: (e: Event) => { l.wb = (e.target as HTMLInputElement).checked ? { a_b: 0, g_m: 0 } : null; renderEditor(); changed(); },
  });
  const rows = on ? [['a_b', 'A–B', 'Amber +  /  Blue −'], ['g_m', 'G–M', 'Green +  /  Magenta −']].map(([k, label, tip]) => {
    const { inp, out } = slider(-cam().wb, cam().wb, l.wb![k as 'a_b'], (v) => { l.wb![k as 'a_b'] = v; changed(); }, undefined, label);
    const r = sliderRow(label, { inp, out }); r.title = tip; return r;
  }) : [];
  return h('div', { class: 'group' },
    groupHead('White balance'),
    h('label', { class: 'check' }, box, h('span', {}, 'Shift WB for this look'),
      h('span', { class: 'help' }, !on ? (CAM === 'om3' ? 'off: no shift' : 'off: your own WB fine-tune applies') : CAM === 'om3' ? 'added to the camera\'s own WB for this look' : 'overrides the camera\'s WB fine-tune for this look')),
    ...rows,
    ...(on ? overNote([l.wb!.a_b, l.wb!.g_m], cam().wb).map((n) => h('span', { class: 'help' }, n)) : []));
}

/** Tells the user when a look made for a wider camera is being limited here. */
function overNote(vals: number[], lim: number): string[] {
  return vals.some((v) => Math.abs(v) > lim) ? [`Some values go beyond the ${cam().short}'s ±${lim}: it uses ±${lim}. Your value is kept until you move that slider. `] : [];
}

function settingsPanel(l: Look, changed: () => void): HTMLElement {
  const row = (label: string, lim: number, value: number, on: (v: number) => void, lo = -lim, fmt?: (v: number) => string) => {
    const { inp, out } = slider(lo, lim, value, on, fmt, label);
    return sliderRow(label, { inp, out }, undefined, 'wide-out');
  };
  return h('div', { class: 'group' },
    groupHead('Contrast, sharpness, shading'),
    row('Contrast', OM3.contrast, l.advice.contrast ?? 0, (v) => { l.advice.contrast = v; changed(); }),
    row('Sharp', SHARP.hi, l.advice.sharpness ?? 0, (v) => { l.advice.sharpness = v; changed(); }, SHARP.lo, sharpLabel),
    row('Shading', OM3.shading, l.vignette, (v) => { l.vignette = v; changed(); }),
    h('span', { class: 'help' }, `Saved in the look on the ${cam().short}. Sharpness and Shading aren't shown in the preview.`));
}

function refreshProblems() {
  const el = document.getElementById('problems');
  const probs = validateCurPack(S.pack);
  if (el) {
    const mine = probs.filter((p) => p.look === S.sel);
    el.replaceChildren(...(mine.length ? [h('ul', { class: 'problems' }, ...mine.map((p) => h('li', {}, p.message)))] : []));
  }
  const bad = new Set(probs.map((p) => p.look));
  document.querySelectorAll('#list li.look').forEach((li, k) => li.classList.toggle('bad', bad.has(k)));
}

// ---------------------------------------------------------------- preview
let srcData: ImageData | null = null;
let userPhoto: ImageData | null = null;
let canvas: HTMLCanvasElement;
let previewQueued = false;

function buildPreview() {
  canvas = h('canvas', { class: 'pv', 'aria-label': 'Approximate preview of the selected look' });
  const thumbs = h('div', { class: 'thumbs' },
    ...SAMPLES.map((s) => h('button', { class: `thumb${S.image === s.id ? ' on' : ''}`, 'data-id': s.id, onclick: () => pickImage(s.id), title: s.label },
      h('img', { src: `./samples/${s.id}.jpg`, alt: s.label, loading: 'lazy' }))),
    h('button', { class: `thumb own${S.image === 'user' ? ' on' : ''}`, 'data-id': 'user', onclick: () => (userPhoto ? pickImage('user') : $<HTMLInputElement>('#photo').click()), title: 'Your photo (stays on this device)' },
      h('span', {}, '+ Your photo')),
    h('button', { class: `thumb chart${S.image === 'chart' ? ' on' : ''}`, 'data-id': 'chart', onclick: () => pickImage('chart'), title: 'Test chart: hue sweep, saturation steps, colour patches and a grey ramp' },
      h('span', {}, 'Test chart')));
  const cmp = h('button', {
    class: 'compare', title: 'Hold to see the original',
    onpointerdown: () => { S.compare = true; schedulePreview(); },
    onpointerup: () => { S.compare = false; schedulePreview(); },
    onpointerleave: () => { if (S.compare) { S.compare = false; schedulePreview(); } },
  }, 'Hold: original');
  before = h('canvas', { class: 'pv before', 'aria-hidden': 'true' });
  // Before / after divider (design after androidfanman/caduceus-om3 Look Lab, see NOTICE): the original sits on top of
  // the look, clipped to the left of --cut; drag the line (or anywhere on the photo), or use the arrow keys on it.
  const wrap = h('div', { class: 'pv-wrap' });
  const divider = h('div', {
    class: 'divider', role: 'slider', tabindex: 0, 'aria-label': 'Before / after divider', 'aria-valuemin': 0, 'aria-valuemax': 100,
    'aria-orientation': 'horizontal',
    onkeydown: (e: KeyboardEvent) => {
      const k = e.shiftKey ? 10 : 2;
      const v = e.key === 'ArrowLeft' || e.key === 'ArrowDown' ? S.cut - k : e.key === 'ArrowRight' || e.key === 'ArrowUp' ? S.cut + k
        : e.key === 'Home' ? 0 : e.key === 'End' ? 100 : e.key === 'PageDown' ? S.cut - 10 : e.key === 'PageUp' ? S.cut + 10 : null;
      if (v === null) return;
      e.preventDefault(); setCut(v);
    },
  }, h('span', { class: 'knob' }));
  let dragId: number | null = null;
  const at = (e: PointerEvent) => { const r = wrap.getBoundingClientRect(); setCut(((e.clientX - r.left) / Math.max(1, r.width)) * 100); };
  const down = (e: PointerEvent) => {
    if (!S.split || e.button > 0 || (e.target as HTMLElement).closest('.compare')) return;
    dragId = e.pointerId; wrap.setPointerCapture(e.pointerId); wrap.classList.add('dragging'); at(e);
    if (e.target === divider || divider.contains(e.target as Node)) divider.focus();
  };
  wrap.addEventListener('pointerdown', down);
  wrap.addEventListener('pointermove', (e) => { if (dragId === e.pointerId) at(e); });
  const up = (e: PointerEvent) => { if (dragId === e.pointerId) { dragId = null; wrap.classList.remove('dragging'); } };
  wrap.addEventListener('pointerup', up); wrap.addEventListener('pointercancel', up);
  wrap.append(canvas, before, divider,
    h('span', { class: 'side l' }, 'Before'), h('span', { class: 'side r' }, 'After'),
    h('span', { class: 'badge', id: 'pv-badge' }, 'Approximate preview'), cmp);
  $('#preview').replaceChildren(
    wrap,
    thumbs,
    h('div', { class: 'pv-opts' },
      h('label', { class: 'check' }, h('input', { type: 'checkbox', id: 'pv-split', checked: S.split, onchange: (e: Event) => setSplitView((e.target as HTMLInputElement).checked) }),
        h('span', {}, 'Before / after')),
      h('label', { class: 'check' }, h('input', { type: 'checkbox', checked: S.advice, onchange: (e: Event) => { S.advice = (e.target as HTMLInputElement).checked; schedulePreview(); } }),
        h('span', {}, 'Include advice (contrast)')),
      h('label', { class: 'check', id: 'pv-grain', title: 'Preview only: shows a COLOR profile\'s Grain setting (Profile settings, beside the starter slots). Grain is never part of a look.' }, h('span', {}, 'Profile grain'),
        h('select', { onchange: (e: Event) => { S.grain = (e.target as HTMLSelectElement).value as FilmGrain; schedulePreview(); } },
          ...GRAIN_OPTS.map(([v, t]) => h('option', { value: v, selected: v === S.grain }, t)))),
      h('button', { class: 'link', onclick: () => $<HTMLInputElement>('#photo').click() }, 'Use your own photo…')),
    h('p', { class: 'help', id: 'pv-split-help' }, 'Drag the line on the photo to compare before and after (or focus it and use the arrow keys).'),
    h('p', { class: 'help' }, 'A rough desktop-sim port running on JPEGs, not the camera\'s pipeline: use it for direction and strength, then check on the camera. Your own photo never leaves this browser.'));
  applySplit();
  pickImage(S.image);
}
let before: HTMLCanvasElement;
let beforeOf: ImageData | null = null;   // the image the before canvas holds
function setCut(v: number) { S.cut = Math.max(0, Math.min(100, Math.round(v * 10) / 10)); applySplit(); }
/** Show or hide the before / after divider (the preview's and the Colour mix editor's shared compare). */
function setSplitView(on: boolean) {
  S.split = on;
  try { localStorage.setItem('caduceus-pv-split', on ? '1' : '0'); } catch { /* private mode */ }
  const cb = document.getElementById('pv-split') as HTMLInputElement | null;
  if (cb) cb.checked = on;
  applySplit(); syncMix?.();
  if (on) document.querySelector('.pv-wrap')?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
}
function applySplit() {
  const wrap = document.querySelector<HTMLElement>('.pv-wrap');
  if (!wrap) return;
  wrap.classList.toggle('split', S.split);
  wrap.style.setProperty('--cut', `${S.cut}%`);
  const d = wrap.querySelector('.divider');
  d?.setAttribute('aria-valuenow', String(Math.round(S.cut)));
  d?.setAttribute('aria-valuetext', `${Math.round(S.cut)} % before`);
  const help = document.getElementById('pv-split-help');
  if (help) help.hidden = !S.split;
}

async function pickImage(id: string) {
  S.image = id;
  document.querySelectorAll('.thumb').forEach((t) => t.classList.toggle('on', (t as HTMLElement).dataset.id === id));
  const amb = document.getElementById('ambient');
  if (amb && id !== 'user' && id !== 'chart') amb.style.backgroundImage = `url("./samples/${id}.jpg")`;
  if (id === 'user') { srcData = userPhoto; schedulePreview(); if (S.browse) renderEditor(); return; }
  if (id === 'chart') { srcData = new ImageData(testChart(), 900, 600); schedulePreview(); if (S.browse) renderEditor(); return; }
  try {
    const img = new Image();
    img.src = `./samples/${id}.jpg`;
    await img.decode();
    srcData = toImageData(img, img.naturalWidth, img.naturalHeight);
    if (S.image === id) { schedulePreview(); if (S.browse) renderEditor(); }
  } catch { toast('Could not load the sample image', 'err'); }
}

function toImageData(img: CanvasImageSource, w: number, h0: number, max = 1024): ImageData {
  const k = Math.min(1, max / Math.max(w, h0));
  const W = Math.round(w * k), H = Math.round(h0 * k);
  const c = document.createElement('canvas');
  c.width = W; c.height = H;
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(img, 0, 0, W, H);
  return ctx.getImageData(0, 0, W, H);
}

async function onPhoto(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0];
  (e.target as HTMLInputElement).value = '';
  if (!f) return;
  try {
    const bmp = await createImageBitmap(f, { imageOrientation: 'from-image' } as ImageBitmapOptions);
    userPhoto = toImageData(bmp, bmp.width, bmp.height);
    userPhotoN++;
    bmp.close();
    pickImage('user');
  } catch { toast('That file could not be read as an image', 'err'); }
}

function schedulePreview() {
  if (previewQueued) return;
  previewQueued = true;
  requestAnimationFrame(() => {
    previewQueued = false;
    const pg = document.getElementById('pv-grain');
    if (pg) pg.hidden = cam().lookNr || cam().lookGrain;
    const badge = document.getElementById('pv-badge');
    if (badge) { badge.textContent = S.peek ? `Preview · ${S.peek.look.name} (${S.peek.from})` : 'Approximate preview'; badge.classList.toggle('peek', !!S.peek); }
    if (!srcData || !canvas) return;
    if (canvas.width !== srcData.width || canvas.height !== srcData.height) { canvas.width = srcData.width; canvas.height = srcData.height; }
    if (before && beforeOf !== srcData) {
      before.width = srcData.width; before.height = srcData.height;
      before.getContext('2d')!.putImageData(srcData, 0, 0); beforeOf = srcData;
    }
    const ctx = canvas.getContext('2d')!;
    const l = S.peek?.look ?? cur();
    if (S.compare || !l) { ctx.putImageData(srcData, 0, 0); return; }
    const out = ctx.createImageData(srcData.width, srcData.height);
    renderLook(srcData, out, CAM === 'om3' ? om3PreviewLook(l) : l, {
      advice: S.advice, nr: cam().lookNr, grain: cam().lookNr || cam().lookGrain ? 'off' : S.grain, penfGrain: cam().lookGrain,
    });
    ctx.putImageData(out, 0, 0);
  });
}

// ---------------------------------------------------------------- import / export / share
function openFile() { $<HTMLInputElement>('#file').click(); }
async function onFile(e: Event) {
  const f = (e.target as HTMLInputElement).files?.[0];
  (e.target as HTMLInputElement).value = '';
  if (!f) return;
  const bytes = new Uint8Array(await f.arrayBuffer());
  const magic = bytes.length >= 4 ? String.fromCharCode(...bytes.subarray(0, 4)) : '';
  if (magic === 'PFCR') {
    try {
      const p = decodePenfPfcr(bytes, f.name.replace(/\.bin$/i, '') || 'PEN-F LOOKS.BIN');
      const c = penfCounts(p);
      replacePack(p, `Opened ${f.name} (${c.color} colour + ${c.bw} B&W PEN-F looks)`);
    } catch (err) { toast((err as Error).message, 'err'); }
    return;
  }
  if (magic === 'OM3N') { toast('That is NAMES.BIN (name pictures). Open LOOKS.BIN instead: it holds the names too.', 'err'); return; }
  if (magic === 'OM3P') {
    try {
      const { pack: p, notes } = looksBinImport(bytes, f.name.replace(/\.bin$/i, '') || 'LOOKS.BIN');
      replacePack(p, `Opened ${f.name} (${p.looks.length} OM-3 looks)${notes.length ? `. Not in the shared look format: ${notes.join('; ')}` : ''}`);
    } catch (err) { toast((err as Error).message, 'err'); }
    return;
  }
  if (magic === 'EP7B') {   // a card LOOKS.BIN
    try {
      const p = decodeLooksBin(bytes, f.name.replace(/\.bin$/i, '') || 'LOOKS.BIN');
      replacePack(p, `Opened ${f.name} (${p.looks.length} looks; LOOKS.BIN has no notes or Art Effects)`);
    } catch (err) { toast((err as Error).message, 'err'); }
    return;
  }
  try {
    const p = parsePack(JSON.parse(new TextDecoder().decode(bytes)));
    replacePack(p, `Opened "${p.name}" (${p.looks.length} looks)`);
  } catch (err) { toast(`Not a pack file or LOOKS.BIN: ${(err as Error).message}`, 'err'); }
}

function replacePack(p: Pack, msg: string) {
  const cut = capNames(p.looks);
  S.pack = p;
  S.sel = 0;
  save(); renderAll();
  const probs = validateCurPack(p);
  toast((probs.length ? `${msg}. ${probs.length} problem(s) to fix before export.` : `${msg}.`) + capNote(cut), probs.length || cut ? 'err' : 'ok');
}

function shareLook(l: Look) {
  let code: string;
  try { code = encodeLookCode(l); } catch (e) { toast((e as Error).message, 'err'); return; }
  const link = `${shareBase()}#${code}`;
  const grouped = encodeLookCode(l, true);
  modal(`Share "${l.name}"`, h('div', { class: 'share' },
    h('p', {}, 'Anyone can paste this code into the Caduceus Control Panel (Paste code) to get this look.'),
    h('div', { class: 'code-box' }, h('code', {}, grouped), h('button', { onclick: () => copy(code, 'Code copied') }, 'Copy code')),
    h('div', { class: 'code-box link' }, h('input', { type: 'text', readonly: true, value: link, onfocus: (e: Event) => (e.target as HTMLInputElement).select() }),
      h('button', { onclick: () => copy(link, 'Link copied') }, 'Copy link')),
    h('p', { class: 'help' }, `${code.length} characters. Carries the card values (incl. tone), name, Art Effect and mono filter; notes stay out (use a pack link for those). Dashes and case don't matter when pasting.`),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'RapidRAW preset'), h('p', { class: 'help' }, 'This look as a .rrpreset for RapidRAW (Presets › Import), for ORF files or raws from any camera. An approximation of the camera look.')),
      h('button', { onclick: () => { const i = S.pack.looks.indexOf(l); if (i >= 0) downloadRr(i); } }, 'Download'))));
}

async function sharePack() {
  const code = await encodePackCode(S.pack);
  const link = `${shareBase()}#${code}`;
  modal('Share this pack', h('div', { class: 'share' },
    h('p', {}, `A link to the whole pack (${S.pack.looks.length} looks, notes and starter slots). Opening it loads the pack in the editor. The pack is inside the link itself: nothing is stored on the server.`),
    h('div', { class: 'code-box link' }, h('input', { type: 'text', readonly: true, value: link, onfocus: (e: Event) => (e.target as HTMLInputElement).select() }),
      h('button', { onclick: () => copy(link, 'Link copied') }, 'Copy link')),
    h('p', { class: 'help' }, `${link.length} characters. For a single look, use the Share button next to its name: much shorter.`)));
}

function pasteDialog() {
  const ta = h('textarea', { rows: 3, placeholder: 'Paste a look code (e.g. 1K7G-…) or a pack link', spellcheck: 'false' });
  const msg = h('p', { class: 'help' });
  const go = h('button', { class: 'primary' }, 'Import');
  const dlg = modal('Paste a code', h('div', {}, ta, msg), [go]);
  go.addEventListener('click', async () => {
    const r = await importCode(ta.value);
    if (r) dlg.close(); else msg.className = 'help err';
  });
  ta.addEventListener('input', () => { msg.textContent = ''; });
  importCodeMsg = (m) => (msg.textContent = m);
  ta.focus();
}
let importCodeMsg: (m: string) => void = (m) => toast(m, 'err');

async function importCode(text: string, fromLink = false): Promise<boolean> {
  const t = text.trim();
  if (!t) return false;
  try {
    if (isOm3Code(t)) {
      const v = await decodeOm3Code(t);
      if (/(^|#)\s*ob1_/.test(t)) {
        const { pack: p, notes } = om3LinkBank(v);
        if (!confirm(`Open the shared OM-3 looks "${p.name}" (${p.looks.length} looks)? They replace your current pack.`)) return false;
        replacePack(p, `Opened "${p.name}"${notes.length ? `. Not in the shared look format: ${notes.join('; ')}` : ''}`);
        return true;
      }
      const { look: l, changed } = om3LinkLook(v);
      if (S.pack.looks.length >= maxLooks()) { fullDialog(l); return true; }
      l.name = uniqueName(l.name);
      addLook(l);
      toast(`Added "${l.name}"${changed.length ? ` (${changed.join(', ')})` : ''}`);
      return true;
    }
    if (isPackCode(t)) {
      const p = await decodePackCode(t);
      if (fromLink) return confirmPack(p);
      if (!confirm(`Open the shared pack "${p.name}" (${p.looks.length} looks)? It replaces your current pack.`)) return false;
      replacePack(p, `Opened "${p.name}"`);
      return true;
    }
    const l = decodeLookCode(t);
    if (S.pack.looks.length >= maxLooks()) { fullDialog(l); return true; }
    l.name = uniqueName(l.name);
    addLook(l);
    toast(`Added "${l.name}"`);
    return true;
  } catch (e) {
    importCodeMsg((e as Error).message);
    return false;
  }
}

/** A shared look arrives while the pack is full: replace one, or start a new pack with it. */
function fullDialog(l: Look) {
  const sel = h('select', { 'aria-label': 'Look to replace' }, ...S.pack.looks.map((o, i) => h('option', { value: i, selected: i === S.sel }, `${i + 1}. ${o.name}`)));
  const rep = h('button', { class: 'primary' }, 'Replace');
  const fresh = h('button', {}, 'New pack with just this look');
  const dlg = modal(`Add "${l.name}"`, h('div', {},
    h('p', {}, `Your pack is full (${maxLooks()} looks, the camera's limit). Replace one of them with "${l.name}", or start a new pack.`),
    h('label', { class: 'field' }, h('span', { class: 'lbl' }, 'Replace'), sel)), [fresh, rep]);
  rep.addEventListener('click', () => {
    const i = Number(sel.value);
    const old = S.pack.looks[i].name;
    S.pack.looks[i] = { ...S.pack.looks[i], name: '' };   // so the incoming name may reuse the replaced one
    l.name = uniqueName(l.name);
    S.pack.looks[i] = l;
    S.sel = i;
    save(); renderAll(); dlg.close();
    toast(`Replaced "${old}" with "${l.name}"`);
  });
  fresh.addEventListener('click', () => {
    capNames([l]);
    S.pack = { schema: PACK_SCHEMA, name: 'My pack', looks: [l], slots: {} };
    S.sel = 0;
    save(); renderAll(); dlg.close();
    toast(`New pack with "${l.name}"`);
  });
}

function confirmPack(p: Pack): boolean {
  const yes = h('button', { class: 'primary' }, 'Open pack');
  const keep = h('button', {}, 'Keep my pack');
  const dlg = modal('Open shared pack?', h('div', {},
    h('p', {}, `"${p.name}": ${p.looks.length} looks (${p.looks.slice(0, 6).map((l) => l.name).join(', ')}${p.looks.length > 6 ? ', …' : ''}).`),
    h('p', { class: 'help' }, 'Opening it replaces the pack you are editing. Export yours first if you want to keep it.')), [keep, yes]);
  yes.addEventListener('click', () => { replacePack(p, `Opened "${p.name}"`); dlg.close(); });
  keep.addEventListener('click', () => dlg.close());
  return true;
}

const PENF_GH = 'https://github.com/Jezzman12/caduceus-penf';
const GH = 'https://github.com/cakelesscoder/caduceus-ep7';
function penfInstallDialog() {
  const code = (t: string) => h('code', {}, t);
  const step = (title: string, ...body: (Node | string | null)[]) => h('li', { class: 'step' }, h('b', {}, title), h('div', { class: 'step-body' }, ...body));
  const exportBtn = h('button', { class: 'primary', onclick: () => { dlg.close(); exportDialog(); } }, 'Open Export');
  const body = h('div', { class: 'install' },
    h('p', { class: 'warn' }, h('b', {}, 'Unofficial, experimental firmware. '), 'Never flash firmware from another camera body. Updating ', code('PENFMOD/LOOKS.BIN'), ' on the SD card does not require re-flashing firmware and is completely safe.'),
    h('ol', { class: 'steps' },
      step('Firmware requirement',
        h('p', {}, 'Olympus ', h('b', {}, 'PEN-F'), ' running Caduceus PEN-F ', h('b', {}, 'v0.6.1-dof'), ' (or newer, based on stock 3.1 build 3101) with PFCR v1 support.')),
      step('Edit or create your film simulations',
        h('p', {}, 'Customize up to ', h('b', {}, '29 Colour'), ' looks (CRT Hue 1–29) and ', h('b', {}, '10 Monochrome'), ' looks (Vivid −4, Hue 1–10). You can also open your existing ', code('PENFMOD/LOOKS.BIN'), ' using ', h('b', {}, 'Open…'), ' or test on your own photo.')),
      step('Export PENFMOD/LOOKS.BIN',
        h('p', {}, 'Click ', h('b', {}, 'Export'), ' › ', code('LOOKS.BIN'), ' › Download (or download the Card folder ', code('.zip'), ').'),
        exportBtn),
      step('Copy to SD card (no re-flash needed)',
        h('p', {}, 'Copy ', code('LOOKS.BIN'), ' into ', code('PENFMOD/'), ' at the root of your camera SD card, replacing the old file. Keep the exact name ', code('PENFMOD/LOOKS.BIN'), ' (never place it in ', code('DCOLYMP/'), ').')),
      step('Shoot in Color Creator (CRT)',
        h('p', {}, 'Turn the front Creative Dial to ', h('b', {}, 'CRT'), ':'),
        h('ul', {},
          h('li', {}, h('b', {}, 'Hue 0:'), ' Stock Color Creator pass-through.'),
          h('li', {}, h('b', {}, 'Hue 1–29 (Vivid ≠ −4):'), ' Your 29 Colour film simulations (', code('01:Name'), ' … ', code('29:Name'), ').'),
          h('li', {}, h('b', {}, 'Vivid −4, Hue 1–10:'), ' Your 10 B&W film simulations (', code('B1:Name'), ' … ', code('B0:Name'), ').')))));
  const dlg = modal('Install on Olympus PEN-F', body, [
    h('a', { class: 'btn', href: PENF_GH, target: '_blank', rel: 'noopener' }, 'Caduceus PEN-F on GitHub'),
  ]);
}
function installDialog() {
  const link = (href: string, text: string) => h('a', { href, target: '_blank', rel: 'noopener' }, text);
  const code = (t: string) => h('code', {}, t);
  const step = (title: string, ...body: (Node | string | null)[]) => h('li', { class: 'step' }, h('b', {}, title), h('div', { class: 'step-body' }, ...body));
  const exportBtn = h('button', { onclick: () => { dlg.close(); exportDialog(); } }, 'Open Export');
  const body = h('div', { class: 'install' },
    h('p', { class: 'warn' }, h('b', {}, 'Unofficial, experimental firmware. '), 'Flashing can brick your camera; you do this at your own risk. Without the EP7MOD folder the camera is almost stock, and the restore file returns it fully to stock.'),
    h('ol', { class: 'steps' },
      step('Check your camera',
        h('p', {}, 'Olympus PEN ', h('b', {}, 'E-P7'), ' on firmware ', h('b', {}, '1.1'), ' (Setup › Firmware), a charged battery and an SD card formatted in the camera.')),
      step('Get Python 3.10+ (once)',
        h('p', {}, 'Windows / macOS: ', link('https://www.python.org/downloads/', 'python.org/downloads'), '. Windows: tick ', h('b', {}, 'Add python.exe to PATH'), '. macOS: afterwards run ', code('Install Certificates.command'), ' in the Python folder. Linux: usually already installed.')),
      step('Download Caduceus',
        h('p', {}, 'Open the ', link(`${GH}/releases/latest`, 'latest release'), ', download ', h('b', {}, 'Source code (zip)'), ' and unzip it. There is no firmware file to download: OM\'s licence means you build it yourself in the next step.')),
      step('Build (one double-click)',
        h('p', {}, 'In the unzipped folder, double-click the launcher for your system:'),
        h('ul', {},
          h('li', {}, 'Windows: ', code('Build Caduceus (Windows).bat')),
          h('li', {}, 'macOS: ', code('Build Caduceus (Mac).command'), ' (first time: right-click › Open, then Open)'),
          h('li', {}, 'Linux: ', code('build-caduceus-linux.sh'))),
        h('p', {}, 'It downloads OM\'s official 1.1 firmware, builds Caduceus, checks every file and offers to copy it to your camera card. Otherwise copy ', code('DCOLYMP'), ' and ', code('EP7MOD'), ' to the root of the card. Keep ', code('restore/'), ' on your computer.')),
      step('Your looks: LOOKS.BIN (optional)',
        h('p', {}, h('b', {}, 'Nothing to do if you\'re happy with the built-in looks.'), ' The ', code('EP7MOD/LOOKS.BIN'), ' that step 4 puts on the card already holds all 32 built-in looks (Velvia, Portra 400, CineStill 800T, Acros…).'),
        h('p', {}, 'To use your own versions instead:'),
        h('ol', { class: 'substeps' },
          h('li', {}, 'Tweak looks here in the Control Panel, or add new ones (the preview shows the effect).'),
          h('li', {}, 'Press ', h('b', {}, 'Export'), ' › ', code('LOOKS.BIN'), ' › Download.'),
          h('li', {}, 'Copy it to ', code('EP7MOD/'), ' on the card, replacing the old ', code('LOOKS.BIN'), '. Keep the name exactly ', code('LOOKS.BIN'), '.'),
          h('li', {}, 'Put the card back and half-press once: your looks are on the Film page.')),
        h('p', {}, 'No re-flash needed: swap ', code('LOOKS.BIN'), ' any time. Your saved slot choices (', code('BUNDLES.BIN'), ') stay as they are.'),
        exportBtn),
      step('Flash',
        h('p', {}, 'Put the card in the camera, hold ', h('b', {}, 'OK'), ' and switch on. Wait for the update to finish (blinking LED) and don\'t switch off meanwhile. Setup › Firmware then shows Caduceus.')),
      step('Shoot',
        h('p', {}, 'Half-press once so the looks load. Picture Mode › a Colour Profile › colour wheel, press ', h('b', {}, 'INFO'), ' until ', code('Film: <name>'), ', and turn the dial to pick a look.')))
  );
  const dlg = modal('Install the firmware', body, [
    h('a', { class: 'btn', href: `${GH}/blob/main/docs/INSTALL.md`, target: '_blank', rel: 'noopener' }, 'Full guide on GitHub'),
    h('a', { class: 'btn primary', href: `${GH}/releases/latest`, target: '_blank', rel: 'noopener' }, 'Latest release'),
  ]);
}

const STORE_FW = 'caduceus.firmware';
const STORE_CAM = 'caduceus.penf.camera';
let CAM: Cam = 'penf';
const cam = () => CAMERAS[CAM];
/** The camera chip: "Camera: " is dropped on narrow screens. */
const fwChip = () => { const [a, b] = fwLabel().split(': '); return [h('span', { class: 'cam-pre' }, `${a}: `), b]; };
function fwLabel() {
  if (CAM === 'penf') return 'Camera: PEN-F, v0.6.1+';
  return CAM === 'om3' ? 'Camera: OM-3' : `Camera: E-P7, v0.${firmware()}${firmware() === FW_LATEST ? '+' : ''}`;
}
function saveSetup(cam: Cam, fw?: Fw) {
  CAM = cam;
  if (fw) setFirmware(fw);
  try {
    localStorage.setItem(STORE_CAM, cam);
    if (fw) localStorage.setItem(STORE_FW, String(fw));
  } catch { /* private mode */ }
  const b = document.querySelector('#fw-btn');
  if (b) b.replaceChildren(...fwChip());
  renderAll();
}
function setupDialog(first = false) {
  const row = (label: string, help: string) => h('div', { class: 'ex-row' },
    h('div', {}, h('b', {}, label), h('p', { class: 'help' }, help)),
    h('button', { class: 'primary', onclick: () => { saveSetup('penf'); dlg.close(); } }, 'Active'));
  const body = h('div', { class: 'export' },
    h('p', {}, 'LookPenF is built specifically for the Olympus PEN-F Caduceus firmware mod (PFCR v1).'),
    h('h3', {}, 'Olympus PEN-F'),
    row('Caduceus PEN-F v0.6.1+ (PFCR v1)', 'Exports PENFMOD/LOOKS.BIN with up to 29 colour looks (CRT Hue 1–29) and 10 B&W looks (Vivid −4, Hue 1–10). Includes ±7 HSL, WB shift, base curve, 3×3 matrix, B&W channel mixer, split toning, per-look grain, and glow/halation/clarity.'));
  const dlg = modal(first ? 'Welcome to LookPenF' : 'Your camera', body);
}
function loadSetup() {
  CAM = 'penf';
  $('#fw-btn').replaceChildren(...fwChip());
}
function aboutDialog() {
  const link = (href: string, text: string) => h('a', { href, target: '_blank', rel: 'noopener' }, text);
  const row = (name: string, desc: string, repo: string) => h('div', { class: 'ex-row' },
    h('div', {}, h('b', {}, name), h('p', { class: 'help' }, desc)),
    link(repo, 'Open repo'));
  modal('About LookPenF — Caduceus for Pen F', h('div', { class: 'export' },
    h('p', {}, 'LookPenF is the web film-simulation editor for Caduceus on the Olympus PEN-F (firmware 3.1 / build 3101). This project is an unofficial community port to the Olympus PEN-F, inspired by and built upon the work of the Olympus / OM SYSTEM modding community below. Not affiliated with OM Digital Solutions.'),
    h('h3', {}, 'This Port (Olympus PEN-F)'),
    row('Caduceus for Olympus PEN-F (PFCR v1)', 'By Jezzman12. Firmware port, 39-look CRT engine, Focus Distance / DoF HUD, and LookPenF editor.', PENF_GH),
    h('h3', {}, 'Inspiration & Upstream Projects'),
    row('Caduceus for Olympus PEN E-P7', 'By cakelesscoder (Apache-2.0). Upstream Caduceus architecture, 29 colour film recipes, one-click builder, and the Control Panel web app adapted into LookPenF.', GH),
    row('Caduceus for OM SYSTEM OM-3', 'By androidfanman (Apache-2.0). Split-toning math, hardware film grain model, and before/after preview divider.', OM3_REPO),
    row('Olympus E-M5 Mark II Firmware Mod', 'By yogihybo. Inspiration and reference for porting the Focus Distance Bar & Depth of Field (DoF) HUD, bottom CRT film label layout, and 10 B&W film lineup to the PEN-F.', 'https://github.com/yogihybo/Olympus-EM5ii-Firmware'),
    row('oly_fw_analysis (PEN-F 3101 Research)', 'By fishcu. Foundational Olympus PEN-F firmware research, container format tools, and MN103 emulator harness.', 'https://github.com/fishcu/oly_fw_analysis'),
    h('p', { class: 'help' }, 'Also inspired by ', link('https://www.reddit.com/user/fischgurke/', 'u/fischgurke'), '\'s original PEN-F HSL firmware mod, and Olympus container documentation by Altsoph & mx3. Never flash one camera body\'s firmware on another.'),
    h('h3', {}, 'Licence'),
    h('p', { class: 'help' }, 'Licensed under the Apache License 2.0. All LookPenF processing runs locally in your browser; nothing is uploaded.')));
}
function om3InstallDialog() {
  modal('Install Caduceus for OM-3', h('div', { class: 'export' },
    h('p', { class: 'warn' }, h('b', {}, 'Unofficial, experimental firmware. '), 'Flashing can brick your camera; you do this at your own risk. Never use E-P7 firmware on an OM-3.'),
    h('p', {}, 'The OM-3 firmware is its own community project by androidfanman, in the Caduceus family. Follow its guide to install it, then export your looks here with the camera set to OM-3.')),
  [h('a', { class: 'btn', href: `${OM3_REPO}/blob/main/docs/INSTALL.md`, target: '_blank', rel: 'noopener' }, 'Install guide'),
    h('a', { class: 'btn primary', href: `${OM3_REPO}/releases/latest`, target: '_blank', rel: 'noopener' }, 'Latest release')]);
}
function om3Body(): HTMLElement {
  const r = packToBank(S.pack, om3Fw()), probs = validateBank(r.bank);
  const fname = (S.pack.name || 'pack').replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'pack';
  const adjusted = r.placed.filter((p) => p.changed.length || p.dropped.length);
  const notes = [
    r.extra.length ? `Left out (only 20 fit; drag looks in the list to choose): ${r.extra.join(', ')}.` : '',
    r.mono ? `${r.mono} monochrome look(s) left out: the OM-3 editor is COLOR only.` : '',
    r.lens && om3Fw() < 21 ? `${r.lens} look(s) keep the lens correction: that choice needs v0.21 or later.` : '',
  ].filter(Boolean);
  const files = async () => [
    { name: 'OM3MOD/LOOKS.BIN', data: profilesBin(r.bank, om3Fw()) },
    { name: 'OM3MOD/NAMES.BIN', data: await namesBin(r.bank) as Uint8Array },
  ];
  const busy = (b: HTMLButtonElement, f: () => Promise<void>) => { b.disabled = true; f().catch((e) => toast((e as Error).message, 'err')).finally(() => { b.disabled = probs.length > 0; }); };
  const zip: HTMLButtonElement = h('button', { class: 'primary', disabled: probs.length > 0, onclick: () => busy(zip, async () => {
    const pack = { name: `${fname}.caduceus.json`, data: new TextEncoder().encode(JSON.stringify({ ...exportable(S.pack), schema: PACK_SCHEMA }, null, 1) + '\n') };
    download(`${fname}-om3-card.zip`, makeZip([...await files(), pack]), 'application/zip');
  }) }, 'Download');
  const names: HTMLButtonElement = h('button', { disabled: probs.length > 0, onclick: () => busy(names, async () => download('NAMES.BIN', (await files())[1].data)) }, 'NAMES.BIN');
  return h('div', { class: 'export' },
    probs.length
      ? h('div', { class: 'problems-box' }, h('b', {}, `${probs.length} problem(s) to fix first:`), h('ul', { class: 'problems' }, ...probs.slice(0, 12).map((p) => h('li', {}, p.message))))
      : h('p', { class: 'ok' }, `✓ ${r.placed.length} looks pass the OM-3's checks.`),
    h('label', { class: 'field' }, h('span', { class: 'lbl' }, 'Caduceus for OM-3 on the camera'),
      h('select', { onchange: (e: Event) => { const sel = e.target as HTMLSelectElement; setOm3Fw(Number(sel.value) as Om3Fw); sel.closest('dialog')?.close(); exportDialog(); } },
        ...OM3_FWS.map(([f, label]) => h('option', { value: String(f), selected: f === om3Fw() }, label))),
      h('span', { class: 'help' }, 'Older firmware refuses newer settings, so they are left out for it.')),
    h('p', { class: 'warn' }, 'Up to v0.28 this replaces the looks on the card, including ones made on the camera: to keep those, Open… the card\'s LOOKS.BIN first. From v0.29 the camera keeps its films and changes in its own memory and takes a LOOKS.BIN only when it never had that set of films.'),
    ...Array.from({ length: COLORS }, (_, k) => h('p', { class: 'help' }, h('b', {}, `COLOR ${k + 1}: `),
      Array.from({ length: PER }, (_, v) => r.bank[k][v]?.name ?? 'Empty').join(' · '))),
    ...notes.map((n) => h('p', { class: 'help' }, n)),
    adjusted.length ? h('details', {}, h('summary', {}, `${adjusted.length} look(s) adjusted to fit the OM-3`),
      h('ul', { class: 'problems' }, ...adjusted.map((p) => h('li', {}, `${p.name}: ${[...p.changed.map((c) => `${c} limited or changed`), ...p.dropped.map((d) => `${d} left out`)].join(', ')}`)))) : null,
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Card folder (.zip)'), h('p', { class: 'help' }, 'OM3MOD/LOOKS.BIN, OM3MOD/NAMES.BIN and the pack file. Unzip at the card root (never into DCOLYMP/). Up to v0.28, keep the GUIDES.BIN and LABELS.BIN from your OM-3 release (v0.29 has them built in).')),
      zip),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Single files'), h('p', { class: 'help' }, 'Both go in OM3MOD/. NAMES.BIN holds the names the camera shows on the Film page.')),
      h('div', { class: 'ex-btns' },
        h('button', { disabled: probs.length > 0, onclick: () => download('LOOKS.BIN', profilesBin(r.bank, om3Fw())) }, 'LOOKS.BIN'),
        names)));
}

function penfBody(): HTMLElement {
  const code = (t: string) => h('code', {}, t);
  const probs = validatePenfPack(S.pack);
  const counts = penfCounts(S.pack);
  const fname = (S.pack.name || 'penf-pack').replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'penf-pack';
  const colors = S.pack.looks.filter((l) => l.kind !== 'mono');
  const bws = S.pack.looks.filter((l) => l.kind === 'mono');
  const totalRecs = bws.length > 0 ? PENF_MAX_COLOR + bws.length : colors.length;
  const fileBytes = 64 + totalRecs * 112;
  const looksBin = (): Uint8Array | null => {
    try { return encodePenfPfcr(S.pack); } catch (e) { toast(e instanceof PackError ? 'Fix the problems listed first' : (e as Error).message, 'err'); return null; }
  };
  const packJson = () => JSON.stringify({ ...exportable(S.pack), schema: PACK_SCHEMA }, null, 1) + '\n';

  return h('div', { class: 'export' },
    h('div', { class: 'ex-intro' },
      h('p', {}, 'The Olympus PEN-F reads a single file from ', code('PENFMOD/LOOKS.BIN'), ' on the SD card (PFCR v1 format, up to 29 colour + 10 monochrome looks):'),
      h('ul', {},
        h('li', {}, h('b', {}, 'CRT Hue 1–29 (Vivid ≠ −4): '), `${counts.color} colour film simulation${counts.color === 1 ? '' : 's'}.`),
        h('li', {}, h('b', {}, 'CRT Vivid −4, Hue 1–10: '), `${counts.bw} monochrome film simulation${counts.bw === 1 ? '' : 's'}.`)),
      h('p', { class: 'help' }, 'Hue 0 stays stock Color Creator pass-through. Replacing ', code('PENFMOD/LOOKS.BIN'), ' never requires re-flashing firmware.')),
    probs.length
      ? h('div', { class: 'problems-box' }, h('b', {}, `${probs.length} problem(s) block LOOKS.BIN:`),
        h('ul', { class: 'problems' }, ...probs.slice(0, 12).map((p) => h('li', {}, fmtProblem(p)))))
      : h('p', { class: 'ok' }, `✓ ${counts.color} colour + ${counts.bw} B&W looks pass PEN-F PFCR v1 checks (${fileBytes.toLocaleString()} bytes, CRC-32 verified).`),
    h('details', {}, h('summary', {}, `CRT Dial map (${counts.color} Colour + ${counts.bw} B&W)`),
      ...(colors.length ? [h('p', { class: 'help' }, h('b', {}, 'Colour (Hue 1–29): '),
        colors.map((l, i) => `${String(i + 1).padStart(2, '0')}:${l.name}`).join(' · '))] : []),
      ...(bws.length ? [h('p', { class: 'help' }, h('b', {}, 'B&W (Vivid −4, Hue 1–10): '),
        bws.map((l, j) => `${j === 9 ? 'B0' : `B${j + 1}`}:${l.name}`).join(' · '))] : [])),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'LOOKS.BIN (PFCR v1)'), h('p', { class: 'help' }, 'Copy directly to PENFMOD/LOOKS.BIN on your SD card. Power on in CRT mode and rotate the dial.')),
      h('button', { class: 'primary', disabled: probs.length > 0, onclick: () => { const b = looksBin(); if (b) download('LOOKS.BIN', b); } }, 'Download')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Card folder (.zip)'), h('p', { class: 'help' }, 'Includes PENFMOD/LOOKS.BIN and your pack backup (.caduceus.json). Unzip at the SD card root (never into DCOLYMP/).')),
      h('button', {
        disabled: probs.length > 0,
        onclick: () => {
          const b = looksBin();
          if (!b) return;
          download(`${fname}-penf-card.zip`, makeZip([
            { name: 'PENFMOD/LOOKS.BIN', data: b },
            { name: `${fname}.caduceus.json`, data: new TextEncoder().encode(packJson()) },
          ]), 'application/zip');
        },
      }, 'Download .zip')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Pack file (.json)'), h('p', { class: 'help' }, 'Editable pack backup including notes. Open it here later or share it with other PEN-F users.')),
      h('button', { onclick: () => download(`${fname}.caduceus.json`, packJson(), 'application/json') }, 'Download')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'RapidRAW presets (.rrpreset)'), h('p', { class: 'help' }, 'Approximate ORF raw presets for RapidRAW (Presets › Import).')),
      h('div', { class: 'ex-btns' },
        h('button', { disabled: !cur(), onclick: () => { if (cur()) downloadRr(S.sel); } }, 'This look'),
        h('button', { disabled: !S.pack.looks.length, onclick: () => download(`${fname}-rapidraw.zip`, makeZip(rrFiles()), 'application/zip') }, `All ${S.pack.looks.length} (.zip)`))),
    h('p', { class: 'help' }, 'Place PENFMOD/ at the root of your SD card (never inside DCOLYMP/). You can also Open… any existing PENFMOD/LOOKS.BIN in this editor to tweak it.'));
}

const STORE_TARGET = 'caduceus.target';
// The camera is chosen in setupDialog; this older per-export selector stays off.
const SHOW_CAMERA_SELECTOR = false;
function exportDialog() {
  if (!SHOW_CAMERA_SELECTOR) {
    if (CAM === 'penf') { modal('Export for Olympus PEN-F', penfBody()); return; }
    modal(CAM === 'om3' ? 'Export for the OM-3' : 'Export', CAM === 'om3' ? om3Body() : h('div', { class: 'export' }, ep7Body()));
    return;
  }
  let target = targetById((() => { try { return localStorage.getItem(STORE_TARGET); } catch { return null; } })());
  const sel = h('select', {
    'aria-label': 'Camera',
    onchange: () => {
      target = targetById(sel.value);
      try { localStorage.setItem(STORE_TARGET, target.id); } catch { /* private mode */ }
      paint();
    },
  }, ...TARGETS.map((t) => h('option', { value: t.id, disabled: t.status !== 'ready', selected: t.id === target.id },
    t.status === 'ready' ? t.label : `${t.label} (coming soon)`)));
  const soonLinks = h('p', { class: 'help' }, 'Coming soon: ', ...TARGETS.filter((t) => t.status === 'soon').flatMap((t, i) =>
    [i ? ' · ' : '', h('a', { href: t.doc, target: '_blank', rel: 'noopener' }, t.label)]));
  const note = h('p', { class: 'help' });
  const content = h('div', {});
  const paint = () => {
    note.textContent = target.note;
    content.replaceChildren(target.id === 'recipe-card' ? recipeBody() : ep7Body());
  };
  const body = h('div', { class: 'export' },
    h('label', { class: 'field' }, h('span', { class: 'lbl' }, 'Camera'), sel, note), soonLinks, content);
  paint();
  modal('Export', body);
}

function recipeBody(): HTMLElement {
  const fname = (S.pack.name || 'pack').replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'pack';
  const l = cur();
  const files = () => targetById('recipe-card').export(S.pack);
  return h('div', {},
    l ? h('pre', { class: 'recipe-card' }, recipeCard(l)) : null,
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'This look (.md)'), h('p', { class: 'help' }, `The card above: "${l?.name ?? ''}".`)),
      h('button', { class: 'primary', disabled: !l, onclick: () => { if (l) { const f = files()[S.sel]; download(f.name, f.data, 'text/markdown'); } } }, 'Download')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'All looks (.zip)'), h('p', { class: 'help' }, `${S.pack.looks.length} cards, one Markdown file per look.`)),
      h('button', {
        disabled: !S.pack.looks.length,
        onclick: () => download(`${fname}-recipes.zip`, makeZip(files().map((f) => ({ name: f.name, data: typeof f.data === 'string' ? new TextEncoder().encode(f.data) : f.data }))), 'application/zip'),
      }, 'Download')));
}

const rrName = (n: string) => n.replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '') || 'look';
const downloadRr = (i: number) => download(`${rrName(S.pack.looks[i].name)}.rrpreset`, rrpreset(S.pack, i), 'application/json');
const rrFiles = () => S.pack.looks.map((l, i) => ({ name: `${String(i + 1).padStart(2, '0')}-${rrName(l.name)}.rrpreset`, data: new TextEncoder().encode(rrpreset(S.pack, i)) }));
function ep7Body(): HTMLElement {
  const code = (t: string) => h('code', {}, t);
  const probs = validatePack({ ...S.pack, slots: {} });
  const slotLine = (s: SlotName) => {
    const k = S.pack.slots[s], name = k === undefined ? 'stock' : `${k + 1}. ${S.pack.looks[k]?.name ?? '?'}`;
    const prof = s.startsWith('COLOR') ? PROFILE_COLS().map(([t, o, key, df]) => `${t} ${o.find(([v]) => v === (profileOf(S.pack, s)[key] ?? df))?.[1] ?? '?'}`).join(' · ') : '';
    return h('li', {}, h('b', {}, s), ` ${name}`, prof ? h('span', { class: 'help' }, ` — ${prof}`) : null);
  };
  const fname = (S.pack.name || 'pack').replace(/[^\w.-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'pack';
  const looksBin = () => {
    try { return targetById('ep7-caduceus').export(S.pack)[0].data as Uint8Array; } catch (e) { toast(e instanceof PackError ? 'Fix the problems listed first' : (e as Error).message, 'err'); return null; }
  };
  const bundlesBin = () => {
    try { return encodeBundlesBin(S.pack); } catch (e) { toast((e as Error).message, 'err'); return null; }
  };
  const packJson = () => JSON.stringify({ ...exportable(S.pack), schema: PACK_SCHEMA }, null, 1) + '\n';
  const slotProbs = validatePack(S.pack).filter((p) => p.field === 'slots');
  const filled = SLOT_NAMES.filter((s) => S.pack.slots[s] !== undefined).length;
  const zLooks = h('input', { type: 'checkbox', checked: true }) as HTMLInputElement;
  const zBundles = h('input', { type: 'checkbox' }) as HTMLInputElement;
  const zPack = h('input', { type: 'checkbox', checked: true }) as HTMLInputElement;
  const zipBtn = h('button', {
    onclick: () => {
      if (!zLooks.checked && !zBundles.checked) { toast('Tick LOOKS.BIN, BUNDLES.BIN or both', 'err'); return; }
      const files: { name: string; data: Uint8Array }[] = [];
      if (zLooks.checked) { const b = looksBin(); if (!b) return; files.push({ name: 'EP7MOD/LOOKS.BIN', data: b }); }
      if (zBundles.checked) { const b = bundlesBin(); if (!b) return; files.push({ name: 'EP7MOD/BUNDLES.BIN', data: b }); }
      if (zPack.checked) files.push({ name: `${fname}.caduceus.json`, data: new TextEncoder().encode(packJson()) });
      download(`${fname}-card.zip`, makeZip(files), 'application/zip');
    },
  }, 'Download .zip') as HTMLButtonElement;
  const syncZip = () => {
    zipBtn.disabled = (!zLooks.checked && !zBundles.checked) || (zLooks.checked && probs.length > 0) || (zBundles.checked && slotProbs.length > 0);
  };
  [zLooks, zBundles].forEach((c) => c.addEventListener('change', syncZip));
  syncZip();
  const body = h('div', { class: 'export' },
    h('div', { class: 'ex-intro' },
      h('p', {}, 'The camera reads two files from ', code('EP7MOD/'), ' on the card. You can export either one, or both:'),
      h('ul', {},
        h('li', {}, h('b', {}, 'LOOKS.BIN: your film library. '), 'The looks the Film page lists. Picking one there applies it to that profile. Replacing it is always safe: your slots and the edits you made on the camera stay as they are.'),
        h('li', {}, h('b', {}, 'BUNDLES.BIN: what is in your 8 slots. '), 'Which look each of COLOR1–4 and MONO1–4 holds, plus its edits and profile settings (Grain, NR, Sharp). The camera rewrites it as you edit, so replacing it ', h('b', {}, 'resets your slots'), ' to what you set here.')),
      h('p', { class: 'help' }, 'Just changed or added looks? Export LOOKS.BIN only. Setting up a card from scratch, or want your slots exactly as in this pack? Export both.')),
    probs.length
      ? h('div', { class: 'problems-box' }, h('b', {}, `${probs.length} problem(s) block LOOKS.BIN:`),
        h('ul', { class: 'problems' }, ...probs.slice(0, 12).map((p) => h('li', {}, fmtProblem(p)))))
      : h('p', { class: 'ok' }, `✓ ${S.pack.looks.length} looks pass the camera's LOOKS.BIN checks.`),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'LOOKS.BIN (film library)'), h('p', { class: 'help' }, 'Made for the firmware you chose (see the Firmware button). The firmware install already puts the built-in looks on the card: download this to use your own. Copy it to EP7MOD/ (replacing the one there) and half-press. No re-flash needed.')),
      h('button', { class: 'primary', disabled: probs.length > 0, onclick: () => { const b = looksBin(); if (b) download('LOOKS.BIN', b); } }, 'Download')),
    h('div', { class: 'ex-row ex-bundles' },
      h('div', {},
        h('b', {}, 'BUNDLES.BIN (slots)'),
        h('p', { class: 'help' }, `${filled} of 8 slots set in this pack; an empty slot gets the camera's stock rendering. Replacing the card's BUNDLES.BIN resets the slots and the edits you made on the camera.`),
        ...(slotProbs.length ? [h('ul', { class: 'problems' }, ...slotProbs.map((p) => h('li', {}, fmtProblem(p))))] : []),
        h('details', {}, h('summary', {}, 'What goes in each slot'),
          h('ul', { class: 'slot-sum' }, ...SLOT_NAMES.map(slotLine)),
          h('button', { onclick: (e: Event) => {
            (e.target as HTMLElement).closest('dialog')?.close();
            profilesOpen = true; renderList();
            document.querySelector('.slot-strip')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
          } }, 'Edit slots and profile settings'))),
      h('button', { disabled: slotProbs.length > 0, onclick: () => { const b = bundlesBin(); if (b) download('BUNDLES.BIN', b); } }, 'Download')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Card folder (.zip)'), h('p', { class: 'help' }, 'The files you tick, in an EP7MOD/ folder. Unzip at the card root.'),
        h('div', { class: 'ex-checks' },
          h('label', { class: 'check' }, zLooks, h('span', {}, 'LOOKS.BIN')),
          h('label', { class: 'check' }, zBundles, h('span', {}, 'BUNDLES.BIN (resets slots)')),
          h('label', { class: 'check' }, zPack, h('span', {}, 'Pack file')))),
      zipBtn),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'Pack file (.json)'), h('p', { class: 'help' }, 'Everything, including notes and advice. Open it here later or send it to someone. The camera doesn\'t read it.')),
      h('button', { onclick: () => download(`${fname}.caduceus.json`, packJson(), 'application/json') }, 'Download')),
    h('div', { class: 'ex-row' },
      h('div', {}, h('b', {}, 'RapidRAW presets (.rrpreset)'), h('p', { class: 'help' }, 'One look, or every look as its own preset in a zip, for ORF files or raws from any camera. Unzip, then in RapidRAW: Presets › Import and select the files. Approximate: RapidRAW starts from its own raw rendering, so expect the look\'s character, not an exact match to the camera JPEG.')),
      h('div', { class: 'ex-btns' },
        h('button', { disabled: !cur(), onclick: () => { if (cur()) downloadRr(S.sel); } }, 'This look'),
        h('button', { disabled: !S.pack.looks.length, onclick: () => download(`${fname}-rapidraw.zip`, makeZip(rrFiles()), 'application/zip') }, `All ${S.pack.looks.length} (.zip)`))),
    h('p', { class: 'help' }, 'Copy EP7MOD/ to the root of the card (never into DCOLYMP/). The camera checks every file and ignores one that fails.'));
  return body;
}
const fmtProblem = (p: Problem) => (p.look !== undefined ? `Look ${p.look + 1} (${S.pack.looks[p.look]?.name || 'no name'}): ` : '') + p.message;

// ---------------------------------------------------------------- start
async function handleHash() {
  const code = decodeURIComponent(location.hash.slice(1));
  if (!code) return;
  history.replaceState(null, '', location.pathname + location.search);
  importCodeMsg = (m) => toast(`Link: ${m}`, 'err');
  await importCode(code, true);
  importCodeMsg = (m) => toast(m, 'err');
}

shell();
renderAll();
loadSetup();
if (libNotice) toast(libNotice);
undoUi();
handleHash();
window.addEventListener('hashchange', handleHash);
