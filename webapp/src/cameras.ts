// What the editor offers on each camera. The pack keeps one format; this only shapes the controls and preview, and
// out-of-range values are kept until the user moves that control. A new camera = one more entry here plus an export target.
import { OM3, OM3_ARTS } from './om3';
import type { Look } from './pack';

export type Cam = 'penf' | 'ep7' | 'om3';
export interface CameraProfile {
  short: string;
  hl: number; sat: number; wb: number;     // hue and light; saturation; WB shift
  mono: boolean; tints: boolean; lensCorrection: boolean;
  arts: readonly Look['art_effect'][];
  settings: boolean;                       // Contrast, Sharpness and Shading are saved in the look
  lookNr: boolean;                         // NR is saved in the look (OM-3); E-P7 v0.27: Grain and NR belong to each COLOR profile
  lookGrain: boolean;                      // Per-look film grain (PEN-F PFCR v1: Off / Fine / Film / Heavy)
  lookHw: boolean;                         // base curve + colour matrix (E-P7 v0.34, PEN-F PFCR v1)
  halo: boolean;                           // the Halo row (E-P7 0.31+; OM-3: Halation from its v0.28; PEN-F PFCR v1)
}
export const CAMERAS: Record<Cam, CameraProfile> = {
  penf: { short: 'PEN-F', hl: 7, sat: 7, wb: 7, mono: true, tints: true, lensCorrection: false, arts: ['off'], settings: false, lookNr: false, lookGrain: true, lookHw: true, halo: true },
  ep7: { short: 'E-P7', hl: 7, sat: 5, wb: 7, mono: true, tints: true, lensCorrection: true, arts: ['off', 'star_light', 'pin_hole'], settings: false, lookNr: false, lookGrain: false, lookHw: true, halo: true },
  om3: { short: 'OM-3', hl: OM3.hl, sat: OM3.sat, wb: OM3.wb, mono: false, tints: false, lensCorrection: true, arts: OM3_ARTS, settings: true, lookNr: true, lookGrain: false, lookHw: false, halo: true },
};
