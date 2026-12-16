// Preset packs (src/packs.ts, docs/PACKS.md): each one exports valid card files; origins keep old saves working.
import { describe, expect, it } from 'vitest';
import { CURVES, MATRIX_MAX } from '../src/pack';
import { checkBundlesBin, checkLooksBin, encodeBundlesBin, encodeLooksBin, validatePack } from '../src/format';
import { checkPenfPfcr, encodePenfPfcr, validatePenfPack } from '../src/penf_pfcr';
import { DEFAULT_PRESET, PRESETS, presetOf, presetsOfKind } from '../src/packs';
import { libraryOrigin, resetLook, standardPack } from '../src/reset';
import { targetById } from '../src/targets';

describe('preset packs', () => {
  it('ids are unique and the default is PEN-F Standard 1.0', () => {
    expect(new Set(PRESETS.map((p) => p.id)).size).toBe(PRESETS.length);
    expect(DEFAULT_PRESET).toBe('penf-standard-1.0');
    expect(presetsOfKind('library').map((p) => p.label)).toEqual(['PEN-F Standard 1.0', 'Standard 1.3', 'Standard 1.2', 'Standard 1.1', 'Standard 1.0']);
    expect(presetsOfKind('mood').map((p) => p.name)).toEqual(['Tokyo Nights', 'Tokyo Days', 'Autumn', 'Summer', 'Winter', 'Film Noir']);
    expect(presetsOfKind('extra').map((p) => p.pack.looks.map((l) => l.name))).toEqual([['Memento']]);
  });

  for (const p of presetsOfKind('mood')) it(`${p.label}: a small themed pack with starter slots, no profile settings`, () => {
    expect(p.notes.length).toBeGreaterThan(0);
    expect(p.pack.looks.length).toBeGreaterThanOrEqual(4);
    expect(p.pack.looks.length).toBeLessThanOrEqual(8);
    expect(Object.keys(p.pack.slots).length).toBeGreaterThan(0);
    expect(p.pack.profiles).toBeUndefined();
    for (const l of p.pack.looks) expect((l as { film_grain?: unknown }).film_grain).toBeUndefined();
  });

  for (const p of PRESETS) it(`${p.label}: valid card exports`, () => {
    expect(validatePenfPack(p.pack)).toEqual([]);
    expect(checkPenfPfcr(encodePenfPfcr(p.pack))).toEqual([]);
    if (!p.id.startsWith('penf-')) {
      expect(validatePack(p.pack)).toEqual([]);
      expect(checkLooksBin(encodeLooksBin(p.pack))).toEqual([]);
      expect(checkBundlesBin(encodeBundlesBin(p.pack))).toEqual([]);
    }
    expect(targetById('om3-caduceus').export(p.pack)[0].data.length).toBeGreaterThan(0);
  });

  for (const p of PRESETS) it(`${p.label}: curve / matrix values in range`, () => {
    for (const l of p.pack.looks) {
      if (l.curve !== undefined) expect(CURVES).toContain(l.curve);
      if (l.matrix !== undefined) {
        expect(l.matrix).toHaveLength(6);
        for (const v of l.matrix) { expect(Number.isInteger(v)).toBe(true); expect(Math.abs(v)).toBeLessThanOrEqual(MATRIX_MAX); }
      }
      if (l.kind === 'mono' && !p.id.startsWith('penf-')) { expect(l.curve).toBeUndefined(); expect(l.matrix).toBeUndefined(); }
    }
  });

  it('Standard 1.2 carries its curve / matrix pass (docs/PACKS.md); 1.1 has neither field', () => {
    const l = PRESETS.find((p) => p.id === 'standard-1.2')!.pack.looks.find((x) => x.name === 'Eterna')!;
    expect(l.curve).toBe('auto');
    expect(l.matrix).toEqual([6, -2, 2, 8, -4, 6]);
    for (const x of PRESETS.find((p) => p.id === 'standard-1.1')!.pack.looks) { expect(x.curve).toBeUndefined(); expect(x.matrix).toBeUndefined(); }
  });

  it('Standard 1.3 is 1.2 with Polaroid\'s warm glow as a Yellow (amber) Low halo, nothing else (docs/PACKS.md)', () => {
    const p12 = PRESETS.find((p) => p.id === 'standard-1.2')!.pack, p13 = PRESETS.find((p) => p.id === 'standard-1.3')!.pack;
    expect(p13.looks.map((l) => l.name)).toEqual(p12.looks.map((l) => l.name));
    expect(p13.slots).toEqual(p12.slots);
    for (const [i, l] of p13.looks.entries()) {
      const o = p12.looks[i];
      if (l.name === 'Polaroid') {
        expect(o.effect).toEqual({ type: 'bloom', strength: 2, tint: 'warm' });
        expect(l.effect).toEqual({ type: 'bloom', strength: 2, tint: 'amber' });
        expect({ ...l, effect: null }).toEqual({ ...o, effect: null });
      } else expect(l).toEqual(o);
    }
  });

  it('a look added from 1.1 resets to 1.1; a pre-pack save (plain origin) stays Standard 1.0', () => {
    const p11 = PRESETS.find((p) => p.id === 'standard-1.1')!, p10 = PRESETS.find((p) => p.id === 'standard-1.0')!;
    const mine = standardPack(p11.pack);
    const l = mine.looks.find((x) => x.name === 'Polaroid')!;
    expect(presetOf(l)?.id).toBe('standard-1.1');
    expect(libraryOrigin(l, p10.pack)).toBeUndefined();
    l.hue[0] = 3;
    expect(resetLook(l, p11.pack).split).toEqual(p11.pack.looks.find((x) => x.name === 'Polaroid')!.split);
    const old = { ...standardPack(p10.pack).looks[0], origin: 'Velvia' };
    expect(presetOf(old)?.id).toBe('standard-1.0');
  });
});
