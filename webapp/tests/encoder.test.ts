import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import { FW_LATEST, placeLook, setFirmware } from '../src/format';
import { blankLook as blankLook25, zeroTone as zeroTone25 } from '../src/pack';
import { resolveRepoLibrary } from '../scripts/library.mjs';
import {
  checkBundlesBin, checkLooksBin, crc32, decodeLooksBin, encodeBundlesBin, encodeLooksBin, hasTone, lookRecord, PackError, validatePack,
} from '../src/format';
import {
  ARTS, EFFECTS, GRAINS, TINTS, TONE_KEYS, blankLook, cloneLook, parsePack, toneIsZero, toneLimit, zeroTone,
  type Look, type Pack, type Tone,
} from '../src/pack';
import committed from '../src/data/packs/standard-1.0.json';
import { releaseLooksWithHalation } from './halation-fixture';

const WEBAPP = join(__dirname, '..');
const ROOT = join(WEBAPP, '..');
const python = ['.venv/bin/python', 'python3'].map((p) => (p.startsWith('.') ? join(ROOT, p) : p))
  .find((p) => { try { execFileSync(p, ['-c', '0']); return true; } catch { return false; } });
const RELEASE_LOOKS = join(ROOT, 'releases/v0.24/card/EP7MOD/LOOKS.BIN');
const HAS_EP7_REPO = existsSync(join(ROOT, 'tools/ep7_looks_bin.py')) && existsSync(join(ROOT, 'bundles/library_v3.json'));
const released = () => releaseLooksWithHalation(RELEASE_LOOKS);   // + the 0.31h2 preset halation
const hex = (b: Uint8Array) => Buffer.from(b).toString('hex');
const library = () => parsePack(HAS_EP7_REPO ? resolveRepoLibrary(ROOT) : committed);

// What LOOKS.BIN keeps of a look (no notes, Art Effect or advice; a look with a tone block keeps no sat).
const cardView = (l: Look) => ({
  ...cloneLook(l), notes: '', art_effect: 'off', sat: [...l.sat],
  advice: l.kind === 'mono' ? { mono_filter: { colour: 'none', strength: 1 } } : {},
});

describe('built-in library', () => {
  it.skipIf(!existsSync(RELEASE_LOOKS))('LOOKS.BIN is byte-identical to the released v0.19 card file', () => {
    const want = released();
    const got = encodeLooksBin(library());
    expect(got.length).toBe(want.length);
    expect(hex(got)).toBe(hex(want));
    expect(checkLooksBin(got)).toEqual([]);
  });

  it.skipIf(!python || !HAS_EP7_REPO)('LOOKS.BIN is byte-identical to `tools/ep7_looks_bin.py bundles/library_v3.json`', () => {
    const out = mkdtempSync(join(tmpdir(), 'caduceus-looks-'));
    try {
      execFileSync(python!, ['-I', join(ROOT, 'tools/ep7_looks_bin.py'), join(ROOT, 'bundles/library_v3.json'), '--out', out]);
      expect(hex(encodeLooksBin(library()))).toBe(hex(new Uint8Array(readFileSync(join(out, 'EP7MOD/LOOKS.BIN')))));
    } finally { rmSync(out, { recursive: true, force: true }); }
  });

  it.skipIf(!python || !HAS_EP7_REPO)('LOOKS.BIN v4 (curve / matrix, v0.34) is byte-identical to `tools/ep7_looks_bin.py --fw 0.34`', () => {
    const out = mkdtempSync(join(tmpdir(), 'caduceus-looks4-'));
    try {
      const lib = JSON.parse(readFileSync(join(ROOT, 'bundles/library_v3.json'), 'utf8'));
      const keys = Object.keys(lib.looks);
      const hw: [number, Partial<Look>][] = [[0, { curve: 'auto', matrix: [6, -10, 4, -6, -8, 4] }], [3, { matrix: [-64, 64, 0, 1, -1, 2] }], [5, { curve: 'log' }]];
      const pk = library();
      for (const [j, f] of hw) { Object.assign(lib.looks[keys[j]], f); Object.assign(pk.looks[j], f); }
      writeFileSync(join(out, 'lib.json'), JSON.stringify(lib));
      execFileSync(python!, ['-I', join(ROOT, 'tools/ep7_looks_bin.py'), join(out, 'lib.json'), '--out', out, '--fw', '0.34']);
      const want = new Uint8Array(readFileSync(join(out, 'EP7MOD/LOOKS.BIN')));
      const got = encodeLooksBin(pk);
      expect(got[4]).toBe(4);
      expect(hex(got)).toBe(hex(want));
      expect(checkLooksBin(got)).toEqual([]);
      const back = decodeLooksBin(got);
      expect([back.looks[0].curve, back.looks[0].matrix, back.looks[3].curve, back.looks[3].matrix, back.looks[5].curve, back.looks[1].curve])
        .toEqual(['auto', [6, -10, 4, -6, -8, 4], undefined, [-64, 64, 0, 1, -1, 2], 'log', undefined]);
      setFirmware(32);
      expect(hex(encodeLooksBin(pk))).toBe(hex(encodeLooksBin(library())));   // older firmware: v3, fields left out
    } finally { setFirmware(FW_LATEST); rmSync(out, { recursive: true, force: true }); }
  });

  it('tone block: v3 header, 64-byte records, +32 flag, +33..37 B/W/H/M/S, +38..44 sat, mask 1', () => {
    const lib = library();
    lib.looks[0].tone = { highlights: -7, shadows: 7, midtones: 3, blacks: -5, whites: 5 };
    const got = encodeLooksBin(lib), n = lib.looks.length, dv = new DataView(got.buffer);
    expect(got.length).toBe(64 + 64 * n);
    expect([dv.getUint16(4, true), dv.getUint16(26, true)]).toEqual([3, 64]);
    const r = got.subarray(64, 128);
    expect([...r.subarray(32, 45)].map((b) => (b << 24) >> 24)).toEqual([1, -5, 5, -7, 3, 7, 0x44, 0x54, 0x43, 0x55, 0x33, 0x44, 1]);   // Velvia sat[12] as nibbles + marker
    expect([r[45], r[46]]).toEqual([0, 1]);
    const plain = blankLook('colour', 'P'); plain.sat[0] = 4;
    const pr = lookRecord(plain);
    expect([pr[32], pr[33], pr[38], pr[44], pr[46]]).toEqual([1, 0, 4, 1, 1]);   // #56: zero tone still gets the block (sets sat), COLOR only
    setFirmware(23);
    try {
      const old = lookRecord(plain);
      expect([old[32], old[33], old[46]]).toEqual([0, 4, 3]);        // before v0.24: no block, sat advice kept, COLOR+MONO
    } finally { setFirmware(FW_LATEST); }
  });

  it('imports the released LOOKS.BIN and its own export with tone', () => {
    const lib = library();
    if (existsSync(RELEASE_LOOKS)) {
      const rel = decodeLooksBin(released());
      expect(rel.looks).toEqual(lib.looks.map(cardView));
    }
    const r = rng(11);
    lib.looks.forEach((l) => { if (l.kind === 'colour') l.tone = randomTone(r); });
    const back = decodeLooksBin(encodeLooksBin(lib));
    expect(back.looks).toEqual(lib.looks.map(cardView));
    expect(hex(encodeLooksBin(back))).toBe(hex(encodeLooksBin(lib)));
  });

  it.skipIf(!HAS_EP7_REPO)('src/data/packs/standard-1.0.json is current (run `npm run gen-library` after changing the library)', () => {
    expect(committed).toEqual(resolveRepoLibrary(ROOT));
  });

  it('starter BUNDLES.BIN from the library slot assignment passes the loader rules', () => {
    const b = encodeBundlesBin(library());
    expect(b.length).toBe(680);
    expect(checkBundlesBin(b)).toEqual([]);
  });

  it('starter BUNDLES.BIN: Blacks/Whites at +47/+48 in COLOR slots; toned looks are COLOR-only', () => {
    const c = blankLook('colour', 'C'), p0 = blankLook('colour', 'Plain'), m = blankLook('mono', 'M');
    c.tone = { highlights: 7, shadows: -7, midtones: 1, blacks: 3, whites: -4 };
    const b = encodeBundlesBin(pack([c, p0, m], { COLOR2: 0, MONO1: 1, MONO2: 2 }));
    expect(checkBundlesBin(b)).toEqual([]);
    const slot = (k: number) => b.subarray(32 + 64 * k, 32 + 64 * (k + 1));
    expect([slot(1)[47], slot(1)[48]]).toEqual([3, 0xfc]);
    expect(slot(1).subarray(32, 45).every((x) => x === 0 || x === slot(1)[32])).toBe(true);
    for (const k of [4, 5]) expect(slot(k).subarray(47).every((x) => x === 0)).toBe(true);
    expect(() => encodeBundlesBin(pack([c], { MONO1: 0 }))).toThrow(PackError);
    const bad = b.slice(); bad[32 + 64 + 47] = 6;
    expect(checkBundlesBin(bad).join()).toMatch(/byte 47 = 6 out of range/);
    const mono = b.slice(); mono[32 + 64 * 4 + 47] = 1;
    expect(checkBundlesBin(mono).join()).toMatch(/COLOR-only/);
  });
});

function randomTone(r: () => number): Tone {
  const t = zeroTone();
  if (r() < 0.3) return t;
  for (const k of TONE_KEYS) if (r() < 0.6) t[k] = Math.floor(r() * (2 * toneLimit(k) + 1)) - toneLimit(k);
  return t;
}

// ---- validation rejects
function pack(looks: Look[], slots: Pack['slots'] = {}): Pack {
  return { schema: 'caduceus-pack/1', name: 't', looks, slots };
}
const withLook = (f: (l: Look) => void): Pack => {
  const l = blankLook('colour', 'Test');
  f(l);
  return pack([l]);
};
const rejects = (p: Pack, field: string) => {
  expect(() => encodeLooksBin(p)).toThrow(PackError);
  expect(validatePack(p).some((x) => x.field === field)).toBe(true);
};

describe('validation', () => {
  it('accepts a minimal pack', () => {
    expect(validatePack(pack([blankLook()]))).toEqual([]);
    expect(encodeLooksBin(pack([blankLook()])).length).toBe(128);
  });
  it('rejects an empty pack and more than 32 looks', () => {
    rejects(pack([]), 'looks');
    rejects(pack(Array.from({ length: 33 }, (_, i) => blankLook('colour', `L${i}`))), 'looks');
    expect(encodeLooksBin(pack(Array.from({ length: 32 }, (_, i) => blankLook('colour', `L${i}`)))).length).toBe(64 + 32 * 64);
  });
  it.each([
    ['', 'empty'], ['ThirteenChars', 'too long'], ['A@B', 'at sign'], [' Lead', 'leading space'], ['Trail ', 'trailing space'],
    ['Café', 'non-ASCII'], ['Tab\there', 'control char'],
  ])('rejects name %j (%s)', (name) => rejects(withLook((l) => (l.name = name)), 'name'));
  it('accepts 12-char names and punctuation', () => {
    expect(validatePack(withLook((l) => (l.name = 'Kodachrome25')))).toEqual([]);
    expect(validatePack(withLook((l) => (l.name = 'Cl. Chrome!~')))).toEqual([]);
  });
  it('rejects duplicate names (case-insensitive)', () => rejects(pack([blankLook('colour', 'Velvia'), blankLook('colour', 'VELVIA')]), 'name'));
  it('rejects hue/light beyond the v0.16 firmware ±7 (extended H/L is not released)', () => {
    rejects(withLook((l) => (l.hue[3] = 8)), 'hue');
    rejects(withLook((l) => (l.light[0] = -8)), 'light');
    rejects(withLook((l) => (l.hue[0] = 1.5)), 'hue');
  });
  it('rejects sat beyond ±5, WB beyond ±7, vignette beyond ±5', () => {
    rejects(withLook((l) => (l.sat[5] = 6)), 'sat');
    rejects(withLook((l) => (l.wb = { a_b: 8, g_m: 0 })), 'wb');
    rejects(withLook((l) => (l.vignette = 6)), 'vignette');
  });
  it('tone: H/S/M -7..7, Blacks/Whites -5..5, whole numbers', () => {
    expect(validatePack(withLook((l) => (l.tone = { highlights: -7, shadows: 7, midtones: 7, blacks: -5, whites: 5 })))).toEqual([]);
    for (const [k, v] of [['highlights', 8], ['shadows', -8], ['midtones', 0.5], ['blacks', 6], ['whites', -6], ['blacks', 1.5]] as const)
      rejects(withLook((l) => (l.tone[k] = v)), 'tone');
    expect(() => parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', tone: { blacks: 'a' } }] })).toThrow(/tone blacks/);
    expect(() => parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', tone: { contrast: 1 } }] })).toThrow(/unknown tone/);
    expect(parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', tone: { whites: -2 } }] }).looks[0].tone)
      .toEqual({ highlights: 0, shadows: 0, midtones: 0, blacks: 0, whites: -2 });
    expect(parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x' }] }).looks[0].tone).toEqual(zeroTone());
  });
  it('rejects bad effects', () => {
    rejects(withLook((l) => (l.effect = { type: 'bloom', strength: 0 })), 'effect');
    rejects(withLook((l) => (l.effect = { type: 'clarity', strength: 6 })), 'effect');
    rejects(withLook((l) => (l.effect = { type: 'clarity', strength: 2, tint: 'red' })), 'effect');
  });
  it('rejects notes over 200 bytes and Art Effects on mono looks', () => {
    rejects(withLook((l) => (l.notes = 'é'.repeat(101))), 'notes');
    const m = blankLook('mono', 'M');
    m.art_effect = 'pin_hole';
    rejects(pack([m]), 'art_effect');
  });
  it('rejects a mono look in a COLOR slot of BUNDLES.BIN', () => {
    expect(() => encodeBundlesBin(pack([blankLook('mono', 'M')], { COLOR1: 0 }))).toThrow(PackError);
  });
  it('the file checker catches damage', () => {
    const good = encodeLooksBin(pack([blankLook()]));
    const crc = good.slice(); crc[70] ^= 1;
    expect(checkLooksBin(crc)).toContain('crc');
    const hdr = good.slice(); hdr[26] = 80;
    expect(checkLooksBin(hdr)).toContain('header');
    expect(checkLooksBin(good.slice(0, 100))).toEqual(['size 100']);
    const fix = (d: Uint8Array) => { new DataView(d.buffer).setUint32(16, crc32(d.subarray(0, 16), d.subarray(20)), true); return d; };
    const t = blankLook('colour', 'T'); t.tone.whites = 1;
    const toned = encodeLooksBin(pack([t]));
    const hi = toned.slice(); hi[64 + 35] = 8;
    expect(checkLooksBin(fix(hi))).toEqual(['look 0 byte 35 = 8 out of range']);
    const bw = toned.slice(); bw[64 + 33] = 0xfa;
    expect(checkLooksBin(fix(bw))).toEqual(['look 0 byte 33 = -6 out of range']);
    expect(() => decodeLooksBin(fix(bw))).toThrow(/rejected/);
    const v4 = good.slice(); v4[4] = 4;                     // version 4 needs the extension after the records
    expect(() => decodeLooksBin(fix(v4))).toThrow(/v4 size/);
    const v5 = good.slice(); v5[4] = 5;
    expect(() => decodeLooksBin(fix(v5))).toThrow(/version 5/);
    const b = encodeBundlesBin(pack([blankLook()], { COLOR1: 0 }));
    const nb = b.slice(); nb[600] ^= 1;
    expect(checkBundlesBin(nb)).toContain('name crc');
  });
  it('parsePack rejects malformed files', () => {
    expect(() => parsePack({ schema: 'other' })).toThrow();
    expect(() => parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', hue: [1, 2] }] })).toThrow(/12 integers/);
    expect(() => parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', grain: 'huge' }] })).toThrow(/grain/);
  });
});

// ---- cross-check against the Python tools at the v0.16-era commit on random packs
function rng(seed: number) {
  return () => ((seed = (seed * 1103515245 + 12345) >>> 0) / 2 ** 32);
}
function randomLook(r: () => number, i: number): Look {
  const ri = (lo: number, hi: number) => lo + Math.floor(r() * (hi - lo + 1));
  const sparse = (lim: number) => Array.from({ length: 12 }, () => (r() < 0.5 ? 0 : ri(-lim, lim)));
  const mono = r() < 0.25;
  const l = blankLook(mono ? 'mono' : 'colour', `Look ${i}${String.fromCharCode(33 + ri(0, 30))}`.slice(0, 12));
  l.hue = sparse(7); l.light = sparse(7);
  l.sat = mono ? new Array(12).fill(0) : sparse(5);
  l.grain = GRAINS[ri(0, 2)];
  l.wb = r() < 0.5 ? { a_b: ri(-7, 7), g_m: ri(-7, 7) } : null;
  const et = EFFECTS[ri(0, 3)];
  l.effect = et === 'none' ? null : { type: et, strength: ri(1, 5) };
  if (l.effect && et !== 'clarity' && r() < 0.6) l.effect.tint = TINTS[ri(0, 4)];
  l.vignette = ri(-5, 5);
  if (!mono) l.art_effect = ARTS[ri(0, 3)];
  l.notes = r() < 0.3 ? 'note' : '';
  if (!mono) l.tone = randomTone(r);
  return l;
}
function toPython(p: Pack, allTone = false) {   // allTone: every colour look gets a tone block (LOOKS.BIN from v0.24, #56)
  const recipes: Record<string, unknown> = {}, looks: Record<string, unknown> = {}, slots: Record<string, string> = {},
    art: Record<string, number> = {};
  p.looks.forEach((l, i) => {
    const k = `k${i}`;
    recipes[k] = { name: l.name, base: l.kind === 'mono' ? 'Monochrome Profile' : 'Color Profile', hue: l.hue, light: l.light, sat: l.sat };
    const look: Record<string, unknown> = { name: l.name, recipe: k, grain: l.grain };
    if (l.wb) look.wb = l.wb;
    if (l.effect) look.effect = l.effect;
    if (l.vignette) look.vignette = l.vignette;
    if (l.notes) look.notes = l.notes;
    if (!toneIsZero(l.tone) || (allTone && l.kind === 'colour')) look.tone = l.tone;    // missing = no tone block
    looks[k] = look;
  });
  for (const [s, i] of Object.entries(p.slots)) {
    if (allTone && s.startsWith('MONO')) continue;   // LOOKS.BIN doesn't depend on slots
    slots[s] = `k${i}`;
    if (s.startsWith('COLOR')) art[s] = ARTS.indexOf(p.looks[i!].art_effect);
  }
  return { recipes, library: { looks }, slots, art };
}

function randomPacks(seed: number, count: number): Pack[] {
  const r = rng(seed);
  const packs: Pack[] = [];
  for (let t = 0; t < count; t++) {
    const n = 1 + Math.floor(r() * 32);
    const looks = Array.from({ length: n }, (_, i) => randomLook(r, i));
    const slots: Pack['slots'] = {};
    const colour = looks.map((l, i) => (l.kind === 'colour' ? i : -1)).filter((i) => i >= 0);
    ['COLOR1', 'COLOR2', 'COLOR3', 'COLOR4'].forEach((s) => { if (colour.length && r() < 0.7) slots[s as 'COLOR1'] = colour[Math.floor(r() * colour.length)]; });
    const monoOk = looks.map((l, i) => (hasTone(l) ? -1 : i)).filter((i) => i >= 0);
    ['MONO1', 'MONO2', 'MONO3', 'MONO4'].forEach((s) => { if (monoOk.length && r() < 0.7) slots[s as 'MONO1'] = monoOk[Math.floor(r() * monoOk.length)]; });
    packs.push(pack(looks, slots));
  }
  return packs;
}
const runPy = (root: string, cases: unknown[]) => JSON.parse(execFileSync(python!, ['-I', join(WEBAPP, 'tests/py_reference.py'), root],
  { input: JSON.stringify(cases), maxBuffer: 1 << 26 }).toString());

describe.skipIf(!python || !HAS_EP7_REPO)('cross-check with the repo\'s Python tools (v3 + v0.19 tone)', () => {
  it('random packs with tone: LOOKS.BIN and BUNDLES.BIN are byte-identical', () => {
    const packs = randomPacks(19, 40);
    packs.push(library());
    // v0.27: slots take NR from the profile (default Camera), not the look, so Python gets the looks with NR Camera for BUNDLES.BIN
    const camNr = packs.map((p) => ({ ...p, looks: p.looks.map((l) => ({ ...l, grain: 'off' as const })) }));
    const out = runPy(ROOT, packs.map((p) => toPython(p, true))), outB = runPy(ROOT, camNr.map((p) => toPython(p)));
    packs.forEach((p, i) => {
      expect(out[i].error).toBeUndefined();
      expect(out[i].looks_check).toEqual([]);
      expect(outB[i].bundles_check).toEqual([]);
      expect(hex(encodeLooksBin(p))).toBe(out[i].looks);
      setFirmware(24);                                  // the Python tool writes the pre-v0.25 slot (no +49)
      try { expect(hex(encodeBundlesBin(p))).toBe(outB[i].bundles); } finally { setFirmware(FW_LATEST); }
    });
  });

  it('the Python tools reject what the app rejects (hue 8, tone out of range)', () => {
    for (const f of [(l: Look) => (l.hue[0] = 8), (l: Look) => (l.tone.highlights = 8), (l: Look) => (l.tone.blacks = -6),
      (l: Look) => (l.tone.whites = 6), (l: Look) => (l.tone.midtones = -8)]) {
      const l = blankLook('colour', 'T');
      f(l);
      const out = runPy(ROOT, [toPython(pack([l]))]);
      expect(out[0].error).toBeDefined();
      expect(() => encodeLooksBin(pack([l]))).toThrow(PackError);
    }
  });

  it('record bytes do not depend on notes or advice', () => {
    const l = randomLook(rng(3), 1);
    const m = cloneLook(l);
    m.notes = 'different';
    m.advice = { contrast: 3 };
    expect(hex(lookRecord(l))).toBe(hex(lookRecord(m)));
  });
});

describe('card zip', () => {
  it('is a valid zip with the EP7MOD folder (checked with Python zipfile)', async () => {
    const { makeZip } = await import('../src/zip');
    const lb = encodeLooksBin(library()), bb = encodeBundlesBin(library());
    const z = makeZip([{ name: 'EP7MOD/LOOKS.BIN', data: lb }, { name: 'EP7MOD/BUNDLES.BIN', data: bb }]);
    const py = python ?? 'python3';
    const out = execFileSync(py, ['-I', '-c',
      'import sys,zipfile,io,hashlib;z=zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read()));assert z.testzip() is None;' +
      'print(";".join(f"{i.filename}:{hashlib.sha256(z.read(i)).hexdigest()}" for i in z.infolist()))'], { input: Buffer.from(z) }).toString().trim();
    const sha = (b: Uint8Array) => createHash('sha256').update(b).digest('hex');
    expect(out).toBe(`EP7MOD/LOOKS.BIN:${sha(lb)};EP7MOD/BUNDLES.BIN:${sha(bb)}`);
  });
});

describe('v0.25 lens correction and the firmware selector', () => {
  const look = () => ({ ...blankLook25('colour', 'Test'), tone: { ...zeroTone25(), shadows: 1 }, sat: new Array(12).fill(2) });
  afterEach(() => setFirmware(FW_LATEST));
  it('default: no bit in LOOKS.BIN, starter COLOR slot has correction off', () => {
    expect(lookRecord(look())[46]).toBe(1);
    expect(placeLook(look(), 'COLOR1')[49]).toBe(1);
  });
  it('keep correction: bit 2, accepted, round-trips, starter slot follows the camera', () => {
    const l = { ...look(), lens_correction: true };
    expect(lookRecord(l)[46]).toBe(5);
    expect(placeLook(l, 'COLOR1')[49]).toBe(0);
    const bin = encodeLooksBin({ schema: 'caduceus-pack/1', name: 'x', looks: [l], slots: {} });
    expect(decodeLooksBin(bin).looks[0].lens_correction).toBe(true);
  });
  it('older firmware: what it would reject is left out', () => {
    const l = { ...look(), lens_correction: true };
    setFirmware(24);
    expect(lookRecord(l)[46]).toBe(1); expect(lookRecord(l)[44]).toBe(1); expect(placeLook(l, 'COLOR1')[49]).toBe(0);
    setFirmware(23);
    const r = lookRecord(l);
    expect(r[44]).toBe(0); expect([...r.subarray(38, 44)]).toEqual([0, 0, 0, 0, 0, 0]);
  });
});

describe('v0.27 Grain and NR per COLOR profile', () => {
  afterEach(() => setFirmware(FW_LATEST));
  const c = () => { const l = blankLook('colour', 'C'); l.grain = 'film'; return l; };   // a look's stored NR (ignored)
  const m = () => { const l = blankLook('mono', 'M'); l.grain = 'fine'; return l; };
  const slot = (b: Uint8Array, k: number) => b.subarray(32 + 64 * k, 32 + 64 * (k + 1));
  it('a look\'s NR is not applied: default profiles are NR Camera, Grain Off', () => {
    const b = encodeBundlesBin(pack([c(), m()], { COLOR1: 0, MONO1: 1 }));
    expect(checkBundlesBin(b)).toEqual([]);
    for (const k of [0, 1, 4]) expect([slot(b, k)[24], slot(b, k)[50]]).toEqual([0, 0]);
    expect(lookRecord(c())[24]).toBe(2);              // LOOKS.BIN keeps the stored value (v0.27 ignores it)
  });
  it('profile Grain at +50 and NR at +24, also for an empty COLOR slot; old firmware writes Grain 0', () => {
    const p = pack([c()], { COLOR1: 0 });
    p.profiles = { COLOR1: { grain: 'high', nr: 'standard' }, COLOR3: { grain: 'low', nr: 'film' } };
    const b = encodeBundlesBin(p);
    expect(checkBundlesBin(b)).toEqual([]);
    expect([slot(b, 0)[24], slot(b, 0)[50], slot(b, 2)[24], slot(b, 2)[50]]).toEqual([6, 3, 2, 1]);
    setFirmware(25);
    const o = encodeBundlesBin(p);
    expect([slot(o, 0)[24], slot(o, 0)[50], slot(o, 2)[24], slot(o, 2)[50]]).toEqual([6, 0, 2, 0]);
    expect(checkBundlesBin(b).join()).toMatch(/Grain needs v0.27/);
  });
  it('profiles survive the pack file; old packs without them still load', async () => {
    const { decodePackCode, encodePackCode } = await import('../src/sharecode');
    const p = pack([c()], { COLOR1: 0 });
    p.profiles = { COLOR2: { grain: 'med', nr: 'fine' } };
    expect(parsePack(JSON.parse(JSON.stringify(p))).profiles).toEqual(p.profiles);
    expect((await decodePackCode(await encodePackCode(p))).profiles).toEqual(p.profiles);
    expect(parsePack({ schema: 'caduceus-pack/1', looks: [{ name: 'x', grain: 'film' }] }).profiles).toBeUndefined();
    expect(() => parsePack({ ...p, profiles: { MONO1: { grain: 'low' } } })).toThrow(/profile/);
  });
});

describe('0.31h2 halation: Halo per look, Sharp and Halo per COLOR profile', () => {
  afterEach(() => setFirmware(FW_LATEST));
  const slot = (b: Uint8Array, k: number) => b.subarray(32 + 64 * k, 32 + 64 * (k + 1));
  it('the look\'s Halo reads the firmware rule and sets bloom + tint (strength 2 / 4 / 5)', async () => {
    const { lookHalo, setLookHalo } = await import('../src/pack');
    const l = blankLook('colour', 'H');
    expect(lookHalo(l).stage).toBe('off');
    for (const [s, t, st] of [['low', 'red', 2], ['med', 'amber', 4], ['high', 'red', 5]] as const) {
      setLookHalo(l, s, t);
      expect(l.effect).toEqual({ type: 'bloom', strength: st, tint: t });
      expect(lookHalo(l)).toEqual({ stage: s, tint: t });
      const r = lookRecord(l);
      expect([r[28], r[29], r[47]]).toEqual([1, st, t === 'red' ? 1 : 2]);
    }
    setLookHalo(l, 'off', 'red');
    expect(l.effect).toEqual({ type: 'bloom', strength: 5 });          // the Glow stays, without a halo
    l.effect = { type: 'halation', strength: 3 };                      // effect 2, no tint = red (the camera's rule)
    expect(lookHalo(l)).toEqual({ stage: 'med', tint: 'red' });
    l.effect = { type: 'clarity', strength: 3 };
    expect(lookHalo(l).stage).toBe('off');
    for (const n of ['CineStill800', 'CineStill50D', 'Vision3 500T', 'Portra 400', 'Gold 200', 'Polaroid', 'Velvia', 'Acros'])
      expect([n, lookHalo(library().looks.find((x) => x.name === n)!).stage]).toEqual([n,
        ({ CineStill800: 'med', CineStill50D: 'low', 'Vision3 500T': 'low', 'Portra 400': 'low', 'Gold 200': 'low', Polaroid: 'low' } as Record<string, string>)[n] ?? 'off']);
  });
  it('v0.36: one Halo choice (Yellow High .. Off .. Red High) writes the same shared fields; warm / cool stay until changed', async () => {
    const { HALO_CHOICES, haloChoice, haloLabel, setHaloChoice } = await import('../src/pack');
    expect(HALO_CHOICES.map(haloLabel)).toEqual(['Yellow High', 'Yellow Med', 'Yellow Low', 'Off', 'Red Low', 'Red Med', 'Red High']);
    const l = blankLook('colour', 'H');
    expect(haloChoice(l)).toBe('off');
    for (const c of HALO_CHOICES) {
      setHaloChoice(l, c);
      expect(haloChoice(l)).toBe(c);
      if (c !== 'off') {
        const [t, st] = c.split('-');
        expect(l.effect).toEqual({ type: 'bloom', strength: ({ low: 2, med: 4, high: 5 } as Record<string, number>)[st], tint: t });
        expect(lookRecord(l)[47]).toBe(t === 'red' ? 1 : 2);
      }
    }
    l.effect = { type: 'bloom', strength: 2, tint: 'warm' };          // an older look: shown as its own choice, kept
    expect([haloChoice(l), haloLabel(haloChoice(l))]).toEqual(['warm-low', 'Warm Low']);
    setHaloChoice(l, haloChoice(l));
    expect(l.effect).toEqual({ type: 'bloom', strength: 2, tint: 'warm' });
    setHaloChoice(l, 'amber-low');
    expect(l.effect).toEqual({ type: 'bloom', strength: 2, tint: 'amber' });
    setHaloChoice(l, 'off');
    expect(l.effect).toEqual({ type: 'bloom', strength: 2 });
  });
  it('Sharp +51 and Halo +52 per COLOR profile (also an empty slot); older firmware leaves them 0; the checks reject them there', () => {
    const p = pack([blankLook('colour', 'C')], { COLOR1: 0 });
    p.profiles = { COLOR1: { grain: 'off', nr: 'off', sharp: 'off', halo: 'high' }, COLOR2: { grain: 'low', nr: 'off', halo: 'off' }, COLOR3: { grain: 'off', nr: 'off', sharp: 'off' } };
    const b = encodeBundlesBin(p);
    expect(checkBundlesBin(b)).toEqual([]);
    expect([0, 1, 2, 3].map((k) => [slot(b, k)[51], slot(b, k)[52]])).toEqual([[1, 4], [0, 1], [1, 0], [0, 0]]);
    setFirmware(28);
    const o = encodeBundlesBin(p);
    expect([0, 1, 2].map((k) => [slot(o, k)[51], slot(o, k)[52]])).toEqual([[1, 0], [0, 0], [1, 0]]);
    expect(checkBundlesBin(b).join()).toMatch(/Halo needs v0.31/);
    setFirmware(27);
    expect(slot(encodeBundlesBin(p), 0)[51]).toBe(0);
    expect(checkBundlesBin(o).join()).toMatch(/Sharp needs v0.28/);
  });
  it('profiles with Sharp / Halo survive pack files and links; older ones without them still load unchanged', async () => {
    const { decodePackCode, encodePackCode } = await import('../src/sharecode');
    const p = pack([blankLook('colour', 'C')], { COLOR1: 0 });
    p.profiles = { COLOR1: { grain: 'med', nr: 'fine', sharp: 'off', halo: 'low' }, COLOR4: { grain: 'off', nr: 'off' } };
    expect(parsePack(JSON.parse(JSON.stringify(p))).profiles).toEqual(p.profiles);
    expect((await decodePackCode(await encodePackCode(p))).profiles).toEqual(p.profiles);
    expect(() => parsePack({ ...p, profiles: { COLOR1: { grain: 'off', nr: 'off', halo: 'huge' } } })).toThrow(/halo/);
  });
});

describe('v0.32: split toning in LOOKS.BIN record +61/+62', () => {
  afterEach(() => setFirmware(FW_LATEST));
  const pk = (l: Look): Pack => ({ schema: 'caduceus-pack/1', name: 'x', looks: [l], slots: {} });
  const look = () => ({ ...blankLook('colour', 'CineStill800'), split: { sh_color: 3, sh: -2, hl_color: 10, hl: 1 } });

  it('v0.32 target: packed like slot +62/+63, the camera check accepts it, the import keeps it', () => {
    const d = encodeLooksBin(pk(look())), r = d.subarray(64);
    expect([r[60], r[61], r[62], r[63]]).toEqual([0, 3 | (14 << 4), 10 | (1 << 4), 0]);
    expect(checkLooksBin(d)).toEqual([]);
    expect(checkLooksBin(d, false)).toEqual(['look 0 name']);   // firmware before v0.32 rejects it
    expect(decodeLooksBin(d).looks[0].split).toEqual(look().split);
  });

  it('older targets and looks without split write zeros', () => {
    setFirmware(31);
    expect([...encodeLooksBin(pk(look())).subarray(64 + 61, 64 + 63)]).toEqual([0, 0]);
    setFirmware(FW_LATEST);
    expect([...encodeLooksBin(pk(blankLook('colour', 'Plain'))).subarray(64 + 61, 64 + 63)]).toEqual([0, 0]);
  });

  it('a bad split byte or split behind a 13-character name is rejected', () => {
    const d = encodeLooksBin(pk(look()));
    const bad = Uint8Array.from(d); bad[64 + 61] = 0x0c;
    new DataView(bad.buffer).setUint32(16, crc32(bad.subarray(0, 16), bad.subarray(20)), true);
    expect(checkLooksBin(bad)).toEqual(['look 0 name']);
    const long = Uint8Array.from(d); long.set(new TextEncoder().encode('ABCDEFGHIJKLM'), 64 + 48);
    new DataView(long.buffer).setUint32(16, crc32(long.subarray(0, 16), long.subarray(20)), true);
    expect(checkLooksBin(long)).toEqual(['look 0 name']);
  });
});
