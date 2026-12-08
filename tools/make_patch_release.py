#!/usr/bin/env python3
"""Create a copyright-clean sparse XOR patcher release archive for Caduceus PEN-F v0.3.1-alpha.

Reads locally built packages under generated/caduceus_v01/ and stock_firmware/,
generates caduceus_penf_v01.xpatch (XOR masks only, zero raw vendor firmware bytes),
round-trip verifies every generated package against exact SHA-256 checksums,
and writes caduceus-penf-v0.3.1-alpha-patcher.zip (+ .sha256).
"""
from __future__ import annotations

import hashlib
import json
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "generated/caduceus_v01"
REL_DIR = OUT_DIR / "release"

STOCK_PATH = ROOT / "stock_firmware/OLY_E_122_3101_0000_0000.BIN"
MAIN_OSD_PATH = OUT_DIR / "caduceus_penf_v01_main_osd.pkg.bin"
MAIN_ONLY_PATH = OUT_DIR / "caduceus_penf_v01_main_only.pkg.bin"
RESTORE_PATH = OUT_DIR / "restore_stock_main_osd.pkg.bin"
LOOKS_PATH = OUT_DIR / "card/PENFMOD/LOOKS.BIN"
BUILD_JSON_PATH = OUT_DIR / "build.json"
APPLY_SCRIPT = ROOT / "tools/apply_patch.py"

MAGIC = b"CPFP01\x00\x00"
RELEASE_TAG = "v0.3.1-alpha"
ZIP_NAME = f"caduceus-penf-{RELEASE_TAG}-patcher.zip"

README_PATCHER = """Caduceus for Olympus PEN-F (v0.3.1-alpha) — Local Firmware Patcher
=================================================================

WARNING:
  - Experimental pre-release: MN103 emulator-verified ONLY (with all firmware
    image sections mapped read-only), NOT yet tested on physical Olympus PEN-F
    hardware. Use at your own risk.
  - Target: Olympus PEN-F firmware 3.1 (build 3101) ONLY.
  - This archive contains NO OM Digital Solutions / Olympus firmware binaries.
    It applies a sparse XOR patch locally to your own copy of official PEN-F 3.1
    firmware (OLY_E_122_3101_0000_0000.BIN).

What's in v0.3.1-alpha (boot section-order hotfix + full hardware film suite):
  - Boot Section-Order Fix: ALL 8 Sec 2/3 trampolines (including wb_trampoline
    for all 14 WB sites, c11_trampoline, split_trampoline, wl_trampoline, and
    csel_trampoline) now live strictly inside verified 0-xref Sec 1..3 FF gaps
    with `(0xa1c58404) == 0xff` boot guard (verified across all 9 entry points
    with Sec 4/5/6/8 UNMAPPED in the MN103 emulator).
  - SD C:\\PENFMOD\\LOOKS.BIN v3/v4 loader (1024 B Class-1 uncached heap block,
    state handle in boot-zeroed .bss at 0xa1c58406, zero writes to image RAM,
    HLS_EVENT task-ID + SD MOUNT OK 0xF000 gates).
  - Per-Profile 3x3 Colour Mix (Q7xQ8 hardware matmul, row sums = 128).
  - Base Curve (7 hardware gamma rows: standard/auto/pale/light/pop/flat/log).
  - Split Toning (12-colour Shadows & Highlights, 10-bit RGB gamma bend).
  - Per-Profile WB Fine-Tune (A-B / G-M -7..+7 across 14 sites, off in CWB).
  - Hardware Film Grain (single-pass combiner 32, strength 1..3) + Hardware
    Bloom, Clarity & Tinted Halation (Soft Focus 0x80 + Combiner 11 weights).
  - Note: Aspect Ratio XPan (65:24 & 21:9) is planned for v0.4-alpha.

Requirements:
  - Python 3.8+ (no extra packages, no compiler toolchain required)
  - Official Olympus PEN-F 3.1 firmware: OLY_E_122_3101_0000_0000.BIN
    SHA-256: 77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c

How to build your local firmware files (1 command):
  python3 apply_patch.py /path/to/OLY_E_122_3101_0000_0000.BIN

Output (in ./caduceus_penf_output/):
  - sd_card_install/DCOLYMP/E1229999.BIN     Full Main + HSL OSD update (44,433,408 B)
  - sd_card_install/PENFMOD/LOOKS.BIN        Sample Caduceus v4 look pack (304 B)
  - sd_card_main_only/DCOLYMP/E1229999.BIN   Main-only update (21,364,736 B)
  - sd_card_restore_stock/DCOLYMP/E1229999.BIN  Exact stock 3.1 restore (44,433,408 B)

Flashing & Restoring (at your own risk):
  1. Format an SD card in the PEN-F, use a fully charged battery, and keep
     sd_card_restore_stock/DCOLYMP/E1229999.BIN safely on your computer.
  2. Copy sd_card_install/DCOLYMP/E1229999.BIN and sd_card_install/PENFMOD/LOOKS.BIN
     to the root of the SD card (E1229999.BIN must be the only file in DCOLYMP/).
     Safely eject the SD card.
  3. Camera OFF -> insert SD card -> hold OK + turn Power ON until LED lights -> release OK.
  4. Wait until the steady LED switches to a ~2 Hz blink (never power off while steady).
     Switch Power OFF and delete DCOLYMP/E1229999.BIN from the SD card on your computer.
  5. Power ON normally, wait 2-3 s, select COLOR 1 / 2 / 3, and half-press the shutter
     once to load PENFMOD/LOOKS.BIN.

To restore official stock 3.1 firmware:
  Copy sd_card_restore_stock/DCOLYMP/E1229999.BIN to DCOLYMP/E1229999.BIN on the SD card
  and repeat steps 3-4.

Full documentation & safety roadmap:
  https://github.com/Jezzman12/caduceus-penf
"""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_xor_runs(base: bytes, target: bytes, chunk_size: int = 65536) -> tuple[bytes, int, int]:
    """Fast chunk-skipped sparse XOR run encoder."""
    assert len(base) == len(target)
    n = len(base)
    out = bytearray()
    run_count = 0
    changed_bytes = 0

    pos = 0
    in_run = False
    run_start = 0
    run_buf = bytearray()

    while pos < n:
        end = min(pos + chunk_size, n)
        if not in_run and base[pos:end] == target[pos:end]:
            pos = end
            continue
        for i in range(pos, end):
            b = base[i] ^ target[i]
            if b:
                if not in_run:
                    in_run = True
                    run_start = i
                    run_buf = bytearray()
                run_buf.append(b)
                changed_bytes += 1
            elif in_run:
                out.extend(struct.pack("<II", run_start, len(run_buf)))
                out.extend(run_buf)
                run_count += 1
                in_run = False
        pos = end

    if in_run:
        out.extend(struct.pack("<II", run_start, len(run_buf)))
        out.extend(run_buf)
        run_count += 1

    return bytes(out), run_count, changed_bytes


def main() -> None:
    for p in (STOCK_PATH, MAIN_OSD_PATH, MAIN_ONLY_PATH, RESTORE_PATH, LOOKS_PATH, BUILD_JSON_PATH, APPLY_SCRIPT):
        if not p.is_file():
            sys.exit(f"Missing required file: {p}")

    stock = STOCK_PATH.read_bytes()
    main_osd = MAIN_OSD_PATH.read_bytes()
    main_only = MAIN_ONLY_PATH.read_bytes()
    restore = RESTORE_PATH.read_bytes()

    assert stock[: len(restore)] == restore, "Stock prefix != restore_stock_main_osd.pkg.bin"
    assert main_osd[: len(main_only)] == main_only, "main_osd prefix != main_only"

    runs_blob, run_count, changed_bytes = build_xor_runs(restore, main_osd)
    compressed = zlib.compress(runs_blob, level=9)

    meta = {
        "format": "caduceus-penf-xpatch-v1",
        "name": f"Caduceus PEN-F {RELEASE_TAG}",
        "target": "Olympus PEN-F 3.1 (build 3101)",
        "base": "oly_fw_analysis alpha-20261017 (HSL)",
        "stock_size": len(stock),
        "stock_sha256": sha256_bytes(stock),
        "restore_size": len(restore),
        "main_only_size": len(main_only),
        "run_count": run_count,
        "changed_bytes": changed_bytes,
        "outputs": {
            "main_osd_sha256": sha256_bytes(main_osd),
            "main_only_sha256": sha256_bytes(main_only),
            "restore_stock_sha256": sha256_bytes(restore),
        },
    }
    meta_bytes = json.dumps(meta, separators=(",", ":")).encode("utf-8")
    xpatch_bytes = MAGIC + struct.pack("<I", len(meta_bytes)) + meta_bytes + compressed

    REL_DIR.mkdir(parents=True, exist_ok=True)
    xpatch_path = REL_DIR / "caduceus_penf_v01.xpatch"
    xpatch_path.write_bytes(xpatch_bytes)

    zip_path = REL_DIR / ZIP_NAME
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.write(APPLY_SCRIPT, arcname="apply_patch.py")
        zf.write(xpatch_path, arcname="caduceus_penf_v01.xpatch")
        zf.write(LOOKS_PATH, arcname="PENFMOD/LOOKS.BIN")
        zf.write(BUILD_JSON_PATH, arcname="build.json")
        zf.writestr("README-PATCHER.txt", README_PATCHER)

    zip_sha = sha256_bytes(zip_path.read_bytes())
    sha_path = REL_DIR / f"{ZIP_NAME}.sha256"
    sha_path.write_text(f"{zip_sha}  {ZIP_NAME}\n")

    # End-to-end round-trip verification: unzip into a clean temp dir and run apply_patch.py
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        unpack_dir = tmp_dir / "unpacked"
        out_dir = tmp_dir / "out"
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(unpack_dir)
        res = subprocess.run(
            [sys.executable, str(unpack_dir / "apply_patch.py"), str(STOCK_PATH), "--out", str(out_dir)],
            capture_output=True,
            text=True,
            check=True,
        )
        print(res.stdout.strip())
        assert (out_dir / "sd_card_install/DCOLYMP/E1229999.BIN").read_bytes() == main_osd
        assert (out_dir / "sd_card_main_only/DCOLYMP/E1229999.BIN").read_bytes() == main_only
        assert (out_dir / "sd_card_restore_stock/DCOLYMP/E1229999.BIN").read_bytes() == restore
        assert (out_dir / "sd_card_install/PENFMOD/LOOKS.BIN").read_bytes() == LOOKS_PATH.read_bytes()

    print("\n=== Patch Release Summary ===")
    print(f"xpatch: {xpatch_path} ({len(xpatch_bytes):,} bytes, {run_count} runs, {changed_bytes} changed bytes)")
    print(f"zip:    {zip_path} ({zip_path.stat().st_size:,} bytes)")
    print(f"sha256: {zip_sha}")


if __name__ == "__main__":
    main()
