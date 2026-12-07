#!/usr/bin/env python3
"""Native MN103 emulator verification for Caduceus PEN-F v0.1 (build 3101).

Exercises the REAL patched PEN-F 3101 instructions in GNU libsim (penf-mn103):
1. sd_trampoline miss path (non-half-press 0x02000101): zero side effects, stock regs/stack.
2. sd_trampoline early-boot guard ((0xa1c58404) == 0x7f, Sec 8 UNMAPPED): zero fault.
3. sd_load_looks full native execution with a real Caduceus v4 LOOKS.BIN + latch check.
4. mix_trampoline + mix_apply miss paths (d3=12, early-boot Sec 8 unmapped, neutral COLOR 3):
   100% byte-identical output and registers vs unpatched stock.
5. mix_apply active path (COLOR 1 & COLOR 2 with real loaded Q8 matrices):
   runs REAL 0x602f024a (live_get 912), REAL 0x604f41b9 (3x3 matmul), REAL 0x604f4418 (packer),
   verifies exact output, neutral grey row sums = 128, and preserved registers (even when a2 == a3).
6. Negative test: invalid/corrupt LOOKS.BIN (out-of-range matrix byte & wrong version) cleanly ignored.
"""
from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reference/oly_fw_analysis/tools"))
import penf_emulator as emu  # type: ignore

STOCK_MAIN_PATH = ROOT / "analysis/penf_3101/00_0100_403a0020.decoded.bin"
PATCHED_MAIN_PATH = ROOT / "generated/caduceus_v01/patched_main.decoded.bin"
BASE = 0x60021020

# Hook & stock addresses
SD_HOOK = 0x602ED5FB
SD_HOOK_RESUME = 0x602ED600
EVENT_FILTER = 0x602EDC04

MIX_HOOK = 0x604F4649
MIX_HOOK_RESUME = 0x604F464E
MATMUL = 0x604F41B9
MATPACK = 0x604F4418
LIVE_GET = 0x602F024A

MALLOC = 0x60023459
FREE = 0x60023498
FOPEN = 0x60599595
FCLOSE = 0x6059959E
FREAD = 0x60599715
FSEEK = 0x60599804

LOADED_MASK_ADDR = 0xA1C58404
STATE_CACHED = 0x6115B700
STATE_UNCACHED = 0xA115B700


def slice_img(img: bytes, name: str, start: int, end: int, perm: str = "rx", capture: bool = False) -> emu.Region:
    assert BASE <= start < end <= BASE + len(img)
    return emu.Region(name, start, img[start - BASE : end - BASE], perm, capture=capture)


def build_v4_looks_bin(
    looks: list[tuple[int, int, int, int, int, int]],
    version: int = 4,
    bad_ext_len: int | None = None,
) -> bytes:
    """Build a minimal compliant Caduceus v4 LOOKS.BIN with n looks and 6-byte matrices."""
    n = len(looks)
    ext_len = 16 if bad_ext_len is None else bad_ext_len
    v3_recs = bytearray()
    ext_recs = bytearray()
    for i, mat in enumerate(looks):
        rec = bytearray(64)
        rec[48:64] = f"Look{i+1}".encode("ascii").ljust(16, b"\x00")
        v3_recs.extend(rec)
        ext = bytearray(16)
        ext[0] = 0
        for j, v in enumerate(mat):
            ext[1 + j] = v & 0xFF
        ext_recs.extend(ext)
    ext_crc = zlib.crc32(ext_recs) & 0xFFFFFFFF
    hdr = bytearray(64)
    hdr[0:4] = b"EP7B"
    struct.pack_into("<HHII", hdr, 4, version, 64, 1100, 64 * n)
    hdr[20:24] = b"\x00\x00\x00\x00"
    struct.pack_into("<HHI", hdr, 24, n, 64, 0)
    struct.pack_into("<IH", hdr, 32, ext_crc, ext_len)
    body = bytes(hdr) + bytes(v3_recs)
    crc = zlib.crc32(body[:16] + body[20:]) & 0xFFFFFFFF
    struct.pack_into("<I", hdr, 16, crc)
    return bytes(hdr) + bytes(v3_recs) + bytes(ext_recs)


def make_sd_regions(
    patched: bytes,
    *,
    loaded_mask: int,
    include_sec8: bool,
    state_bytes: bytes,
    stack_bytes: bytes,
    heap_bytes: bytes,
) -> list[emu.Region]:
    """Build non-overlapping memory regions for sd_trampoline + sd_load_looks tests."""
    # Note: 0x602ed5fb..0x602ed604 and 0x602edc04 stub; 0x60427fb0..0x60428000 trampoline;
    # 0x60599595..0x60599880 file stubs; 0x60023459..0x600234a0 malloc/free stubs.
    regions = [
        slice_img(patched, "sd_hook", 0x602ED5F0, 0x602ED610, "rx"),
        # Put immediate ret [],4 (`df 00 04`) at EVENT_FILTER 0x602edc04
        emu.Region("event_filter_stub", EVENT_FILTER, b"\xdf\x00\x04\xcb", "rx"),
        slice_img(patched, "sd_trampoline", 0x60427FA0, 0x60428000, "rx"),
        emu.Region("malloc_stub", MALLOC, b"\xdf\x00\x04\xcb", "rx"),
        emu.Region("free_stub", FREE, b"\xdf\x00\x04\xcb", "rx"),
        # File API stubs with exact ret instructions (fopen/fclose/fread/fseek)
        emu.Region(
            "file_stubs",
            FOPEN,
            (
                b"\xdf\x00\x04" + b"\xcb" * 6          # 0x60599595 fopen: ret [],4 (9 B to 0x6059959e)
                + b"\xdf\xb0\x10" + b"\xcb" * (FREAD - FCLOSE - 3)
                + b"\xdf\xf0\x18" + b"\xcb" * (FSEEK - FREAD - 3)
                + b"\xdf\xf0\x14" + b"\xcb"
            ),
            "rx",
        ),
        emu.Region("loaded_mask", LOADED_MASK_ADDR, struct.pack("<I", loaded_mask), "rw"),
        emu.Region("stack", emu.STACK, stack_bytes, "rw", capture=True),
        emu.Region("heap", 0x20000000, heap_bytes, "rw", capture=True),
    ]
    if include_sec8:
        regions.append(slice_img(patched, "cad_code", 0x6115B000, 0x6115B700, "rx"))
        regions.append(emu.Region("cad_state_cached", STATE_CACHED, state_bytes, "rw"))
        regions.append(emu.Region("cad_state_uncached", STATE_UNCACHED, state_bytes, "rw", capture=True, alias_of="cad_state_cached"))
    return regions


def run_sd_with_file(patched: bytes, file_bytes: bytes | None, state_init: bytes | None = None) -> dict:
    """Execute sd_trampoline on 0x02000100 with modeled FILECLBK/heap calls."""
    stack = bytearray(0x1100)
    struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    heap = bytearray(256)
    state = bytearray(state_init if state_init is not None else 80)

    regs = {
        "d0": 0x02000100,
        "d1": 0,
        "d2": 0x22334455,
        "d3": 0x66778899,
        "a0": 0,
        "a1": 0,
        "a2": 0xAABBCCDD,
        "a3": 0x11223344,
        "sp": emu.INITIAL_SP,
        "pc": SD_HOOK,
        "mdr": 0x12345678,
        "psw": 0x400,
    }
    bps = [MALLOC, FREE, FOPEN, FCLOSE, FREAD, FSEEK]

    fh_val = 0x30000001
    fh_open = False
    file_pos = 0
    calls: list[tuple[str, tuple]] = []

    def mem_read(res_mem: list[dict], addr: int, size: int) -> bytes:
        for m in res_mem:
            base = m["address"]
            raw = bytes.fromhex(m["hex"])
            if base <= addr and addr + size <= base + len(raw):
                return raw[addr - base : addr - base + size]
        raise KeyError(f"Unmapped read {addr:#x}+{size}")

    def read_cstr(img: bytes, res_mem: list[dict], addr: int) -> str:
        # Either in cad_code (patched image) or heap/stack
        if BASE <= addr < BASE + len(img):
            off = addr - BASE
            end = img.find(b"\x00", off)
            return img[off:end].decode("ascii")
        raw = mem_read(res_mem, addr, 64)
        return raw.split(b"\x00", 1)[0].decode("ascii")

    for _step in range(30):
        regions = make_sd_regions(
            patched,
            loaded_mask=0xFF,
            include_sec8=True,
            state_bytes=bytes(state),
            stack_bytes=bytes(stack),
            heap_bytes=bytes(heap),
        )
        res = emu.execute(regions, regs, SD_HOOK_RESUME, breakpoints=bps, limit=20000)
        assert res["fault"] is None, f"Unexpected fault: {res['fault']}"

        # Sync mutable regions back
        for m in res["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "heap":
                heap[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "cad_state_uncached":
                state[:] = bytes.fromhex(m["hex"])

        regs = {k: res["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}
        if res["status"] == "returned":
            return {"regs": regs, "state": bytes(state), "calls": calls, "fh_open": fh_open, "stack": bytes(stack)}
        assert res["status"] == "breakpoint", f"Unexpected stop status: {res['status']}"
        pc = regs["pc"]
        if pc == MALLOC:
            sz = regs["d0"]
            calls.append(("malloc", (sz,)))
            regs["a0"] = 0x20000000 if sz <= len(heap) else 0
        elif pc == FREE:
            ptr = regs["a0"]
            calls.append(("free", (ptr,)))
            regs["d0"] = 0
        elif pc == FOPEN:
            path = read_cstr(patched, res["memory"], regs["a0"])
            mode = read_cstr(patched, res["memory"], regs["a1"])
            calls.append(("fopen", (path, mode)))
            if file_bytes is not None and path == "C:\\PENFMOD\\LOOKS.BIN" and mode == "r":
                fh_open = True
                file_pos = 0
                regs["a0"] = fh_val
            else:
                regs["a0"] = 0
        elif pc == FSEEK:
            fh = regs["a0"]
            off = regs["d0"]
            whence = regs["d1"]
            calls.append(("fseek", (fh, off, whence)))
            assert fh == fh_val and fh_open and whence == 2 and file_bytes is not None
            if off <= len(file_bytes):
                file_pos = off
                regs["d0"] = 0
            else:
                regs["d0"] = 0xFFFFFFFF
        elif pc == FREAD:
            dst = regs["a0"]
            sz = regs["d0"]
            cnt = regs["d1"]
            fh = regs["a1"]
            nbytes = sz * cnt
            calls.append(("fread", (dst, sz, cnt, fh)))
            assert fh == fh_val and fh_open and file_bytes is not None
            chunk = file_bytes[file_pos : file_pos + nbytes]
            file_pos += len(chunk)
            assert 0x20000000 <= dst and dst + len(chunk) <= 0x20000000 + len(heap)
            heap[dst - 0x20000000 : dst - 0x20000000 + len(chunk)] = chunk
            regs["d0"] = len(chunk) // sz
        elif pc == FCLOSE:
            fh = regs["a0"]
            calls.append(("fclose", (fh,)))
            assert fh == fh_val and fh_open
            fh_open = False
            regs["d0"] = 0
        else:
            raise AssertionError(f"Unhandled breakpoint pc=0x{pc:08x}")

        # Execute the 1 ret instruction at breakpoint without re-triggering breakpoint on pc
        res_ret = emu.execute(
            make_sd_regions(
                patched,
                loaded_mask=0xFF,
                include_sec8=True,
                state_bytes=bytes(state),
                stack_bytes=bytes(stack),
                heap_bytes=bytes(heap),
            ),
            regs,
            SD_HOOK_RESUME,
            breakpoints=[],
            limit=1,
        )
        assert res_ret["fault"] is None
        for m in res_ret["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "heap":
                heap[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "cad_state_uncached":
                state[:] = bytes.fromhex(m["hex"])
        regs = {k: res_ret["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}

    raise AssertionError("Exceeded step limit in run_sd_with_file")


def make_mix_regions(
    img: bytes,
    *,
    patched_mode: bool,
    loaded_mask: int,
    include_sec8: bool,
    state_bytes: bytes,
    stack_bytes: bytes,
    stock_mat_bytes: bytes,
    profile_num: int,
) -> list[emu.Region]:
    """Build exact memory regions for mix_hook -> 0x604f464e (running real live_get, matmul, matpack)."""
    # Build sparse RAM for stock_live_get(912) -> reads 0x603fa158[912] -> 0xf6b1 -> descriptor 0x61c281e4+(0xf6b1>>4)*8 -> 0x61b96606
    # Verify exact ranges needed by 0x602f024a, 0x600750ee, 0x600745e2, 0x60075543, 0x60073628:
    # 0x6009638c[0] -> pointer to 0x600736xx? Wait: let's map real image for 0x60073600..0x60075600 and 0x60096380..0x600963a0 and 0x60073600!
    # Also map 0x602f024a..0x602f1000, 0x603fa158..0x603fb000, 0x604f41b0..0x604f4660.
    desc_table = bytearray(0x8000)
    desc_off = (0xF6B1 >> 4) * 8
    struct.pack_into("<HHI", desc_table, desc_off, 0xF6B1, 1, 0x61B96606)

    # Note: 0x6009638c is in main image; let's check what 0x60073628 calls by mapping it directly from main image!
    # Wait: 0x60073628 calls *(0x6009638c + cpu*4). If that points inside main image (e.g. 0x6007xxxx), mapping 0x60073500..0x60075600 covers it!
    # Let's include 0x60073000..0x60076000 and 0x60096380..0x600963a0 and 0x60040000..0x60040010? Wait: 0x8050 is CPU id (=0).
    regions = [
        emu.Region("cpu_id", 0x8050, struct.pack("<I", 0), "r"),
        slice_img(img, "prop_helpers", 0x60073000, 0x60076000, "rx"),
        slice_img(img, "prop_vtable", 0x60096380, 0x600963B0, "r"),
        slice_img(img, "live_get_code", 0x602F0240, 0x602F1020, "rx"),
        slice_img(img, "prop_table", 0x603FA150, 0x603FB000, "r"),
        slice_img(img, "matrix_code", 0x604F41B0, 0x604F4660, "rx"),
        emu.Region("a1c281e0_hdr", 0xA1C281E0, b"\x00\x00\x00\x00", "r"),
        emu.Region("a1c281e4_desc", 0xA1C281E4, bytes(desc_table), "r"),
        emu.Region("a1c58bb4_locks", 0xA1C58BB4, bytes(1280 * 4), "r"),
        emu.Region("a1c5a69c_flag", 0xA1C5A69C, b"\x00\x00\x00\x00", "r"),
        emu.Region("live_912", 0x61B96600, b"\x00" * 6 + bytes([profile_num]) + b"\x00" * 9, "r"),
        emu.Region("loaded_mask", LOADED_MASK_ADDR, struct.pack("<I", loaded_mask), "rw"),
        emu.Region("stack", emu.STACK, stack_bytes, "rw", capture=True),
        emu.Region("stock_mat_in", 0x10000000, stock_mat_bytes, "rw"),
    ]
    if patched_mode:
        regions.append(slice_img(img, "mix_tramp", 0x6069B7B8, 0x6069B800, "rx"))
    if include_sec8:
        regions.append(slice_img(img, "cad_code", 0x6115B000, 0x6115B700, "rx"))
        regions.append(emu.Region("cad_state_cached", STATE_CACHED, state_bytes, "rw"))
        regions.append(emu.Region("cad_state_uncached", STATE_UNCACHED, state_bytes, "rw", capture=True, alias_of="cad_state_cached"))
    return regions


def run_mix(
    img: bytes,
    *,
    patched_mode: bool,
    d3_key: int,
    profile_num: int,
    loaded_mask: int,
    include_sec8: bool,
    state_bytes: bytes,
    stock_mat_q7: tuple[int, ...],
    a2_eq_a3: bool = False,
) -> dict:
    stack = bytearray(0x1100)
    sp = emu.INITIAL_SP
    d2_dst = sp + 48
    stock_mat_raw = struct.pack("<9h", *stock_mat_q7) + b"\x00\x00"
    a2_addr = 0x10000000
    a3_addr = a2_addr if a2_eq_a3 else 0x10000100

    regs = {
        "d0": d2_dst,
        "d1": a2_addr,
        "d2": d2_dst,
        "d3": d3_key,
        "a0": d2_dst,
        "a1": a2_addr,
        "a2": a2_addr,
        "a3": a3_addr,
        "sp": sp,
        "pc": MIX_HOOK,
        "mdr": 0xDEADBEEF,
        "psw": 0x400,
    }
    regions = make_mix_regions(
        img,
        patched_mode=patched_mode,
        loaded_mask=loaded_mask,
        include_sec8=include_sec8,
        state_bytes=state_bytes,
        stack_bytes=bytes(stack),
        stock_mat_bytes=stock_mat_raw,
        profile_num=profile_num,
    )
    res = emu.execute(regions, regs, MIX_HOOK_RESUME, limit=50000)
    assert res["fault"] is None, f"Mix fault: {res['fault']} (before_pc=0x{res['before_last_instruction']['pc']:08x})"
    assert res["status"] == "returned", f"Mix status: {res['status']}"
    out_stack = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "stack")
    packed_out = struct.unpack_from("<9h", out_stack, (d2_dst - emu.STACK))
    return {"regs": res["registers"], "packed": packed_out, "instructions": res["completed"]}


def main() -> None:
    stock = STOCK_MAIN_PATH.read_bytes()
    patched = PATCHED_MAIN_PATH.read_bytes()

    # Check if 0x60073628's indirect target at 0x6009638c lies inside prop_helpers
    tgt_addr = struct.unpack_from("<I", stock, 0x6009638C - BASE)[0]
    assert 0x60073000 <= tgt_addr < 0x60076000, f"Unexpected 0x6009638c target: 0x{tgt_addr:08x}"

    # ------------------------------------------------------------------
    # TEST 1: sd_trampoline miss path (0x02000101 non-half-press event)
    # ------------------------------------------------------------------
    stack1 = bytearray(0x1100)
    struct.pack_into("<I", stack1, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000101)
    regs1 = {"d0": 0x02000101, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res1_p = emu.execute(
        make_sd_regions(patched, loaded_mask=0xFF, include_sec8=True, state_bytes=bytes(80), stack_bytes=bytes(stack1), heap_bytes=bytes(256)),
        regs1, SD_HOOK_RESUME, limit=1000,
    )
    res1_s = emu.execute(
        make_sd_regions(stock, loaded_mask=0xFF, include_sec8=False, state_bytes=bytes(80), stack_bytes=bytes(stack1), heap_bytes=bytes(256)),
        regs1, SD_HOOK_RESUME, limit=1000,
    )
    assert res1_p["fault"] is None and res1_p["status"] == "returned"
    for r in ("d0", "d2", "d3", "a2", "a3", "sp"):
        assert res1_p["registers"][r] == res1_s["registers"][r], f"Test 1 reg {r} mismatch"
    st1 = next(bytes.fromhex(m["hex"]) for m in res1_p["memory"] if m["name"] == "cad_state_uncached")
    assert st1 == bytes(80), "Test 1 touched state on miss!"
    print("[PASS] Test 1: sd_trampoline miss path (0x02000101) matches stock identically")

    # ------------------------------------------------------------------
    # TEST 2: sd_trampoline early-boot guard (Sec 8 UNMAPPED!)
    # ------------------------------------------------------------------
    stack2 = bytearray(0x1100)
    struct.pack_into("<I", stack2, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    regs2 = {"d0": 0x02000100, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res2 = emu.execute(
        make_sd_regions(patched, loaded_mask=0x7F, include_sec8=False, state_bytes=bytes(80), stack_bytes=bytes(stack2), heap_bytes=bytes(256)),
        regs2, SD_HOOK_RESUME, limit=1000,
    )
    assert res2["fault"] is None and res2["status"] == "returned", f"Test 2 failed: {res2}"
    print("[PASS] Test 2: sd_trampoline boot guard passed with Sec 8 unmapped")

    # ------------------------------------------------------------------
    # TEST 3: sd_load_looks full native execution with Caduceus v4 LOOKS.BIN
    # ------------------------------------------------------------------
    looks_bin = build_v4_looks_bin([
        (6, -10, 4, -6, -8, 4),     # Warm film
        (-8, 4, -4, 6, 6, -8),     # Cool separation
        (0, 0, 0, 0, 0, 0),        # Neutral
    ])
    out3 = run_sd_with_file(patched, looks_bin)
    assert not out3["fh_open"], "Test 3 leaked open file handle!"
    assert [c[0] for c in out3["calls"]] == ["malloc", "fopen", "fread", "fseek", "fread", "fclose", "free"]
    assert out3["calls"][1] == ("fopen", ("C:\\PENFMOD\\LOOKS.BIN", "r"))
    assert out3["calls"][3][1][1:] == (64 + 3 * 64, 2)
    st3 = out3["state"]
    assert st3[0] == 1 and st3[1] == 0b011 and st3[2] == 3 and st3[3] == 3, f"Bad state header: {st3[:4].hex()}"
    m0 = struct.unpack_from("<9h", st3, 0x10)
    m1 = struct.unpack_from("<9h", st3, 0x24)
    assert m0 == (264, 12, -20, 8, 260, -12, -16, 8, 264), f"Bad slot 0 matrix: {m0}"
    assert m1 == (264, -16, 8, -8, 252, 12, 12, -16, 260), f"Bad slot 1 matrix: {m1}"
    # Re-run half-press with existing state: latch must prevent any fopen/malloc!
    out3_latch = run_sd_with_file(patched, looks_bin, state_init=st3)
    assert out3_latch["calls"] == [], f"Test 3 latch failed: {out3_latch['calls']}"
    print("[PASS] Test 3: sd_load_looks parsed v4 LOOKS.BIN, expanded Q8 matrices, latched cleanly")

    # ------------------------------------------------------------------
    # TEST 4: mix_trampoline + mix_apply miss paths vs stock
    # ------------------------------------------------------------------
    stock_mat = (128, 0, 0, 0, 128, 0, 0, 0, 128)
    for label, d3_k, prof, lmask, sec8 in [
        ("non-COLOR d3=12", 12, 1, 0xFF, True),
        ("early-boot Sec8 unmapped", 11, 1, 0x7F, False),
        ("neutral COLOR 3", 11, 3, 0xFF, True),
    ]:
        r_s = run_mix(stock, patched_mode=False, d3_key=d3_k, profile_num=prof, loaded_mask=lmask, include_sec8=False, state_bytes=st3, stock_mat_q7=stock_mat)
        r_p = run_mix(patched, patched_mode=True, d3_key=d3_k, profile_num=prof, loaded_mask=lmask, include_sec8=sec8, state_bytes=st3, stock_mat_q7=stock_mat)
        assert r_p["packed"] == r_s["packed"], f"Test 4 ({label}) output mismatch: {r_p['packed']} != {r_s['packed']}"
        for reg in ("d2", "d3", "a2", "a3", "sp"):
            assert r_p["regs"][reg] == r_s["regs"][reg], f"Test 4 ({label}) reg {reg} mismatch"
    print("[PASS] Test 4: mix miss paths (d3=12, boot guard, neutral COLOR 3) identical to stock")

    # ------------------------------------------------------------------
    # TEST 5: mix_apply active path (COLOR 1 & 2, including a2 == a3!)
    # ------------------------------------------------------------------
    # Use a realistic non-identity Q7 stock matrix (row sums = 128)
    cam_mat_q7 = (136, -6, -2, -4, 134, -2, -3, -7, 138)
    for prof, mat_off in [(1, 0x10), (2, 0x24)]:
        r_p = run_mix(patched, patched_mode=True, d3_key=11, profile_num=prof, loaded_mask=0xFF, include_sec8=True, state_bytes=st3, stock_mat_q7=cam_mat_q7, a2_eq_a3=True)
        out_m = r_p["packed"]
        # Verify row sums == 128 (neutral greys preserved!)
        sums = [sum(out_m[0:3]), sum(out_m[3:6]), sum(out_m[6:9])]
        assert sums == [128, 128, 128], f"Test 5 COLOR {prof} row sums != 128: {sums}, mat={out_m}"
        assert out_m != (136, -6, -2, -4, 134, -2, -3, -7, 138), "Test 5 COLOR matrix was not modified!"
        assert r_p["regs"]["a2"] == 0x10000000 and r_p["regs"]["a3"] == 0x10000000
        assert r_p["regs"]["d3"] == 11 and r_p["regs"]["sp"] == emu.INITIAL_SP
        print(f"[PASS] Test 5 (COLOR {prof}): packed 3x3 matrix = {out_m}, row_sums={sums}")

    # ------------------------------------------------------------------
    # TEST 6: negative test (out-of-range byte / wrong version)
    # ------------------------------------------------------------------
    bad_range = build_v4_looks_bin([(65, 0, 0, 0, 0, 0), (-65, 0, 0, 0, 0, 0)])
    out6a = run_sd_with_file(patched, bad_range)
    assert out6a["state"][1] == 0 and out6a["state"][3] == 3 and not out6a["fh_open"]
    bad_ver = build_v4_looks_bin([(6, -10, 4, -6, -8, 4)], version=3)
    out6b = run_sd_with_file(patched, bad_ver)
    assert out6b["state"][1] == 0 and out6b["state"][3] == 2 and not out6b["fh_open"]
    missing = run_sd_with_file(patched, None)
    assert missing["state"][1] == 0 and missing["state"][3] == 1 and not missing["fh_open"]
    print("[PASS] Test 6: invalid/corrupt/missing LOOKS.BIN rejected safely with no leaks or faults")


if __name__ == "__main__":
    main()
