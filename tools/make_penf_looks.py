#!/usr/bin/env python3
"""Generate a Caduceus v4 LOOKS.BIN for Olympus PEN-F (C:\\PENFMOD\\LOOKS.BIN)
from Caduceus's official Standard 1.3 film simulation pack.

Default slots:
  COLOR 1 = Kodachrome64
  COLOR 2 = Portra 400
  COLOR 3 = CineStill800

Usage:
  python3 tools/make_penf_looks.py
  python3 tools/make_penf_looks.py --looks "Velvia,Classic Neg,CineStill800"
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EP7_PACK = ROOT / "reference/caduceus-ep7/webapp/src/data/packs/standard-1.3.json"
EP7_LOOKS_TOOL = ROOT / "reference/caduceus-ep7/tools/ep7_looks_bin.py"
DEFAULT_OUT = ROOT / "generated/caduceus_v01/card/PENFMOD/LOOKS.BIN"

CURVES = ("standard", "auto", "pale", "light", "pop", "flat", "log")


def load_ep7_looks_mod():
    sys.path.insert(0, str(EP7_LOOKS_TOOL.parent))
    spec = importlib.util.spec_from_file_location("ep7_looks_bin", EP7_LOOKS_TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_v4_from_pack(look_names: list[str], out_path: Path) -> bytes:
    pack = json.loads(EP7_PACK.read_text())
    by_name = {item["name"]: item for item in pack["looks"]}

    ep7_mod = load_ep7_looks_mod()
    n = len(look_names)
    assert 1 <= n <= 32

    v3_recs = bytearray()
    ext_recs = bytearray()

    for name in look_names:
        if name not in by_name:
            avail = ", ".join(by_name.keys())
            raise SystemExit(f"Unknown look {name!r}. Available: {avail}")
        item = by_name[name]
        rec = bytearray(64)
        # Canonical v3 class=0 (colour), slot_mask=1 (COLOR), name at +48..+63
        rec[45] = 0
        rec[46] = 1
        ascii_name = name.encode("ascii")[:15]
        rec[48 : 48 + len(ascii_name)] = ascii_name
        v3_recs.extend(rec)

        ext = bytearray(16)
        curve = item.get("curve")
        ext[0] = (CURVES.index(curve) + 1) if curve in CURVES else 0
        mat = item.get("matrix", [0, 0, 0, 0, 0, 0])
        assert len(mat) == 6
        for j, v in enumerate(mat):
            assert -64 <= v <= 64
            ext[1 + j] = v & 0xFF
        ext_recs.extend(ext)

    ext_crc = zlib.crc32(ext_recs) & 0xFFFFFFFF
    hdr = bytearray(ep7_mod.header(n, crc=0, ext_crc=ext_crc))
    v3_part = bytes(hdr) + bytes(v3_recs)
    crc = zlib.crc32(v3_part[:16] + v3_part[20:]) & 0xFFFFFFFF
    struct.pack_into("<I", hdr, 16, crc)

    blob = bytes(hdr) + bytes(v3_recs) + bytes(ext_recs)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(blob)
    return blob


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--looks", default="Kodachrome64,Portra 400,CineStill800", help="Comma-separated look names from standard-1.3.json (up to 3 for COLOR1..3)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()

    look_names = [s.strip() for s in args.looks.split(",") if s.strip()]
    blob = build_v4_from_pack(look_names, args.out)

    # 1. Verify with upstream Caduceus ep7_looks_bin.py --check
    ep7_mod = load_ep7_looks_mod()
    errs = ep7_mod.check_file(blob)
    assert not errs, f"ep7_looks_bin check_file failed: {errs}"

    # 2. Verify with our PEN-F v0.2 firmware in MN103 emulator (read-only image)
    sys.path.insert(0, str(ROOT / "patches/caduceus_v01"))
    import verify as penf_verify  # type: ignore

    patched = penf_verify.PATCHED_MAIN_PATH.read_bytes()
    out_emu = penf_verify.run_sd_with_file(patched, blob)
    pbuf = out_emu["pool_buf"]
    handle = out_emu["handle"]
    assert 1 <= handle <= 0x8501 and pbuf[0:4] == b"CDV1", f"Emulator load failed: handle={handle:#x}"
    print(f"Generated {args.out} ({len(blob)} B): looks={look_names}")
    print(f"  ep7_looks_bin --check: OK")
    print(f"  MN103 firmware load:   OK (handle=0x{handle:04x}, valid_mask=0b{pbuf[4]:03b}, count={pbuf[5]})")
    for idx, name in enumerate(look_names[:3]):
        mat = struct.unpack_from("<9h", pbuf, 16 + idx * 20)
        print(f"  COLOR {idx+1} ({name}): Q8 matrix = {mat}")


if __name__ == "__main__":
    main()
