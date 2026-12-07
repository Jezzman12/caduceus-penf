#!/usr/bin/env python3
"""Build Stage 2 (stock restore) and Stage 3 (harmless OSD 'Firmware' -> 'FIRMWARE' probe)
for Olympus PEN-F 3.1 build 3101.

Outputs are written with .pkg.bin suffixes (never SD-loadable E122*.BIN names) into generated/.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "reference/oly_fw_analysis/tools"))
import oly_container  # type: ignore

STOCK_PATH = ROOT / "stock_firmware/OLY_E_122_3101_0000_0000.BIN"
EXPECT_STOCK_SHA256 = "77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c"
OUT_DIR = ROOT / "generated/safety_stage2_stage3"

# Verified in PEN-F 3101 OSD (0x101): osd[8] is English, "Firmware\0" (UTF-16LE) at 0x81d624
OSD_EDIT_OFFSET = 0x81D624
OSD_EXPECT = "Firmware\x00".encode("utf-16le")
OSD_NEW = "FIRMWARE\x00".encode("utf-16le")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def main() -> None:
    if not STOCK_PATH.exists():
        raise SystemExit(f"Missing stock firmware: {STOCK_PATH}")
    stock_bytes = STOCK_PATH.read_bytes()
    stock_hash = sha256_bytes(stock_bytes)
    assert stock_hash == EXPECT_STOCK_SHA256, f"Stock SHA-256 mismatch: {stock_hash}"

    blocks = oly_container.parse(stock_bytes)
    assert len(blocks) == 4, f"Expected 4 components, got {len(blocks)}"
    main_blk, osd_blk = blocks[0], blocks[1]
    assert main_blk.kind == 0x100 and osd_blk.kind == 0x101

    # Stage 2: stock restore (main + OSD)
    stock_main_osd = oly_container.reconstruct([main_blk, osd_blk])
    # Stage 3: OSD-only stock restore
    stock_osd_only = oly_container.reconstruct([osd_blk])

    # Stage 3: OSD-only harmless probe ("Firmware" -> "FIRMWARE")
    orig_osd_dec = osd_blk.payload
    osd_dec = bytearray(orig_osd_dec)
    actual = bytes(osd_dec[OSD_EDIT_OFFSET : OSD_EDIT_OFFSET + len(OSD_EXPECT)])
    assert actual == OSD_EXPECT, f"Unexpected OSD bytes at 0x{OSD_EDIT_OFFSET:x}: {actual!r}"
    osd_dec[OSD_EDIT_OFFSET : OSD_EDIT_OFFSET + len(OSD_NEW)] = OSD_NEW

    # Verify exact diff count
    diff_bytes = sum(1 for a, b in zip(orig_osd_dec, osd_dec) if a != b)
    assert diff_bytes == 7, f"Expected exactly 7 changed bytes ('irmware' -> 'IRMWARE'), got {diff_bytes}"

    patched_osd_blk = oly_container.replace_payload(osd_blk, bytes(osd_dec))
    patched_osd_pkg = oly_container.reconstruct([patched_osd_blk])

    # Re-parse & validate patched package
    reparsed = oly_container.parse(patched_osd_pkg)
    assert len(reparsed) == 1 and reparsed[0].kind == 0x101
    b0 = reparsed[0]
    assert ((oly_container.sum32(b0.header) + oly_container.sum32(b0.payload) + oly_container.sum32(b0.trailer)) & 0xFFFFFFFF) == 0, "Patched OSD checksum invalid!"
    assert b0.payload == bytes(osd_dec)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p_restore_all = OUT_DIR / "stage2_restore_main_osd.pkg.bin"
    p_restore_osd = OUT_DIR / "stage3_restore_osd_only.pkg.bin"
    p_probe_osd = OUT_DIR / "stage3_probe_osd_FIRMWARE.pkg.bin"

    p_restore_all.write_bytes(stock_main_osd)
    p_restore_osd.write_bytes(stock_osd_only)
    p_probe_osd.write_bytes(patched_osd_pkg)

    summary = {
        "stock_sha256": stock_hash,
        "outputs": {
            p_restore_all.name: {"bytes": len(stock_main_osd), "sha256": sha256_bytes(stock_main_osd)},
            p_restore_osd.name: {"bytes": len(stock_osd_only), "sha256": sha256_bytes(stock_osd_only)},
            p_probe_osd.name: {"bytes": len(patched_osd_pkg), "sha256": sha256_bytes(patched_osd_pkg), "changed_payload_bytes": diff_bytes},
        },
    }
    (OUT_DIR / "build_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
