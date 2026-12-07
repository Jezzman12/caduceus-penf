#!/usr/bin/env python3
"""Cross-reference finder for the decoded PEN-F 3.1 (build 3101) main image (MN103/AM33).
Adapted from Caduceus E-P7 (cakelesscoder/caduceus-ep7, Apache-2.0).

Usage: tools/penf_xref.py [--short] ADDR [ADDR ...]
"""
import argparse
import pathlib
import struct

BASE = 0x60021020
IMG = pathlib.Path(__file__).resolve().parent.parent / "analysis/penf_3101/00_0100_403a0020.decoded.bin"


def scan_pure(data: bytes, targets: list[int], short: bool = False):
    n = len(data)
    out = {t: [] for t in targets}
    tset = set(targets)
    # 1. abs32 via bytes.find for each target (very fast in C!)
    for t in targets:
        needle = struct.pack("<I", t)
        pos = 0
        while True:
            idx = data.find(needle, pos)
            if idx == -1:
                break
            out[t].append(("abs32", idx + BASE))
            pos = idx + 1

    # 2. call/jmp rel16/rel32 scan
    mv = memoryview(data)
    for op, kind, size, disp_off in [
        (b"\xcd", "call16", 2, 1),
        (b"\xdd", "call32", 4, 1),
        (b"\xcc", "jmp16", 2, 1),
        (b"\xdc", "jmp32", 4, 1),
        (b"\xfa\xff", "calls16", 2, 2),
        (b"\xfc\xff", "calls32", 4, 2),
    ]:
        pos = 0
        end = n - disp_off - size
        fmt = "<h" if size == 2 else "<i"
        while True:
            idx = data.find(op, pos, end)
            if idx == -1:
                break
            disp = struct.unpack_from(fmt, mv, idx + disp_off)[0]
            tgt = (BASE + idx + disp) & 0xFFFFFFFF
            if tgt in tset:
                out[tgt].append((kind, BASE + idx))
            pos = idx + 1

    if short:
        for t in targets:
            lo = max(0, (t - BASE) - 130)
            hi = min(n - 2, (t - BASE) + 130)
            for idx in range(lo, hi):
                b0 = data[idx]
                if 0xC0 <= b0 <= 0xCA:
                    d8 = data[idx + 1]
                    if d8 >= 0x80:
                        d8 -= 256
                    if ((BASE + idx + d8) & 0xFFFFFFFF) == t:
                        out[t].append(("b8", BASE + idx))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--short", action="store_true")
    ap.add_argument("addr", nargs="+")
    a = ap.parse_args()
    data = IMG.read_bytes()
    ts = [int(x, 16) for x in a.addr]
    res = scan_pure(data, ts, a.short)
    for t in ts:
        hits = ", ".join(f"{k}@{w:#x}" for k, w in sorted(res[t], key=lambda r: r[1]))
        print(f"{t:#010x}: {hits or '-'}")


if __name__ == "__main__":
    main()
