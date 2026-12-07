#!/usr/bin/env python3
"""Apply a Caduceus PEN-F sparse XOR patch (.xpatch) to official stock PEN-F 3.1 firmware.

Zero external dependencies (Python 3.8+ standard library only).
No OM Digital Solutions / Olympus firmware bytes are bundled with this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import struct
import sys
import zlib
from pathlib import Path

MAGIC = b"CPFP01\x00\x00"


def sha256_bytes(data: bytes | bytearray | memoryview) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


def parse_xpatch(raw: bytes) -> tuple[dict, bytes]:
    if len(raw) < 12 or raw[:8] != MAGIC:
        raise ValueError("Invalid patch file (bad magic header)")
    meta_len = struct.unpack_from("<I", raw, 8)[0]
    if 12 + meta_len > len(raw):
        raise ValueError("Truncated patch metadata")
    meta = json.loads(raw[12 : 12 + meta_len].decode("utf-8"))
    payload = zlib.decompress(raw[12 + meta_len :])
    return meta, payload


def apply_xor_runs(base: bytearray, runs_blob: bytes) -> None:
    pos = 0
    end = len(runs_blob)
    limit = len(base)
    while pos < end:
        if pos + 8 > end:
            raise ValueError("Corrupt patch stream (truncated run header)")
        off, length = struct.unpack_from("<II", runs_blob, pos)
        pos += 8
        if pos + length > end or off + length > limit:
            raise ValueError(f"Corrupt patch run at offset 0x{off:x} (len {length})")
        chunk = runs_blob[pos : pos + length]
        pos += length
        for i in range(length):
            base[off + i] ^= chunk[i]


def write_verified(path: Path, data: bytes | bytearray, expect_sha: str) -> None:
    actual = sha256_bytes(data)
    if actual != expect_sha:
        raise RuntimeError(
            f"Verification FAILED for {path.name}:\n"
            f"  expected: {expect_sha}\n"
            f"  actual:   {actual}"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"  [OK] {path} ({len(data):,} bytes, SHA-256 {actual[:16]}...)")


def main() -> None:
    here = Path(__file__).resolve().parent
    default_patch = here / "caduceus_penf_v01.xpatch"

    parser = argparse.ArgumentParser(
        description="Build Caduceus PEN-F firmware packages locally from official stock PEN-F 3.1 firmware."
    )
    parser.add_argument(
        "stock_firmware",
        type=Path,
        help="Path to official OLY_E_122_3101_0000_0000.BIN",
    )
    parser.add_argument(
        "--patch",
        type=Path,
        default=default_patch,
        help=f"Path to .xpatch file (default: {default_patch.name})",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("caduceus_penf_output"),
        help="Output directory (default: ./caduceus_penf_output)",
    )
    args = parser.parse_args()

    if not args.stock_firmware.is_file():
        sys.exit(f"Error: stock firmware not found: {args.stock_firmware}")
    if not args.patch.is_file():
        sys.exit(f"Error: patch file not found: {args.patch}")

    meta, runs_blob = parse_xpatch(args.patch.read_bytes())

    print(f"Patch: {meta['name']} ({meta['target']})")
    print(f"Reading stock firmware: {args.stock_firmware}")
    stock = args.stock_firmware.read_bytes()

    actual_stock_sha = sha256_bytes(stock)
    if len(stock) != meta["stock_size"] or actual_stock_sha != meta["stock_sha256"]:
        sys.exit(
            "Error: Stock firmware does not match Olympus PEN-F 3.1 (build 3101)!\n"
            f"  Expected size:   {meta['stock_size']:,} bytes\n"
            f"  Actual size:     {len(stock):,} bytes\n"
            f"  Expected SHA256: {meta['stock_sha256']}\n"
            f"  Actual SHA256:   {actual_stock_sha}\n"
            "Do NOT use firmware from any other camera body or version."
        )
    print(f"  [OK] Stock PEN-F 3.1 verified (SHA-256 {actual_stock_sha[:16]}...)")

    restore_len = meta["restore_size"]
    main_only_len = meta["main_only_size"]

    restore_buf = stock[:restore_len]
    patched_buf = bytearray(restore_buf)
    apply_xor_runs(patched_buf, runs_blob)
    main_only_buf = bytes(patched_buf[:main_only_len])

    out = args.out.resolve()
    print(f"Writing verified packages to: {out}")

    write_verified(
        out / "sd_card_install" / "DCOLYMP" / "E1229999.BIN",
        patched_buf,
        meta["outputs"]["main_osd_sha256"],
    )
    write_verified(
        out / "sd_card_main_only" / "DCOLYMP" / "E1229999.BIN",
        main_only_buf,
        meta["outputs"]["main_only_sha256"],
    )
    write_verified(
        out / "sd_card_restore_stock" / "DCOLYMP" / "E1229999.BIN",
        restore_buf,
        meta["outputs"]["restore_stock_sha256"],
    )

    sample_looks = here / "PENFMOD" / "LOOKS.BIN"
    if sample_looks.is_file():
        dst_looks = out / "sd_card_install" / "PENFMOD" / "LOOKS.BIN"
        dst_looks.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(sample_looks, dst_looks)
        print(f"  [OK] {dst_looks} ({dst_looks.stat().st_size} bytes, sample LOOKS.BIN v4)")

    print(
        "\nDone! All SHA-256 checksums matched.\n"
        "WARNING: Experimental MN103 emulator-verified build — NOT yet tested on physical PEN-F hardware.\n"
        "Keep sd_card_restore_stock/DCOLYMP/E1229999.BIN safe on your computer before flashing."
    )


if __name__ == "__main__":
    main()
