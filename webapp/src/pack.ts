// Pack model (schema "caduceus-pack/1") and its structural parsing. The value vocabulary is the one of the repo's
// library/bundle JSON (bundles/*.json, patches/bundles/build.py) so packs read naturally next to the Python tools.
import { SPLIT_MAX, type Split } from './split';
import type { RgbCurves } from './curves';

export const SECTORS = ['Yellow', 'Orange', 'Orange-red', 'Red', 'Magenta', 'Violet', 'Blue', 'Blue-cyan', 'Cyan',
  'Green-cyan', 'Green', 'Yellow-green'] as const;
// v0.22 firmware "natural grain" (camera Noise Filter). JSON name -> slot byte -> camera label:
//   off -> 0 "Global" (Noise Filter untouched), standard -> 6 "Off" (Standard), fine -> 1 "Fine" (Low), film -> 2 "Film" (Off).
// Older bytes 3..5 read as film. Index = share-code digit (v1/v2: off/fine/film = old 0/1/2; standard = digit 6, v5/v6).
export const GRAINS = ['off', 'fine', 'film', 'standard'] as const;
// 'high' (Caduceus for OM-3 v0.23: the camera's Noise Filter High) is a look value only, not in GRAINS (the E-P7 choices).
// The E-P7 has no High: its card files and look codes write it as standard (byte 6), the strongest E-P7 choice.
export const NR_HIGH = 'high' as const;
export const GRAIN_BYTE: Record<string, number> = { off: 0, fine: 1, film: 2, standard: 6, high: 6 };
export const GRAIN_LABEL: Record<string, string> = { off: 'Camera', standard: 'Standard', fine: 'Low', film: 'Off (most texture)', high: 'High' };   // "Noise reduction: …"
// Older names (packs / share codes made before v0.22), by their old byte: low -> fine, medium..extreme -> film.
// Except 'high': the shared format (OM-3 panel) now uses it for NR High, so it reads as that. Only v0.21-era packs used the
// old meaning, and the E-P7 ignores a look's NR since v0.27.
export const LEGACY_GRAINS = ['off', 'low', 'medium', 'high', 'heavy', 'extreme'] as const;
export const grainFromByte = (b: number): Grain => (b <= 0 ? 'off' : b === 1 ? 'fine' : b === 6 ? 'standard' : b > 6 ? 'off' : 'film');
export const grainFromName = (v: string): Grain | undefined =>
  (GRAINS as readonly string[]).includes(v) ? (v as Grain) : v === NR_HIGH ? NR_HIGH : v === 'med' ? 'film'
    : v === 'global' ? 'off'
    : (LEGACY_GRAINS as readonly string[]).includes(v) ? grainFromByte(LEGACY_GRAINS.indexOf(v as never)) : undefined;
// v0.27 per-COLOR-profile settings (the user's, never a look's): Grain (BUNDLES.BIN +50: 0 off, 1 low, 2 med, 3 high;
// camera Extras sector 1) and NR (+24, the Grain values above; camera Extras sector 9). A look's own grain field is NR,
// kept in the data for old share codes and files, but the v0.27 camera ignores it.
export const FILM_GRAINS = ['off', 'low', 'med', 'high'] as const;
export type FilmGrain = (typeof FILM_GRAINS)[number];
export const COLOR_SLOTS = ['COLOR1', 'COLOR2', 'COLOR3', 'COLOR4'] as const;
export type ColorSlot = (typeof COLOR_SLOTS)[number];
// v0.28 Sharp (+51) and v0.31h2 Halo (+52) are optional so older packs and share links stay the same; missing = Camera / Look.
export const SHARPS = ['camera', 'off'] as const;
export type Sharp = (typeof SHARPS)[number];
export const HALOS = ['look', 'off', 'low', 'med', 'high'] as const;   // slot byte +52 = index (0 = follow the look)
export type Halo = (typeof HALOS)[number];
// v0.36: halo_tint goes with a Low / Med / High override, as the camera's one Halo dial sets both (optional; older apps ignore it).
export const PROFILE_HALO_TINTS = ['red', 'amber'] as const;
export interface ProfileSettings { grain: FilmGrain; nr: Grain; sharp?: Sharp; halo?: Halo; halo_tint?: (typeof PROFILE_HALO_TINTS)[number] }
/** The profile Halo as one choice, like the camera dial: 'look', 'off', '<tint>-<stage>', or a bare stage (no tint: the look's colour). */
export function profileHalo(p: ProfileSettings): string {
  const st = p.halo ?? 'look';
  return st === 'look' || st === 'off' || !p.halo_tint ? st : `${p.halo_tint}-${st}`;
}
export function setProfileHalo(p: ProfileSettings, c: string): ProfileSettings {
  const [a, b] = c.split('-');
  const { halo_tint: _, ...rest } = p;
  if (b === undefined) return { ...rest, halo: a as Halo };
  return { ...rest, halo: b as Halo, halo_tint: a as (typeof PROFILE_HALO_TINTS)[number] };
}
export const defaultProfile = (): ProfileSettings => ({ grain: 'off', nr: 'off' });
export const EFFECTS = ['none', 'bloom', 'halation', 'clarity'] as const;
export const TINTS = ['neutral', 'red', 'amber', 'warm', 'cool'] as const;
// art_effect +46 (patches/bundles ART). 4/5 (white edge, frame) are legacy values the v0.15+ camera treats as Off.
export const ARTS = ['off', 'star_light', 'pin_hole', 'blur', 'white_edge', 'frame'] as const;
export const MONO_FILTERS = ['none', 'yellow', 'orange', 'red', 'green', 'blue'] as const;
export const SLOT_NAMES = ['COLOR1', 'COLOR2', 'COLOR3', 'COLOR4', 'MONO1', 'MONO2', 'MONO3', 'MONO4'] as const;
export const MAX_LOOKS = 32;
export const NAME_MAX = 12;
export const NOTE_MAX = 200;
export const PACK_SCHEMA = 'caduceus-pack/1';

export type Grain = (typeof GRAINS)[number] | typeof NR_HIGH;
export type EffectType = (typeof EFFECTS)[number];
export type Tint = (typeof TINTS)[number];
export type Art = (typeof ARTS)[number];
export type MonoFilter = (typeof MONO_FILTERS)[number];
export type SlotName = (typeof SLOT_NAMES)[number];

export interface Effect { type: Exclude<EffectType, 'none'>; strength: number; tint?: Tint }

/** A look's halation as the E-P7 (0.31h2) reads it: a halation effect (no tint = red), or a bloom with a tint; strength
 *  1-2 Low, 3-4 Med, 5 High. The halo shares the Glow strength: Low / Med / High set Glow 2 / 4 / 5. */
export type HaloStage = 'off' | 'low' | 'med' | 'high';
export const HALO_STAGES = ['off', 'low', 'med', 'high'] as const;
export const HALO_TINTS = ['red', 'amber', 'warm', 'cool'] as const;
export const HALO_STRENGTH = { low: 2, med: 4, high: 5 } as const;
export function lookHalo(l: { effect: Effect | null }): { stage: HaloStage; tint: (typeof HALO_TINTS)[number] } {
  const e = l.effect;
  const tint = e?.tint && e.tint !== 'neutral' ? e.tint : 'red';
  if (!e || e.type === 'clarity' || (e.type === 'bloom' && (!e.tint || e.tint === 'neutral')) || !(e.strength >= 1 && e.strength <= 5))
    return { stage: 'off', tint };
  return { stage: e.strength <= 2 ? 'low' : e.strength <= 4 ? 'med' : 'high', tint };
}
/** Set a look's halo. Off keeps the Glow (a plain bloom); Low / Med / High make it a tinted bloom (a clarity look loses its clarity). */
export function setLookHalo(l: { effect: Effect | null }, stage: HaloStage, tint: (typeof HALO_TINTS)[number]): void {
  if (stage === 'off') {
    if (l.effect && l.effect.type !== 'clarity') l.effect = { type: 'bloom', strength: l.effect.strength };
    return;
  }
  l.effect = { type: 'bloom', strength: HALO_STRENGTH[stage], tint };
}
/** The camera's one Halo row (E-P7 v0.36): Yellow High .. Off .. Red High. Yellow is the shared `amber` tint. A choice is
 *  `off` or `<tint>-<stage>`; a look with another tint (warm, cool: older packs) shows as its own choice until changed. */
export const HALO_CHOICES = ['amber-high', 'amber-med', 'amber-low', 'off', 'red-low', 'red-med', 'red-high'] as const;
export type HaloChoice = string;
const HALO_NAME: Record<string, string> = { red: 'Red', amber: 'Yellow', warm: 'Warm', cool: 'Cool' };
export function haloChoice(l: { effect: Effect | null }): HaloChoice {
  const h = lookHalo(l);
  return h.stage === 'off' ? 'off' : `${h.tint}-${h.stage}`;
}
export function haloLabel(c: HaloChoice): string {
  if (c === 'off') return 'Off';
  const [t, st] = c.split('-');
  return `${HALO_NAME[t] ?? t} ${st[0].toUpperCase()}${st.slice(1)}`;
}
/** Apply a choice: the same fields setLookHalo writes (bloom + strength 2 / 4 / 5 + tint), so no format change. */
export function setHaloChoice(l: { effect: Effect | null }, c: HaloChoice): void {
  if (c === 'off') { setLookHalo(l, 'off', 'red'); return; }
  const [t, st] = c.split('-') as [(typeof HALO_TINTS)[number], Exclude<HaloStage, 'off'>];
  if (!HALO_TINTS.includes(t) || !(st in HALO_STRENGTH)) throw new Error(`halo choice ${c}`);
  setLookHalo(l, st, t);
}
// v0.34 (docs/LOOK_FORMAT_V4.md): the base tone curve and a 3 x 3 colour matrix (linear RGB, after the camera's own matrix).
// Absent = the camera's own curve / identity. Matrix: [m01, m02, m10, m12, m20, m21] in 1/128, -64..64; each row's
// diagonal is 128 minus its two entries, so greys stay neutral.
export const CURVES = ['standard', 'auto', 'pale', 'light', 'pop', 'flat', 'log'] as const;
export type Curve = (typeof CURVES)[number];
export const CURVE_LABEL: Record<Curve, string> = {
  standard: 'Standard', auto: 'Gradation Auto', pale: 'Pale & Light', light: 'Light Tone', pop: 'Pop Art II', flat: 'Flat', log: 'Log',
};
export const MATRIX_MAX = 64;
export const MATRIX_KEYS = ['m01', 'm02', 'm10', 'm12', 'm20', 'm21'] as const;
export const matrixIsZero = (m?: number[]) => !m || m.every((v) => v === 0);
// Named colour mixes: the same names and numbers as the camera's Extras "Mix" item (E-P7 v0.34b, patches/look_hw_ui/build.py
// MIXES, docs/LOOK_FORMAT_V4.md). Starting values from a mock-up, not tuned looks. Strength s = 0..10 (0..100 %) scales
// each value: v * s / 10, rounded half away from zero, as the camera does.
export const NAMED_MIXES: { name: string; m: number[] }[] = [
  { name: 'Warm film', m: [6, -10, 4, -6, -8, 4] },
  { name: 'Cool separation', m: [-8, 4, -4, 6, 6, -8] },
  { name: 'Muted', m: [14, 10, 10, 8, 10, 12] },
  { name: 'Punchy', m: [-12, -6, -8, -6, -6, -10] },
];
export const mixRow = (m: number[], s: number) => m.map((v) => (v < 0 ? -1 : 1) * Math.floor((Math.abs(v) * s + 5) / 10));
/** The named mix and strength a matrix holds exactly, found in the camera's order (100 % down to 10 %); null = its own numbers. */
export function namedMix(matrix?: number[]): { name: string; pct: number } | null {
  if (matrixIsZero(matrix)) return null;
  for (let s = 10; s >= 1; s--)
    for (const x of NAMED_MIXES) if (mixRow(x.m, s).every((v, i) => v === matrix![i])) return { name: x.name, pct: 10 * s };
  return null;
}
export interface Advice {
  tone?: { highlights: number; shadows: number; midtones: number };
  contrast?: number;
  sharpness?: number;  // a real setting on the OM-3 (Sharp -5 Off..+2 from its v0.22), kept when a look is opened from there
  mono_filter?: { colour: MonoFilter; strength: number };
}
/** Per-look tone (LOOKS.BIN v0.19 tone block, colour looks only). H/S/M -7..7: the Film pick writes them to the profile's stock tone settings.
 *  Blacks/Whites -5..5: the two curve ends, placed into COLOR slots of BUNDLES.BIN (+47/+48). 0 = stock. */
export interface Tone { highlights: number; shadows: number; midtones: number; blacks: number; whites: number }
export const TONE_KEYS = ['highlights', 'shadows', 'midtones', 'blacks', 'whites'] as const;
export const TONE_HSM_MAX = 7, TONE_BW_MAX = 5;
export const toneLimit = (k: keyof Tone) => (k === 'blacks' || k === 'whites' ? TONE_BW_MAX : TONE_HSM_MAX);
export const zeroTone = (): Tone => ({ highlights: 0, shadows: 0, midtones: 0, blacks: 0, whites: 0 });
export const toneIsZero = (t: Tone) => TONE_KEYS.every((k) => t[k] === 0);

/** The shared `split` field: colour 0..11, whole-number strength -5..5 (minus = the opposite colour). The E-P7 card
 *  files pack it as signed nibbles; the OM-3 v0.28 meaning (0..5 in half steps, no minus) is translated in targets/om3.ts. */
export const lookSplitOk = (s: Split) => [s.sh_color, s.hl_color].every((c) => Number.isInteger(c) && c >= 0 && c < 12)
  && [s.sh, s.hl].every((v) => Number.isInteger(v) && Math.abs(v) <= SPLIT_MAX);
/** A parsed shared `split` field, or undefined when it is missing, off or malformed. */
export function parseLookSplit(v: unknown): Split | undefined {
  if (!v || typeof v !== 'object') return undefined;
  const o = v as Record<string, unknown>, n = (x: unknown) => (typeof x === 'number' ? x : NaN);
  const s = { sh_color: n(o.sh_color), sh: n(o.sh), hl_color: n(o.hl_color), hl: n(o.hl) };
  return lookSplitOk(s) && (s.sh || s.hl) ? s : undefined;
}

// Names the vendored ./om3.ts imports from here for its OM-3 card fields (above). Not shared look fields.
/** OM-3 v0.28 film WB: the camera's 13 WB modes in its own order (LOOKS.BIN +61 / +62 = the index; 0 Auto = none). */
export const WB_MODES = ['auto', 'sunny', 'shade', 'cloudy', 'incandescent', 'fluorescent', 'underwater', 'flash',
  'one_touch_1', 'one_touch_2', 'one_touch_3', 'one_touch_4', 'custom'] as const;
export type WbMode = (typeof WB_MODES)[number];
/** OM-3 Custom WB Kelvin: the camera's own range and step. */
export const KELVIN = { lo: 2000, hi: 14000, step: 100, dflt: 5400 } as const;
export interface FilmWb { mode: Exclude<WbMode, 'auto'>; kelvin?: number }
/** The OM-3 panel's one-look JSON format id (its op1_ links carry it; our parseLook ignores the field). */
export const LOOK_SCHEMA = 'caduceus-om3-look/1';
/** An OM-3 `film_wb` value, or undefined when missing, Auto or malformed (Kelvin kept to the camera's range and step). */
export function parseFilmWb(v: unknown): FilmWb | undefined {
  if (!isObj(v) || typeof v.mode !== 'string' || v.mode === 'auto' || !(WB_MODES as readonly string[]).includes(v.mode)) return undefined;
  const mode = v.mode as FilmWb['mode'];
  if (mode !== 'custom') return { mode };
  const k = Number(v.kelvin);
  return { mode, kelvin: Number.isFinite(k) ? Math.max(KELVIN.lo, Math.min(KELVIN.hi, Math.round(k / KELVIN.step) * KELVIN.step)) : KELVIN.dflt };
}

export interface Look {
  name: string;
  notes: string;
  kind: 'colour' | 'mono';
  hue: number[];       // 12, UI sector order, -7..7
  light: number[];     // 12, -7..7
  sat: number[];       // 12, -5..5 (advice: the camera's own per-profile saturation; stored for MONO colour slots)
  grain: Grain;
  wb: { a_b: number; g_m: number } | null;
  effect: Effect | null;
  vignette: number;    // -5..5 (stored only)
  lens_correction?: boolean;  // v0.25: true = a Film pick keeps the camera's lens vignette correction (default: off for the look)
  art_effect: Art;     // COLOR slots of BUNDLES.BIN only: LOOKS.BIN has no field for it
  tone: Tone;          // LOOKS.BIN tone block when non-zero (H/S/M/B/W); B/W also go into COLOR slots of BUNDLES.BIN
  advice: Advice;      // camera settings the look recommends (preview only; not in any card file)
  film_grain?: number; // OM-3 only: the look's Grain 1 Low, 2 Med, 3 High (absent = off). Not the E-P7's grain (a profile setting)
  curve?: Curve;       // v0.34: base curve (absent = the camera's own)
  matrix?: number[];   // v0.34: colour matrix off-diagonals m01 m02 m10 m12 m20 m21 in 1/128 (absent = identity)
  bw_rgb?: [number, number, number];   // PEN-F PFCR v1: B&W 3x3 RGB channel mixer weights in 1/128 (sum = 128)
  split?: Split;       // split toning: Shadows / Highlights colour 0..11 and whole-number strength -5..5, minus = the opposite colour (absent = off)
  // OM-3 card fields (Caduceus for OM-3 v0.28): set only on the OM-3 bank looks that the vendored ./om3.ts writes and
  // reads. Not part of the shared pack format: parseLook never sets them, and targets/om3.ts translates them to and from
  // the shared fields at the OM-3 boundary, so they never reach a pack, a share code or an E-P7 file.
  tone_balance?: number;   // OM-3 Tone Balance -5..5
  halation?: number;       // OM-3 Halation 1..5 (ours is the `effect` halo)
  film_wb?: FilmWb;        // OM-3 WB mode per film
  // Caduceus for OM-3 v0.30 / v0.40 (resync at their v0.40.2), the same way: only on OM-3 bank looks, never in a pack.
  rgb?: RgbCurves;         // OM-3 v0.30 RGB curves: R / G / B, 5 points each, -7..7 (their CURVES.BIN, not LOOKS.BIN)
  mix?: number[];          // OM-3 v0.30 Color Mix: hue, strength for R, G, B, -7..7 (their CURVES.BIN)
  border?: number;         // OM-3 v0.40 Border -5..5 (+ white, - black), LOOKS.BIN +48
  grain_size?: number;     // OM-3 v0.40 Grain Size 1 Fine / 3 Coarse (set on the camera, in no card file)
  grain_strength?: number; // OM-3 v0.40 Film Grain 1 or 4 (set on the camera; LOOKS.BIN keeps the level, film_grain)
  origin?: string;     // app-only: the built-in library look this one came from (for Reset look); not exported
  lib?: string;        // app-only: fingerprint of the library values it was copied from (unmodified = still equal)
}
export interface Pack {
  schema: typeof PACK_SCHEMA;
  name: string;
  looks: Look[];
  slots: Partial<Record<SlotName, number>>;   // starter BUNDLES.BIN: slot -> look index
  profiles?: Partial<Record<ColorSlot, ProfileSettings>>;   // starter BUNDLES.BIN: Grain / NR per COLOR profile (missing = Off / Camera)
}
export const profileOf = (p: Pack, s: string): ProfileSettings => ({ ...defaultProfile(), ...(p.profiles?.[s as ColorSlot] ?? {}) });

export const zeros12 = () => new Array<number>(12).fill(0);

export function blankLook(kind: 'colour' | 'mono' = 'colour', name = kind === 'mono' ? 'New Mono' : 'New Look'): Look {
  return {
    name, notes: '', kind, hue: zeros12(), light: zeros12(), sat: zeros12(), grain: 'off', wb: null, effect: null,
    vignette: 0, art_effect: 'off', tone: zeroTone(), advice: kind === 'mono' ? { mono_filter: { colour: 'none', strength: 1 } } : {},
  };
}

export const cloneLook = (l: Look): Look => JSON.parse(JSON.stringify(l));

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);
const intArr = (v: unknown, what: string): number[] => {
  if (!Array.isArray(v) || v.length !== 12 || !v.every((x) => Number.isInteger(x)))
    throw new Error(`${what}: need 12 integers`);
  return [...v] as number[];
};
const int = (v: unknown, what: string, dflt = 0): number => {
  if (v === undefined) return dflt;
  if (!Number.isInteger(v)) throw new Error(`${what}: need an integer`);
  return v as number;
};
function oneOf<T extends readonly string[]>(v: unknown, list: T, what: string, dflt: T[number]): T[number] {
  if (v === undefined || v === null) return dflt;
  if (typeof v === 'string' && list === (GRAINS as readonly string[]) && grainFromName(v)) return grainFromName(v) as T[number];
  if (typeof v !== 'string' || !list.includes(v)) throw new Error(`${what}: ${JSON.stringify(v)} (use ${list.join(', ')})`);
  return v as T[number];
}

/** Structural parse of one look (types and shapes; value ranges are checked by format.validateLook). */
export function parseLook(v: unknown, what = 'look'): Look {
  if (!isObj(v)) throw new Error(`${what}: must be an object`);
  const kind = v.kind === 'mono' ? 'mono' : v.kind === undefined || v.kind === 'colour' ? 'colour' : null;
  if (!kind) throw new Error(`${what}: kind must be "colour" or "mono"`);
  if (typeof v.name !== 'string') throw new Error(`${what}: name must be a string`);
  let wb: Look['wb'] = null;
  if (v.wb !== undefined && v.wb !== null) {
    if (!isObj(v.wb)) throw new Error(`${what}: wb must be {"a_b": n, "g_m": n} or null`);
    wb = { a_b: int(v.wb.a_b, `${what} wb a_b`), g_m: int(v.wb.g_m, `${what} wb g_m`) };
  }
  let effect: Effect | null = null;
  if (v.effect !== undefined && v.effect !== null) {
    if (!isObj(v.effect)) throw new Error(`${what}: effect must be an object or null`);
    const type = oneOf(v.effect.type, EFFECTS, `${what} effect type`, 'none');
    if (type !== 'none') {
      effect = { type, strength: int(v.effect.strength, `${what} effect strength`, -1) };
      if (v.effect.tint !== undefined) effect.tint = oneOf(v.effect.tint, TINTS, `${what} effect tint`, 'neutral');
    }
  }
  const tone = zeroTone();
  if (v.tone !== undefined && v.tone !== null) {
    if (!isObj(v.tone)) throw new Error(`${what}: tone must be {"highlights", "shadows", "midtones", "blacks", "whites"}`);
    for (const k of Object.keys(v.tone)) if (!(TONE_KEYS as readonly string[]).includes(k)) throw new Error(`${what}: unknown tone field ${k}`);
    for (const k of TONE_KEYS) tone[k] = int(v.tone[k], `${what} tone ${k}`);
  }
  const adv: Advice = {};
  if (isObj(v.advice)) {
    const a = v.advice;
    if (isObj(a.tone)) adv.tone = { highlights: int(a.tone.highlights, 'tone'), shadows: int(a.tone.shadows, 'tone'), midtones: int(a.tone.midtones, 'tone') };
    if (a.contrast !== undefined) adv.contrast = int(a.contrast, 'contrast');
    if (a.sharpness !== undefined) adv.sharpness = int(a.sharpness, 'sharpness');
    if (isObj(a.mono_filter)) adv.mono_filter = { colour: oneOf(a.mono_filter.colour, MONO_FILTERS, 'mono filter', 'none'), strength: int(a.mono_filter.strength, 'mono filter strength', 1) };
  }
  return {
    name: v.name,
    notes: typeof v.notes === 'string' ? v.notes : '',
    kind,
    hue: intArr(v.hue ?? zeros12(), `${what} hue`),
    light: intArr(v.light ?? zeros12(), `${what} light`),
    sat: intArr(v.sat ?? zeros12(), `${what} sat`),
    grain: oneOf(v.grain, GRAINS, `${what} grain`, 'off'),
    wb,
    effect,
    vignette: int(v.vignette, `${what} vignette`),
    art_effect: oneOf(v.art_effect, ARTS, `${what} art_effect`, 'off'),
    ...(v.lens_correction === true ? { lens_correction: true } : {}),
    tone,
    advice: adv,
    ...(Number.isInteger(v.film_grain) && (v.film_grain as number) > 0 ? { film_grain: Math.min(3, v.film_grain as number) } : {}),
    ...(parseLookSplit(v.split) ? { split: parseLookSplit(v.split) } : {}),
    ...(typeof v.curve === 'string' && (CURVES as readonly string[]).includes(v.curve) ? { curve: v.curve as Curve } : {}),
    ...(Array.isArray(v.matrix) && v.matrix.length === 6 && v.matrix.every((x) => Number.isInteger(x)) && !matrixIsZero(v.matrix as number[])
      ? { matrix: [...(v.matrix as number[])] } : {}),
    ...(Array.isArray(v.bw_rgb) && v.bw_rgb.length === 3 && v.bw_rgb.every((x) => Number.isInteger(x) && (x as number) >= 0 && (x as number) <= 128)
      && (v.bw_rgb[0] as number) + (v.bw_rgb[1] as number) + (v.bw_rgb[2] as number) === 128
      ? { bw_rgb: [v.bw_rgb[0] as number, v.bw_rgb[1] as number, v.bw_rgb[2] as number] as [number, number, number] } : {}),
    ...(typeof v.origin === 'string' ? { origin: v.origin } : {}),
    ...(typeof v.lib === 'string' ? { lib: v.lib } : {}),
  };
}

/** The pack without app-only bookkeeping (Look.origin / Look.lib), for files and share links. */
export const exportable = (p: Pack): Pack => ({ ...p, looks: p.looks.map(({ origin: _o, lib: _l, ...l }) => l) });

/** Structural parse of a pack file (JSON object). Throws with a readable message. */
export function parsePack(v: unknown): Pack {
  if (!isObj(v)) throw new Error('pack: not a JSON object');
  if (v.schema !== PACK_SCHEMA) throw new Error(`pack: schema ${JSON.stringify(v.schema)} (this app reads ${PACK_SCHEMA})`);
  if (!Array.isArray(v.looks)) throw new Error('pack: "looks" must be a list');
  const looks = v.looks.map((l, i) => parseLook(l, `look ${i + 1}`));
  const slots: Pack['slots'] = {};
  if (isObj(v.slots)) {
    for (const [k, i] of Object.entries(v.slots)) {
      if (!(SLOT_NAMES as readonly string[]).includes(k)) throw new Error(`pack: unknown slot ${k}`);
      if (i === null || i === undefined) continue;
      if (!Number.isInteger(i) || (i as number) < 0 || (i as number) >= looks.length) throw new Error(`pack: slot ${k} -> bad look index`);
      slots[k as SlotName] = i as number;
    }
  }
  const profiles: NonNullable<Pack['profiles']> = {};
  if (isObj(v.profiles)) {
    for (const [k, ps] of Object.entries(v.profiles)) {
      if (!(COLOR_SLOTS as readonly string[]).includes(k)) throw new Error(`pack: profiles: unknown COLOR profile ${k}`);
      if (!isObj(ps)) throw new Error(`pack: profiles ${k} must be {"grain", "nr", "sharp", "halo"}`);
      const pr: ProfileSettings = { grain: oneOf(ps.grain, FILM_GRAINS, `${k} grain`, 'off'), nr: oneOf(ps.nr, GRAINS, `${k} NR`, 'off') };
      if (pr.nr === NR_HIGH) pr.nr = 'standard';   // NR High is OM-3 only
      if (ps.sharp !== undefined) pr.sharp = oneOf(ps.sharp, SHARPS, `${k} sharp`, 'camera');
      if (ps.halo !== undefined) pr.halo = oneOf(ps.halo, HALOS, `${k} halo`, 'look');
      if (ps.halo_tint !== undefined && pr.halo && pr.halo !== 'look' && pr.halo !== 'off')
        pr.halo_tint = oneOf(ps.halo_tint, PROFILE_HALO_TINTS, `${k} halo colour`, 'red');
      profiles[k as ColorSlot] = pr;
    }
  }
  return { schema: PACK_SCHEMA, name: typeof v.name === 'string' ? v.name : 'My pack', looks, slots, ...(Object.keys(profiles).length ? { profiles } : {}) };
}
