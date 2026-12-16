#!/usr/bin/env python3
"""Generate a Caduceus PFCR v1 LOOKS.BIN for Olympus PEN-F CRT mode (C:\\PENFMOD\\LOOKS.BIN).

Maps the Color Creator (CRT) dial natively to 39 film simulations:
  - Color Hue 1..29 (Vivid != -4): 29 color film stocks from Official Standard 1.3 pack
  - B&W   Hue 1..10 (Vivid == -4): 10 monochrome film stocks with RGB channel mixer + grain/curve
  - Hue 0 stays stock Color Creator pass-through.

Record format (112 B, header 64 B, magic 'PFCR' v1, max 39 records = 4,432 B <= 8,192 B Class-2 heap):
  Header (64 B):
    +0..3   'PFCR' (0x52434650)
    +4..5   u16 version = 1
    +6..7   u16 hdr_len = 64
    +8..9   u16 rec_len = 112
    +10     u8  color_count (0..29)
    +11     u8  bw_count (0..10)
    +12..15 u32 payload_len (total_recs * 112)
    +16..19 u32 crc32 (zlib over bytes 0..15 + 20..end)
    +20..21 u16 total_recs (1..39; 29 + bw_count when bw_count > 0)
    +22..63 zero

  Record (112 B):
    +0      u8  flags (0x01 mix, 0x02 curve, 0x04 split, 0x08 hsl12, 0x10 grain, 0x20 c11, 0x40 named, 0x80 valid)
    +1      u8  curve_id (0..7)
    +2      u8  split_sh (((s4_str & 0xF) << 4) | (color & 0xF))
    +3      u8  split_hl
    +4      u8  grain (0..3)
    +5      u8  effect_type (0=off, 1=bloom, 2=halation, 3=clarity)
    +6      u8  effect_str (0..5)
    +7      u8  effect_tint (0..4)
    +8..25  s16 mat[9] (Q8 3x3 row-major matrix, row sums = 256)
    +26..37 s8  sat[12] (-7..+7, OES order 0..11)
    +38..49 s8  hue[12] (-7..+7, OES order 0..11)
    +50..61 s8  light[12] (-7..+7, OES order 0..11)
    +62     s8  wb_a (-7..+7, Amber-Blue WB shift)
    +63     s8  wb_g (-7..+7, Green-Magenta WB shift)
    +64..79 char ascii_name[16] (up to 15 printable ASCII + NUL)
    +80..111 u16 utf16_label[16] (up to 15 chars UTF-16LE + NUL)
"""
from __future__ import annotations

import argparse
import json
import struct
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EP7_PACK = ROOT / "reference/caduceus-ep7/webapp/src/data/packs/standard-1.3.json"
DEFAULT_OUT = ROOT / "generated/caduceus_crt/card/PENFMOD/LOOKS.BIN"

MAGIC = b"PFCR"
VERSION = 1
HDR_LEN = 64
REC_LEN = 112
MAX_COLOR = 29
MAX_BW = 10
MAX_RECS = MAX_COLOR + MAX_BW

CURVES = ("standard", "auto", "pale", "light", "pop", "flat", "log")
GRAIN_MAP = {None: 0, "off": 0, "fine": 1, "film": 2, "heavy": 3, "strong": 3}
EFF_MAP = {None: 0, "bloom": 1, "halation": 2, "clarity": 3}
TINT_MAP = {None: 0, "none": 0, "red": 1, "amber": 2, "warm": 3, "cool": 4}

# 10 B&W stocks triggered at Vivid == -4, Hue == 1..10 (E-M5 II inspired lineup)
# rgb_q7 sums to 128; encoded as identical 3 rows in Q8 (2 * rgb_q7, row sum = 256).
DEFAULT_BW_LOOKS = [
    {"name": "Acros",       "rgb_q7": (26, 86, 16), "curve": "standard", "grain": "fine",  "split": None,                             "effect": None},
    {"name": "Tri-X 400",   "rgb_q7": (56, 64,  8), "curve": "pop",      "grain": "film",  "split": None,                             "effect": None},
    {"name": "HP5 Plus",    "rgb_q7": (38, 75, 15), "curve": "auto",     "grain": "film",  "split": None,                             "effect": None},
    {"name": "Tri-X Push",  "rgb_q7": (64, 56,  8), "curve": "pop",      "grain": "heavy", "split": None,                             "effect": None},
    {"name": "Pan F 50",    "rgb_q7": (40, 74, 14), "curve": "pop",      "grain": "off",   "split": None,                             "effect": {"type": "clarity", "strength": 2}},
    {"name": "Delta 3200",  "rgb_q7": (44, 70, 14), "curve": "auto",     "grain": "heavy", "split": {"sh_color": 1, "sh": 1},         "effect": None},
    {"name": "Double-X",    "rgb_q7": (48, 70, 10), "curve": "standard", "grain": "film",  "split": {"sh_color": 8, "sh": 1},         "effect": None},
    {"name": "T-Max 400",   "rgb_q7": (38, 76, 14), "curve": "standard", "grain": "fine",  "split": None,                             "effect": {"type": "clarity", "strength": 1}},
    {"name": "Ortho 80",    "rgb_q7": (14, 62, 52), "curve": "pop",      "grain": "fine",  "split": {"sh_color": 7, "sh": 1},         "effect": None},
    {"name": "Infrared BW", "rgb_q7": (96, 26,  6), "curve": "pop",      "grain": "film",  "split": None,                             "effect": {"type": "bloom", "strength": 2}},
]


def pack_split(color: int, strength: int) -> int:
    if not strength:
        return 0
    assert 0 <= color <= 11 and -5 <= strength <= 5
    return ((strength & 0xF) << 4) | (color & 0xF)


def matrix6_to_q8_9(mat6: list[int]) -> list[int]:
    assert len(mat6) == 6
    for v in mat6:
        assert -64 <= v <= 64, f"matrix elem out of range: {v}"
    m0, m1, m2, m3, m4, m5 = mat6
    return [
        256 - 2 * (m0 + m1), 2 * m0, 2 * m1,
        2 * m2, 256 - 2 * (m2 + m3), 2 * m3,
        2 * m4, 2 * m5, 256 - 2 * (m4 + m5),
    ]


def bw_rgb_to_q8_9(rgb_q7: tuple[int, int, int]) -> list[int]:
    assert sum(rgb_q7) == 128, f"B&W weights must sum to 128, got {rgb_q7}"
    row = [2 * rgb_q7[0], 2 * rgb_q7[1], 2 * rgb_q7[2]]
    return row * 3


def encode_pfcr_record(spec: dict, lcd_label: str) -> bytes:
    """Encode a 112-byte PFCR v1 record."""
    rec = bytearray(REC_LEN)
    if not spec or spec.get("inactive"):
        return bytes(rec)

    flags = 0x80  # valid active slot

    # Curve (+1)
    curve = spec.get("curve")
    if isinstance(curve, int):
        curve_id = curve
    elif curve in CURVES:
        curve_id = CURVES.index(curve) + 1
    else:
        curve_id = 0
    if 1 <= curve_id <= 7:
        rec[1] = curve_id
        flags |= 0x02

    # Split toning (+2, +3)
    sh = spec.get("split_sh")
    hl = spec.get("split_hl")
    if sh is None and hl is None and isinstance(spec.get("split"), dict):
        sp = spec["split"]
        sh = pack_split(int(sp.get("sh_color", 0)), int(sp.get("sh", 0)))
        hl = pack_split(int(sp.get("hl_color", 0)), int(sp.get("hl", 0)))
    sh = (sh or 0) & 0xFF
    hl = (hl or 0) & 0xFF
    rec[2] = sh
    rec[3] = hl
    if sh or hl:
        flags |= 0x04

    # Grain (+4)
    grain_val = spec.get("grain", 0)
    grain = grain_val if isinstance(grain_val, int) else GRAIN_MAP[grain_val]
    if 1 <= grain <= 3:
        rec[4] = grain
        flags |= 0x10

    # Combiner 11 effect (+5..+7)
    eff_type = spec.get("effect_type")
    eff_str = spec.get("effect_str")
    eff_tint = spec.get("effect_tint", 0)
    if eff_type is None and isinstance(spec.get("effect"), dict):
        ef = spec["effect"]
        eff_type = EFF_MAP[ef.get("type")]
        eff_str = int(ef.get("strength", 0))
        eff_tint = TINT_MAP[ef.get("tint")]
    eff_type = eff_type or 0
    eff_str = eff_str or 0
    eff_tint = eff_tint or 0
    if 1 <= eff_type <= 3 and 1 <= eff_str <= 5:
        rec[5] = eff_type
        rec[6] = eff_str
        rec[7] = eff_tint if 0 <= eff_tint <= 4 else 0
        flags |= 0x20

    # 3x3 matrix (+8..25)
    mat9 = spec.get("mat9")
    if mat9 is None:
        if "rgb_q7" in spec:
            mat9 = bw_rgb_to_q8_9(tuple(spec["rgb_q7"]))
        elif "matrix" in spec and spec["matrix"] is not None:
            mat9 = matrix6_to_q8_9(list(spec["matrix"]))
    if mat9 is not None:
        assert len(mat9) == 9
        if any(mat9) and mat9 != [256, 0, 0, 0, 256, 0, 0, 0, 256]:
            struct.pack_into("<9h", rec, 8, *mat9)
            flags |= 0x01

    # 12-sector HSL (+26..61)
    sat = [int(v) for v in spec.get("sat", [0] * 12)]
    hue = [int(v) for v in spec.get("hue", [0] * 12)]
    light = [int(v) for v in spec.get("light", [0] * 12)]
    assert len(sat) == 12 and len(hue) == 12 and len(light) == 12
    for v in sat + hue + light:
        assert -7 <= v <= 7, f"HSL out of range -7..7: {v}"
    if any(sat) or any(hue) or any(light):
        struct.pack_into("<12b12b12b", rec, 26, *sat, *hue, *light)
        flags |= 0x08

    # Per-preset White Balance (+62 wb_a, +63 wb_g, clamped -7..+7)
    wb = spec.get("wb")
    if isinstance(wb, dict):
        wb_a = max(-7, min(7, int(wb.get("a_b", 0) or 0)))
        wb_g = max(-7, min(7, int(wb.get("g_m", 0) or 0)))
    else:
        wb_a = max(-7, min(7, int(spec.get("wb_a", 0) or 0)))
        wb_g = max(-7, min(7, int(spec.get("wb_g", 0) or 0)))
    struct.pack_into("<bb", rec, 62, wb_a, wb_g)

    # ASCII name (+64..79) & UTF-16LE LCD label (+80..111)
    ascii_name = str(spec.get("name", "")).strip()
    if ascii_name:
        ab = ascii_name.encode("ascii")[:15]
        rec[64 : 64 + len(ab)] = ab
        lb = lcd_label[:15].encode("utf-16le")
        assert len(lb) <= 30
        rec[80 : 80 + len(lb)] = lb
        flags |= 0x40

    rec[0] = flags
    return bytes(rec)


def build_pfcr(color_specs: list[dict], bw_specs: list[dict]) -> bytes:
    assert 0 <= len(color_specs) <= MAX_COLOR
    assert 0 <= len(bw_specs) <= MAX_BW
    color_count = len(color_specs)
    bw_count = len(bw_specs)
    assert color_count > 0 or bw_count > 0

    total_recs = (MAX_COLOR + bw_count) if bw_count > 0 else color_count
    assert 1 <= total_recs <= MAX_RECS

    body = bytearray()
    for i in range(MAX_COLOR if bw_count > 0 else color_count):
        if i < color_count:
            sp = color_specs[i]
            lbl = sp.get("lcd_label") or f"{i + 1:02d}:{sp['name']}"
            body.extend(encode_pfcr_record(sp, lbl))
        else:
            body.extend(bytes(REC_LEN))

    for j in range(bw_count):
        sp = bw_specs[j]
        # Monochrome requires zeroed chroma leakage via sat = [-7]*12 alongside monochrome 3x3 mat
        bw_sp = dict(sp)
        bw_sp.setdefault("sat", [-7] * 12)
        bw_sp.setdefault("hue", [0] * 12)
        bw_sp.setdefault("light", [0] * 12)
        prefix = "B0:" if j == 9 else f"B{j + 1}:"
        lbl = bw_sp.get("lcd_label") or f"{prefix}{bw_sp['name']}"
        body.extend(encode_pfcr_record(bw_sp, lbl))

    assert len(body) == total_recs * REC_LEN

    hdr = bytearray(HDR_LEN)
    hdr[0:4] = MAGIC
    struct.pack_into("<HHHBBIIH", hdr, 4, VERSION, HDR_LEN, REC_LEN, color_count, bw_count, len(body), 0, total_recs)
    tmp = bytes(hdr) + bytes(body)
    crc = zlib.crc32(tmp[:16] + tmp[20:]) & 0xFFFFFFFF
    struct.pack_into("<I", hdr, 16, crc)
    return bytes(hdr) + bytes(body)


def check_pfcr(blob: bytes) -> dict:
    assert len(blob) >= HDR_LEN + REC_LEN
    magic, ver, hlen, rlen, cc, bc, plen, crc, tot = struct.unpack_from("<4sHHHBBIIH", blob, 0)
    assert magic == MAGIC, f"Bad magic: {magic!r}"
    assert ver == VERSION and hlen == HDR_LEN and rlen == REC_LEN
    assert 0 <= cc <= MAX_COLOR and 0 <= bc <= MAX_BW and 1 <= tot <= MAX_RECS
    assert len(blob) == HDR_LEN + tot * REC_LEN and plen == tot * REC_LEN
    calc_crc = zlib.crc32(blob[:16] + blob[20:]) & 0xFFFFFFFF
    assert calc_crc == crc, f"CRC mismatch: 0x{calc_crc:08x} != 0x{crc:08x}"
    return {"color_count": cc, "bw_count": bc, "total_recs": tot, "bytes": len(blob), "crc32": crc}


def build_default_39_looks() -> tuple[list[dict], list[dict]]:
    pack = json.loads(EP7_PACK.read_text())
    color_specs = [item for item in pack["looks"] if item.get("kind") == "colour"]
    assert len(color_specs) == 29, f"Expected 29 color looks, got {len(color_specs)}"
    return color_specs, DEFAULT_BW_LOOKS


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    colors, bws = build_default_39_looks()
    blob = build_pfcr(colors, bws)
    info = check_pfcr(blob)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(blob)

    print(f"Generated {args.out} ({info['bytes']} B, CRC32=0x{info['crc32']:08x}): {info['color_count']} Color + {info['bw_count']} B&W = {info['total_recs']} slots")
    for idx in range(info["color_count"]):
        off = HDR_LEN + idx * REC_LEN
        fl = blob[off]
        wba, wbg = struct.unpack_from("<bb", blob, off + 62)
        lbl = blob[off + 80 : off + 112].decode("utf-16le").split("\x00", 1)[0]
        print(f"  Hue {idx+1:2d}: flags=0x{fl:02x} wb=({wba:+d},{wbg:+d}) label={lbl!r}")
    for j in range(info["bw_count"]):
        off = HDR_LEN + (MAX_COLOR + j) * REC_LEN
        fl = blob[off]
        lbl = blob[off + 80 : off + 112].decode("utf-16le").split("\x00", 1)[0]
        mat = struct.unpack_from("<3h", blob, off + 8)
        print(f"  Vivid=-4 Hue {j+1:2d}: flags=0x{fl:02x} rgb_q8={mat} label={lbl!r}")


if __name__ == "__main__":
    main()
