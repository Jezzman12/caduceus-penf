import { createHash } from 'node:crypto';
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  PENF_MAX_BW, PENF_MAX_COLOR, PFCR_HDR_LEN, PFCR_REC_LEN,
  checkPenfPfcr, decodePenfPfcr, encodePenfPfcr, penfCounts, penfDialTags, resolveBwRgb, validatePenfPack,
} from '../src/penf_pfcr';
import { blankLook, PACK_SCHEMA, type Pack } from '../src/pack';
import { defaultPreset, presetById } from '../src/packs';
import { DEFAULT_TARGET, targetById } from '../src/targets';

const EXPECTED_SHA256 = 'b552cfd6369240412ea99adfdabd95411b2d7cd50edf8a2cb28bbf30f8ad5b60';
const SHIPPED_LOOKS_BIN = join(__dirname, '../../generated/caduceus_crt/card/PENFMOD/LOOKS.BIN');

const sha256 = (bytes: Uint8Array) => createHash('sha256').update(bytes).digest('hex');

describe('PEN-F PFCR v1 encoder & decoder', () => {
  it('default preset is penf-standard-1.0 with 29 colour + 10 B&W looks', () => {
    const p = defaultPreset();
    expect(p.id).toBe('penf-standard-1.0');
    expect(penfCounts(p.pack)).toEqual({ color: 29, bw: 10, total: 39 });
    expect(validatePenfPack(p.pack)).toEqual([]);
  });

  it('encodes default 39-look PEN-F pack byte-for-byte identical to Python make_penf_crt_looks.py', () => {
    const p = defaultPreset();
    const bin = encodePenfPfcr(p.pack);
    expect(bin.length).toBe(PFCR_HDR_LEN + 39 * PFCR_REC_LEN); // 4,432 B
    expect(checkPenfPfcr(bin)).toEqual([]);
    expect(sha256(bin)).toBe(EXPECTED_SHA256);

    if (existsSync(SHIPPED_LOOKS_BIN)) {
      const ref = new Uint8Array(readFileSync(SHIPPED_LOOKS_BIN));
      expect(bin.length).toBe(ref.length);
      expect(Buffer.from(bin).equals(Buffer.from(ref))).toBe(true);
    }
  });

  it('round-trips the full 39-look pack through decodePenfPfcr -> encodePenfPfcr byte-for-byte', () => {
    const p = defaultPreset();
    const bin1 = encodePenfPfcr(p.pack);
    const decoded = decodePenfPfcr(bin1, 'Roundtrip');
    expect(penfCounts(decoded)).toEqual({ color: 29, bw: 10, total: 39 });
    expect(decoded.looks[0].name).toBe(p.pack.looks[0].name);
    expect(decoded.looks[29].name).toBe('Acros');
    expect(decoded.looks[29].bw_rgb).toEqual([26, 86, 16]);
    expect(decoded.looks[32].name).toBe('Tri-X Push');
    expect(decoded.looks[32].grain).toBe('high');
    expect(decoded.looks[38].name).toBe('Infrared BW');
    expect(decoded.looks[38].bw_rgb).toEqual([96, 26, 6]);
    expect(decoded.looks[38].effect).toEqual({ type: 'bloom', strength: 2 });

    const bin2 = encodePenfPfcr(decoded);
    expect(sha256(bin2)).toBe(EXPECTED_SHA256);
    expect(Buffer.from(bin2).equals(Buffer.from(bin1))).toBe(true);
  });

  it('encodes UTF-16LE CRT labels 01..29 and B1..B0 and locks B&W sat to -7', () => {
    const bin = encodePenfPfcr(defaultPreset().pack);
    const readLabel = (slot: number) => {
      const off = PFCR_HDR_LEN + slot * PFCR_REC_LEN + 80;
      const dv = new DataView(bin.buffer, bin.byteOffset + off, 32);
      let s = '';
      for (let k = 0; k < 16; k++) {
        const ch = dv.getUint16(2 * k, true);
        if (ch === 0) break;
        s += String.fromCharCode(ch);
      }
      return s;
    };
    expect(readLabel(0)).toBe('01:Velvia');
    expect(readLabel(29)).toBe('B1:Acros');
    expect(readLabel(38)).toBe('B0:Infrared BW');

    // Verify B&W slot sat[0..11] == -7 (0xF9) for chroma suppression
    for (let j = 0; j < 10; j++) {
      const off = PFCR_HDR_LEN + (29 + j) * PFCR_REC_LEN;
      expect(bin[off] & 0x89).toBe(0x89); // valid + matrix + hsl12
      for (let k = 0; k < 12; k++) {
        expect(bin[off + 26 + k]).toBe(0xf9); // -7 as u8
      }
    }
  });

  it('handles colour-only and B&W-only packs cleanly', () => {
    const c1 = blankLook('colour', 'My Color');
    c1.sat[0] = 7;
    c1.sat[3] = -7;
    c1.wb = { a_b: 3, g_m: -2 };
    c1.curve = 'pop';
    c1.matrix = [6, -10, 4, -6, -8, 4];
    c1.split = { sh_color: 6, sh: 2, hl_color: 1, hl: -1 };
    c1.grain = 'film';
    c1.effect = { type: 'halation', strength: 3, tint: 'amber' };
    const colorOnly: Pack = { schema: PACK_SCHEMA, name: 'Color Only', looks: [c1], slots: {} };
    const binC = encodePenfPfcr(colorOnly);
    expect(binC.length).toBe(PFCR_HDR_LEN + 1 * PFCR_REC_LEN);
    expect(binC[10]).toBe(1);
    expect(binC[11]).toBe(0);
    const decC = decodePenfPfcr(binC);
    expect(decC.looks).toHaveLength(1);
    expect(decC.looks[0].sat[0]).toBe(7);
    expect(decC.looks[0].sat[3]).toBe(-7);
    expect(decC.looks[0].wb).toEqual({ a_b: 3, g_m: -2 });
    expect(decC.looks[0].curve).toBe('pop');
    expect(decC.looks[0].matrix).toEqual([6, -10, 4, -6, -8, 4]);
    expect(decC.looks[0].split).toEqual({ sh_color: 6, sh: 2, hl_color: 1, hl: -1 });
    expect(decC.looks[0].grain).toBe('film');
    expect(decC.looks[0].effect).toEqual({ type: 'halation', strength: 3, tint: 'amber' });

    const b1 = blankLook('mono', 'Custom BW');
    b1.bw_rgb = [50, 68, 10];
    b1.grain = 'high';
    const bwOnly: Pack = { schema: PACK_SCHEMA, name: 'BW Only', looks: [b1], slots: {} };
    const binB = encodePenfPfcr(bwOnly);
    expect(binB.length).toBe(PFCR_HDR_LEN + 30 * PFCR_REC_LEN); // 29 empty color slots + 1 B&W
    expect(binB[10]).toBe(0);
    expect(binB[11]).toBe(1);
    const decB = decodePenfPfcr(binB);
    expect(decB.looks).toHaveLength(1);
    expect(decB.looks[0].kind).toBe('mono');
    expect(decB.looks[0].bw_rgb).toEqual([50, 68, 10]);
    expect(decB.looks[0].grain).toBe('high');
  });

  it('rejects >29 colour, >10 B&W, duplicate names, and corrupted CRC', () => {
    const tooManyColor: Pack = {
      schema: PACK_SCHEMA, name: 'Too many', slots: {},
      looks: Array.from({ length: PENF_MAX_COLOR + 1 }, (_, i) => blankLook('colour', `C${i + 1}`)),
    };
    expect(validatePenfPack(tooManyColor).some((p) => p.message.includes('29'))).toBe(true);

    const tooManyBw: Pack = {
      schema: PACK_SCHEMA, name: 'Too many BW', slots: {},
      looks: Array.from({ length: PENF_MAX_BW + 1 }, (_, i) => blankLook('mono', `B${i + 1}`)),
    };
    expect(validatePenfPack(tooManyBw).some((p) => p.message.includes('10'))).toBe(true);

    const bin = encodePenfPfcr(defaultPreset().pack);
    const bad = Uint8Array.from(bin);
    bad[100] ^= 0xff;
    expect(checkPenfPfcr(bad).some((m) => m.includes('CRC'))).toBe(true);
    expect(() => decodePenfPfcr(bad)).toThrow(/CRC/);
  });

  it('translates E-P7 mono_filter looks into valid sum-128 B&W weights and computes dial tags', () => {
    const ep7 = presetById('standard-1.3')!.pack;
    const monos = ep7.looks.filter((l) => l.kind === 'mono');
    expect(monos.length).toBeGreaterThan(0);
    for (const m of monos) {
      const rgb = resolveBwRgb(m);
      expect(rgb[0] + rgb[1] + rgb[2]).toBe(128);
    }
    const tags = penfDialTags(defaultPreset().pack.looks);
    expect(tags[0].tag).toBe('01');
    expect(tags[28].tag).toBe('29');
    expect(tags[29].tag).toBe('B1');
    expect(tags[38].tag).toBe('B0');
    expect(tags.every((t) => !t.over)).toBe(true);
  });

  it('registers penf-caduceus as DEFAULT_TARGET outputting PENFMOD/LOOKS.BIN', () => {
    expect(DEFAULT_TARGET).toBe('penf-caduceus');
    const t = targetById(DEFAULT_TARGET);
    const files = t.export(defaultPreset().pack);
    expect(files).toHaveLength(1);
    expect(files[0].name).toBe('PENFMOD/LOOKS.BIN');
    expect(sha256(files[0].data as Uint8Array)).toBe(EXPECTED_SHA256);
  });
});
