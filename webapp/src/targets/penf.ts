// Olympus PEN-F with Caduceus v0.6.1+: PENFMOD/LOOKS.BIN (PFCR v1, up to 29 colour + 10 B&W looks).
import { encodePenfPfcr, validatePenfLook } from '../penf_pfcr';
import type { Target } from './types';

export const penf: Target = {
  id: 'penf-caduceus',
  label: 'Olympus PEN-F (Caduceus)',
  status: 'ready',
  note: 'PENFMOD/LOOKS.BIN (PFCR v1) for Color Creator (CRT): up to 29 colour looks (Hue 1..29) and 10 monochrome looks (Vivid -4, Hue 1..10). Includes 12-sector HSL (±7), WB shift, base curve, 3x3 colour/B&W matrix, split toning, per-look grain, and glow/halation/clarity.',
  supports(look) {
    const p = validatePenfLook(look);
    return p.length ? p[0].message : true;
  },
  export: (pack) => [{ name: 'PENFMOD/LOOKS.BIN', data: encodePenfPfcr(pack) }],
};
