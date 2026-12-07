#!/usr/bin/env python3
"""Audit PEN-F 3101 section descriptors and FF tails."""
from __future__ import annotations

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN_PATH = ROOT / "analysis/penf_3101/00_0100_403a0020.decoded.bin"
BASE = 0x60021020
DESC_ADDR = 0x60026D7C  # 8 x {start, logical_src, dst}


def main() -> None:
    data = MAIN_PATH.read_bytes()
    tbl_off = DESC_ADDR - BASE
    secs = []
    for i in range(8):
        start, src, dst = struct.unpack_from("<III", data, tbl_off + i * 12)
        secs.append((i + 1, start, src, dst))

    print(f"PEN-F 3101 Main ({len(data):,} bytes, base 0x{BASE:08x})")
    print(f"{'Sec':>3}  {'Start':>10}  {'LogSrc':>10}  {'Dst':>10}  {'GapToNext':>10}  {'TailFF (before next)':>24}")
    for idx, (sid, start, src, dst) in enumerate(secs):
        nxt = secs[idx + 1][1] if idx + 1 < len(secs) else BASE + len(data)
        gap = nxt - start
        # Scan backwards from next section start for FF run
        end_off = min(nxt - BASE, len(data))
        pos = end_off
        while pos > (start - BASE) and data[pos - 1] == 0xFF:
            pos -= 1
        ff_start = BASE + pos
        ff_len = (BASE + end_off) - ff_start
        print(f"{sid:>3}  0x{start:08x}  0x{src:08x}  0x{dst:08x}  {gap:>10,}  0x{ff_start:08x} ({ff_len:>7,} B)")


if __name__ == "__main__":
    main()
