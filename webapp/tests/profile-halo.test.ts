// v0.36: the profile Halo override is one choice (Yellow High .. Off .. Red High), stored as halo + halo_tint.
import { describe, expect, it } from 'vitest';
import { encodeBundlesBin, setFirmware, FW_LATEST, checkBundlesBin } from '../src/format';
import { parsePack, profileHalo, setProfileHalo, defaultProfile } from '../src/pack';
import { presetById } from '../src/packs';

const slot = (bin: Uint8Array, k: number) => bin.subarray(32 + 64 * k, 96 + 64 * k);

describe('profile halo colour', () => {
  it('choices round-trip through halo + halo_tint, and Look/Off drop the tint', () => {
    let p = setProfileHalo(defaultProfile(), 'amber-med');
    expect(p).toMatchObject({ halo: 'med', halo_tint: 'amber' });
    expect(profileHalo(p)).toBe('amber-med');
    p = setProfileHalo(p, 'off');
    expect(p.halo_tint).toBeUndefined();
    expect(profileHalo({ ...defaultProfile(), halo: 'high' })).toBe('high');   // an older pack: the look's colour
  });

  it('a coloured override writes the slot tint; a plain Glow- bloom keeps its own, amber as +52 bit 4', () => {
    const std = presetById('standard-1.3')!.pack;
    const cs = std.looks.findIndex((l) => l.name === 'CineStill800');
    const plain = std.looks.findIndex((l) => l.effect?.type === 'bloom' && !l.effect.tint);
    const pack = parsePack({ ...std, slots: { COLOR1: cs, COLOR2: plain },
      profiles: { COLOR1: { grain: 'off', nr: 'off', halo: 'med', halo_tint: 'amber' }, COLOR2: { grain: 'off', nr: 'off', halo: 'high', halo_tint: 'amber' } } });
    const bin = encodeBundlesBin(pack);
    expect(slot(bin, 0)[52]).toBe(3);   // med
    expect(slot(bin, 0)[45]).toBe(2);   // amber
    expect(slot(bin, 1)[52]).toBe(0x14);   // high + the amber flag (v0.36.1)
    expect(slot(bin, 1)[45]).toBe(0);   // plain bloom: unchanged
    expect(checkBundlesBin(bin)).toEqual([]);
    setFirmware(34);
    try {
      const old = encodeBundlesBin(pack);
      expect(slot(old, 1)[52]).toBe(4);   // older firmware: no flag
      expect(slot(old, 1)[45]).toBe(0);
      expect(checkBundlesBin(bin).join()).toMatch(/v0.36.1/);
    } finally { setFirmware(FW_LATEST); }
  });
});
