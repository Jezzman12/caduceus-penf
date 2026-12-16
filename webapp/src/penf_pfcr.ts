// Olympus PEN-F Caduceus PFCR v1 card-file encoder, decoder and validator (PENFMOD/LOOKS.BIN).
// Byte-for-byte port of tools/make_penf_crt_looks.py:
//   - Color Hue 1..29 (Vivid != -4): up to 29 colour film stocks
//   - B&W   Hue 1..10 (Vivid == -4): up to 10 monochrome film stocks (slot indices 29..38)
//   - Hue 0 stays stock Color Creator pass-through.
//
// Header (64 B):
//   +0..3   'PFCR' (0x52434650)
//   +4..5   u16 version = 1
//   +6..7   u16 hdr_len = 64
//   +8..9   u16 rec_len = 112
//   +10     u8  color_count (0..29)
//   +11     u8  bw_count (0..10)
//   +12..15 u32 payload_len (total_recs * 112)
//   +16..19 u32 crc32 (zlib CRC-32 over bytes 0..15 + 20..end)
//   +20..21 u16 total_recs (1..39; 29 + bw_count when bw_count > 0)
//   +22..63 zero
//
// Record (112 B):
//   +0      u8  flags (0x01 mix, 0x02 curve, 0x04 split, 0x08 hsl12, 0x10 grain, 0x20 c11, 0x40 named, 0x80 valid)
//   +1      u8  curve_id (0..7)
//   +2      u8  split_sh (((s4_str & 0xF) << 4) | (color & 0xF))
//   +3      u8  split_hl
//   +4      u8  grain (0=off, 1=fine, 2=film, 3=heavy)
//   +5      u8  effect_type (0=off, 1=bloom, 2=halation, 3=clarity)
//   +6      u8  effect_str (0..5)
//   +7      u8  effect_tint (0=neutral, 1=red, 2=amber, 3=warm, 4=cool)
//   +8..25  s16 mat[9] LE (Q8 3x3 row-major matrix, row sums = 256)
//   +26..37 s8  sat[12] (-7..+7, OES order 0..11)
//   +38..49 s8  hue[12] (-7..+7, OES order 0..11)
//   +50..61 s8  light[12] (-7..+7, OES order 0..11)
//   +62     s8  wb_a (-7..+7, Amber-Blue WB shift)
//   +63     s8  wb_g (-7..+7, Green-Magenta WB shift)
//   +64..79 char ascii_name[16] (up to 15 printable ASCII + NUL)
//   +80..111 u16 utf16_label[16] LE (up to 15 chars UTF-16LE + NUL)
import { crc32, nameProblem, PackError, type Problem } from './format';
import {
  blankLook, CURVES, EFFECTS, MATRIX_MAX, matrixIsZero, NOTE_MAX, PACK_SCHEMA, TINTS,
  type Effect, type Grain, type Look, type Pack,
} from './pack';
import { hasSplit } from './split';

export const PFCR_MAGIC = [0x50, 0x46, 0x43, 0x52] as const; // 'PFCR'
export const PFCR_VERSION = 1;
export const PFCR_HDR_LEN = 64;
export const PFCR_REC_LEN = 112;
export const PENF_MAX_COLOR = 29;
export const PENF_MAX_BW = 10;
export const PENF_MAX_LOOKS = PENF_MAX_COLOR + PENF_MAX_BW; // 39
export const PENF_HSL_MAX = 7;
export const PENF_WB_MAX = 7;

export const PENF_GRAIN_OPTS: [Grain, string][] = [
  ['off', 'Off'],
  ['fine', 'Fine'],
  ['film', 'Film'],
  ['high', 'Heavy'],
];

export const PENF_BW_DEFAULT_RGB: [number, number, number] = [38, 75, 15];

export const PENF_BW_PRESETS: { name: string; rgb: [number, number, number] }[] = [
  { name: 'Neutral', rgb: [38, 75, 15] },
  { name: 'Acros (Green)', rgb: [26, 86, 16] },
  { name: 'Tri-X (Red)', rgb: [56, 64, 8] },
  { name: 'Push (High Red)', rgb: [64, 56, 8] },
  { name: 'Ortho (Blue)', rgb: [14, 62, 52] },
  { name: 'Infrared', rgb: [96, 26, 6] },
];

const MONO_FILTER_W: Record<string, [number, number, number]> = {
  none: [0.299, 0.587, 0.114],
  yellow: [0.42, 0.53, 0.05],
  orange: [0.52, 0.44, 0.04],
  red: [0.65, 0.32, 0.03],
  green: [0.22, 0.70, 0.08],
  blue: [0.18, 0.47, 0.35],
};

const s8 = (b: number) => (b >= 128 ? b - 256 : b);
const u8 = (v: number) => v & 0xff;
const clamp = (v: number, lo: number, hi: number) => Math.max(lo, Math.min(hi, v));
const intIn = (v: unknown, lo: number, hi: number) => Number.isInteger(v) && (v as number) >= lo && (v as number) <= hi;

export function penfGrainLevel(l: Look): number {
  if (l.grain === 'fine') return 1;
  if (l.grain === 'film') return 2;
  if (l.grain === 'high') return 3;
  if (l.grain === 'off' && l.film_grain && l.film_grain >= 1 && l.film_grain <= 3) return l.film_grain;
  return 0;
}

export function penfGrainFromLevel(level: number): Grain {
  if (level === 1) return 'fine';
  if (level === 2) return 'film';
  if (level === 3) return 'high';
  return 'off';
}

export function isValidBwRgb(rgb: unknown): rgb is [number, number, number] {
  return Array.isArray(rgb) && rgb.length === 3
    && rgb.every((x) => Number.isInteger(x) && (x as number) >= 0 && (x as number) <= 128)
    && (rgb[0] as number) + (rgb[1] as number) + (rgb[2] as number) === 128;
}

/** Resolve the Q7 (sum=128) RGB channel weights for a monochrome look. */
export function resolveBwRgb(l: Look): [number, number, number] {
  if (isValidBwRgb(l.bw_rgb)) return [l.bw_rgb[0], l.bw_rgb[1], l.bw_rgb[2]];
  const mf = l.advice?.mono_filter;
  if (!mf || mf.colour === 'none') return [...PENF_BW_DEFAULT_RGB];
  const base = MONO_FILTER_W.none;
  const tgt = MONO_FILTER_W[mf.colour] ?? base;
  const k = clamp(mf.strength ?? 1, 0, 3) / 3;
  const raw = [0, 1, 2].map((c) => base[c] + (tgt[c] - base[c]) * k);
  const sum = raw[0] + raw[1] + raw[2];
  const q = raw.map((v) => Math.round((v / sum) * 128)) as [number, number, number];
  const diff = 128 - (q[0] + q[1] + q[2]);
  const maxIdx = q[1] >= q[0] && q[1] >= q[2] ? 1 : q[0] >= q[2] ? 0 : 2;
  q[maxIdx] = clamp(q[maxIdx] + diff, 0, 128);
  return q;
}

export function packPenfSplit(color: number, strength: number): number {
  if (!strength) return 0;
  return (((strength & 0xf) << 4) | (color & 0xf)) & 0xff;
}

export function unpackPenfSplit(byte: number): [number, number] {
  if (!byte) return [0, 0];
  const color = byte & 0xf;
  const raw = (byte >> 4) & 0xf;
  return [color, raw > 7 ? raw - 16 : raw];
}

export function matrix6ToQ8_9(mat6: number[]): number[] {
  const [m0, m1, m2, m3, m4, m5] = mat6;
  return [
    256 - 2 * (m0 + m1), 2 * m0, 2 * m1,
    2 * m2, 256 - 2 * (m2 + m3), 2 * m3,
    2 * m4, 2 * m5, 256 - 2 * (m4 + m5),
  ];
}

export function bwRgbToQ8_9(rgb: [number, number, number]): number[] {
  const r = 2 * rgb[0], g = 2 * rgb[1], b = 2 * rgb[2];
  return [r, g, b, r, g, b, r, g, b];
}

/** Dial tag for a look in a pack when rendered in PEN-F mode ("01".."29", "B1".."B0", or "over"). */
export function penfDialTags(looks: Look[]): { tag: string; over: boolean; colorCount: number; bwCount: number }[] {
  let c = 0, b = 0;
  return looks.map((l) => {
    if (l.kind === 'mono') {
      b++;
      const over = b > PENF_MAX_BW;
      const tag = over ? `B${b}` : b === 10 ? 'B0' : `B${b}`;
      return { tag, over, colorCount: c, bwCount: b };
    }
    c++;
    const over = c > PENF_MAX_COLOR;
    const tag = String(c).padStart(2, '0');
    return { tag, over, colorCount: c, bwCount: b };
  });
}

export function penfCounts(pack: Pack): { color: number; bw: number; total: number } {
  let color = 0, bw = 0;
  for (const l of pack.looks) if (l.kind === 'mono') bw++; else color++;
  return { color, bw, total: color + bw };
}

export function validatePenfLook(l: Look, i?: number): Problem[] {
  const p: Problem[] = [];
  const add = (field: string, message: string) => p.push({ look: i, field, message });
  const np = nameProblem(l.name);
  if (np) add('name', np);
  if (new TextEncoder().encode(l.notes).length > NOTE_MAX) add('notes', `Notes: at most ${NOTE_MAX} bytes.`);
  if (l.kind !== 'colour' && l.kind !== 'mono') add('kind', 'Kind must be colour or mono.');
  for (const k of ['hue', 'light', 'sat'] as const) {
    const a = l[k];
    if (!Array.isArray(a) || a.length !== 12 || !a.every((v) => intIn(v, -PENF_HSL_MAX, PENF_HSL_MAX)))
      add(k, `${k}: 12 whole numbers in -${PENF_HSL_MAX}..${PENF_HSL_MAX}.`);
  }
  if (l.wb && !(intIn(l.wb.a_b, -PENF_WB_MAX, PENF_WB_MAX) && intIn(l.wb.g_m, -PENF_WB_MAX, PENF_WB_MAX)))
    add('wb', `WB shift: A-B and G-M in -${PENF_WB_MAX}..${PENF_WB_MAX}.`);
  if (l.effect) {
    const e = l.effect;
    if (!EFFECTS.includes(e.type) || e.type === ('none' as string)) add('effect', 'Effect: bloom, halation or clarity.');
    else if (!intIn(e.strength, 1, 5)) add('effect', 'Effect strength: 1..5.');
    if (e.tint !== undefined && (!TINTS.includes(e.tint) || (e.type !== 'bloom' && e.type !== 'halation')))
      add('effect', 'Glow colour only goes with bloom or halation.');
  }
  if (l.curve !== undefined && !CURVES.includes(l.curve)) add('curve', 'Unknown base curve.');
  if (l.matrix !== undefined && (!Array.isArray(l.matrix) || l.matrix.length !== 6 || !l.matrix.every((v) => intIn(v, -MATRIX_MAX, MATRIX_MAX))))
    add('matrix', `Colour matrix: 6 whole numbers in -${MATRIX_MAX}..${MATRIX_MAX}.`);
  if (l.bw_rgb !== undefined && !isValidBwRgb(l.bw_rgb))
    add('bw_rgb', 'B&W channel weights must be 3 whole numbers (0..128) summing to 128.');
  return p;
}

export function validatePenfPack(pack: Pack): Problem[] {
  const p: Problem[] = [];
  const { color, bw, total } = penfCounts(pack);
  if (total < 1) p.push({ field: 'looks', message: 'A pack needs at least one look.' });
  if (color > PENF_MAX_COLOR) p.push({ field: 'looks', message: `PEN-F holds at most ${PENF_MAX_COLOR} colour looks (CRT Hue 1..29); this pack has ${color}.` });
  if (bw > PENF_MAX_BW) p.push({ field: 'looks', message: `PEN-F holds at most ${PENF_MAX_BW} monochrome looks (Vivid -4 Hue 1..10); this pack has ${bw}.` });
  pack.looks.forEach((l, i) => p.push(...validatePenfLook(l, i)));
  const seen = new Map<string, number>();
  pack.looks.forEach((l, i) => {
    const k = l.name.toLowerCase();
    if (seen.has(k)) p.push({ look: i, field: 'name', message: `Same name as look ${seen.get(k)! + 1} ("${l.name}").` });
    else seen.set(k, i);
  });
  return p;
}

/** Encode one 112-byte PFCR v1 record (matches tools/make_penf_crt_looks.py encode_pfcr_record). */
export function encodePenfRecord(look: Look, lcdLabel: string, isBw = look.kind === 'mono'): Uint8Array {
  const rec = new Uint8Array(PFCR_REC_LEN);
  const dv = new DataView(rec.buffer);
  let flags = 0x80; // valid active slot

  // Curve (+1)
  if (look.curve) {
    const cid = CURVES.indexOf(look.curve) + 1;
    if (cid >= 1 && cid <= 7) {
      rec[1] = cid;
      flags |= 0x02;
    }
  }

  // Split toning (+2, +3)
  if (look.split && hasSplit(look)) {
    const sh = packPenfSplit(look.split.sh_color, look.split.sh);
    const hl = packPenfSplit(look.split.hl_color, look.split.hl);
    rec[2] = sh;
    rec[3] = hl;
    if (sh || hl) flags |= 0x04;
  }

  // Grain (+4)
  const grain = penfGrainLevel(look);
  if (grain >= 1 && grain <= 3) {
    rec[4] = grain;
    flags |= 0x10;
  }

  // Combiner 11 effect (+5..+7)
  if (look.effect && look.effect.strength >= 1 && look.effect.strength <= 5) {
    const et = EFFECTS.indexOf(look.effect.type); // 1=bloom, 2=halation, 3=clarity
    if (et >= 1 && et <= 3) {
      rec[5] = et;
      rec[6] = look.effect.strength;
      const tintIdx = look.effect.tint ? TINTS.indexOf(look.effect.tint) : 0;
      rec[7] = tintIdx >= 0 && tintIdx <= 4 ? tintIdx : 0;
      flags |= 0x20;
    }
  }

  // 3x3 matrix (+8..+25)
  let mat9: number[] | null = null;
  if (isBw) {
    mat9 = bwRgbToQ8_9(resolveBwRgb(look));
  } else if (look.matrix && !matrixIsZero(look.matrix)) {
    mat9 = matrix6ToQ8_9(look.matrix);
  }
  if (mat9) {
    const isIdentity = mat9[0] === 256 && mat9[1] === 0 && mat9[2] === 0
      && mat9[3] === 0 && mat9[4] === 256 && mat9[5] === 0
      && mat9[6] === 0 && mat9[7] === 0 && mat9[8] === 256;
    if (!isIdentity && mat9.some((v) => v !== 0)) {
      for (let k = 0; k < 9; k++) dv.setInt16(8 + 2 * k, mat9[k], true);
      flags |= 0x01;
    }
  }

  // 12-sector HSL (+26..+61)
  // Monochrome requires zeroed chroma leakage via sat = [-7]*12 alongside monochrome 3x3 matrix.
  const sat = isBw ? new Array<number>(12).fill(-7) : look.sat;
  const hue = isBw ? new Array<number>(12).fill(0) : look.hue;
  const light = isBw ? new Array<number>(12).fill(0) : look.light;
  if (sat.some((v) => v !== 0) || hue.some((v) => v !== 0) || light.some((v) => v !== 0)) {
    for (let k = 0; k < 12; k++) {
      rec[26 + k] = u8(clamp(sat[k], -7, 7));
      rec[38 + k] = u8(clamp(hue[k], -7, 7));
      rec[50 + k] = u8(clamp(light[k], -7, 7));
    }
    flags |= 0x08;
  }

  // Per-preset White Balance (+62 wb_a, +63 wb_g)
  const wbA = clamp(look.wb?.a_b ?? 0, -7, 7);
  const wbG = clamp(look.wb?.g_m ?? 0, -7, 7);
  rec[62] = u8(wbA);
  rec[63] = u8(wbG);

  // ASCII name (+64..+79) & UTF-16LE LCD label (+80..+111)
  const asciiName = look.name.trim();
  if (asciiName.length > 0) {
    const ab = new TextEncoder().encode(asciiName).subarray(0, 15);
    rec.set(ab, 64);
    const lbl = lcdLabel.slice(0, 15);
    for (let k = 0; k < lbl.length; k++) dv.setUint16(80 + 2 * k, lbl.charCodeAt(k), true);
    flags |= 0x40;
  }

  rec[0] = flags;
  return rec;
}

/** Validate a PFCR v1 binary buffer (mirrors tools/make_penf_crt_looks.py check_pfcr). [] = accepted. */
export function checkPenfPfcr(d: Uint8Array): string[] {
  if (d.length < PFCR_HDR_LEN + PFCR_REC_LEN) return [`size ${d.length} too small`];
  const p: string[] = [];
  if (!PFCR_MAGIC.every((b, i) => d[i] === b)) return ['bad magic (expected PFCR)'];
  const dv = new DataView(d.buffer, d.byteOffset, d.byteLength);
  const ver = dv.getUint16(4, true);
  const hlen = dv.getUint16(6, true);
  const rlen = dv.getUint16(8, true);
  const cc = d[10];
  const bc = d[11];
  const plen = dv.getUint32(12, true);
  const crc = dv.getUint32(16, true);
  const tot = dv.getUint16(20, true);
  if (ver !== PFCR_VERSION) p.push(`unsupported version ${ver}`);
  if (hlen !== PFCR_HDR_LEN || rlen !== PFCR_REC_LEN) p.push(`unexpected header/record size ${hlen}/${rlen}`);
  if (cc > PENF_MAX_COLOR || bc > PENF_MAX_BW || tot < 1 || tot > PENF_MAX_LOOKS)
    p.push(`invalid counts color=${cc} bw=${bc} total=${tot}`);
  if (d.length !== PFCR_HDR_LEN + tot * PFCR_REC_LEN || plen !== tot * PFCR_REC_LEN)
    p.push(`size mismatch ${d.length} vs ${PFCR_HDR_LEN + tot * PFCR_REC_LEN}`);
  const calc = crc32(d.subarray(0, 16), d.subarray(20));
  if (calc !== crc) p.push(`CRC mismatch (0x${calc.toString(16)} != 0x${crc.toString(16)})`);
  return p;
}

/** Encode a Pack into a validated PFCR v1 PENFMOD/LOOKS.BIN buffer (throws PackError). */
export function encodePenfPfcr(pack: Pack): Uint8Array {
  const probs = validatePenfPack(pack);
  if (probs.length) throw new PackError(probs);

  const colorLooks = pack.looks.filter((l) => l.kind !== 'mono');
  const bwLooks = pack.looks.filter((l) => l.kind === 'mono');
  const colorCount = colorLooks.length;
  const bwCount = bwLooks.length;
  const totalRecs = bwCount > 0 ? PENF_MAX_COLOR + bwCount : colorCount;

  const bodyLen = totalRecs * PFCR_REC_LEN;
  const out = new Uint8Array(PFCR_HDR_LEN + bodyLen);
  const dv = new DataView(out.buffer);

  // Colour records (0..colorCount-1; colorCount..28 remain zero if bwCount > 0)
  for (let i = 0; i < colorCount; i++) {
    const l = colorLooks[i];
    const lbl = `${String(i + 1).padStart(2, '0')}:${l.name.trim()}`;
    out.set(encodePenfRecord(l, lbl, false), PFCR_HDR_LEN + i * PFCR_REC_LEN);
  }

  // B&W records (29..29+bwCount-1)
  for (let j = 0; j < bwCount; j++) {
    const l = bwLooks[j];
    const prefix = j === 9 ? 'B0:' : `B${j + 1}:`;
    const lbl = `${prefix}${l.name.trim()}`;
    out.set(encodePenfRecord(l, lbl, true), PFCR_HDR_LEN + (PENF_MAX_COLOR + j) * PFCR_REC_LEN);
  }

  // Header
  out.set(PFCR_MAGIC, 0);
  dv.setUint16(4, PFCR_VERSION, true);
  dv.setUint16(6, PFCR_HDR_LEN, true);
  dv.setUint16(8, PFCR_REC_LEN, true);
  out[10] = colorCount;
  out[11] = bwCount;
  dv.setUint32(12, bodyLen, true);
  dv.setUint16(20, totalRecs, true);

  const crc = crc32(out.subarray(0, 16), out.subarray(20));
  dv.setUint32(16, crc, true);

  const chk = checkPenfPfcr(out);
  if (chk.length) throw new PackError(chk.map((m) => ({ field: 'file', message: m })));
  return out;
}

/** Decode a PFCR v1 PENFMOD/LOOKS.BIN buffer back into a Pack. Throws with a readable message. */
export function decodePenfPfcr(d: Uint8Array, name = 'PEN-F LOOKS.BIN'): Pack {
  const probs = checkPenfPfcr(d);
  if (probs.length) throw new Error(`PEN-F LOOKS.BIN rejected (${probs.slice(0, 3).join('; ')})`);

  const cc = d[10];
  const bc = d[11];
  const looks: Look[] = [];

  const decodeAt = (slotIdx: number, isBw: boolean, fallbackName: string): Look | null => {
    const off = PFCR_HDR_LEN + slotIdx * PFCR_REC_LEN;
    const rec = d.subarray(off, off + PFCR_REC_LEN);
    const flags = rec[0];
    if ((flags & 0x80) === 0) return null;

    const dv = new DataView(d.buffer, d.byteOffset + off, PFCR_REC_LEN);
    let ascii = '';
    for (let k = 0; k < 15; k++) {
      const ch = rec[64 + k];
      if (ch === 0) break;
      ascii += String.fromCharCode(ch);
    }
    const look = blankLook(isBw ? 'mono' : 'colour', (ascii.trim() || fallbackName).slice(0, 12));

    // Curve (+1)
    if ((flags & 0x02) && rec[1] >= 1 && rec[1] <= CURVES.length) {
      look.curve = CURVES[rec[1] - 1];
    }

    // Split toning (+2, +3)
    if ((flags & 0x04) && (rec[2] || rec[3])) {
      const [sh_color, sh] = unpackPenfSplit(rec[2]);
      const [hl_color, hl] = unpackPenfSplit(rec[3]);
      if (sh || hl) look.split = { sh_color, sh, hl_color, hl };
    }

    // Grain (+4)
    if ((flags & 0x10) && rec[4] >= 1 && rec[4] <= 3) {
      look.grain = penfGrainFromLevel(rec[4]);
    }

    // Effect (+5..+7)
    if ((flags & 0x20) && rec[5] >= 1 && rec[5] <= 3 && rec[6] >= 1 && rec[6] <= 5) {
      const eff: Effect = {
        type: EFFECTS[rec[5]] as Effect['type'],
        strength: rec[6],
      };
      if (rec[7] >= 1 && rec[7] < TINTS.length && eff.type !== 'clarity') {
        eff.tint = TINTS[rec[7]];
      }
      look.effect = eff;
    }

    // 3x3 Matrix (+8..+25)
    if (flags & 0x01) {
      const mat = Array.from({ length: 9 }, (_, k) => dv.getInt16(8 + 2 * k, true));
      if (isBw) {
        const r = clamp(Math.round(mat[0] / 2), 0, 128);
        const g = clamp(Math.round(mat[1] / 2), 0, 128);
        const b = clamp(128 - r - g, 0, 128);
        look.bw_rgb = [r, g, b];
      } else {
        const m6 = [
          Math.round(mat[1] / 2), Math.round(mat[2] / 2),
          Math.round(mat[3] / 2), Math.round(mat[5] / 2),
          Math.round(mat[6] / 2), Math.round(mat[7] / 2),
        ];
        if (!matrixIsZero(m6)) look.matrix = m6;
      }
    } else if (isBw) {
      look.bw_rgb = [...PENF_BW_DEFAULT_RGB];
    }

    // 12-sector HSL (+26..+61)
    if ((flags & 0x08) && !isBw) {
      for (let k = 0; k < 12; k++) {
        look.sat[k] = s8(rec[26 + k]);
        look.hue[k] = s8(rec[38 + k]);
        look.light[k] = s8(rec[50 + k]);
      }
    }

    // White Balance (+62, +63)
    const wbA = s8(rec[62]);
    const wbG = s8(rec[63]);
    if (wbA !== 0 || wbG !== 0) look.wb = { a_b: wbA, g_m: wbG };

    return look;
  };

  for (let i = 0; i < cc; i++) {
    const l = decodeAt(i, false, `Color ${i + 1}`);
    if (l) looks.push(l);
  }
  for (let j = 0; j < bc; j++) {
    const l = decodeAt(PENF_MAX_COLOR + j, true, `BW ${j + 1}`);
    if (l) looks.push(l);
  }

  return { schema: PACK_SCHEMA, name, looks, slots: {} };
}
