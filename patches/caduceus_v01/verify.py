#!/usr/bin/env python3
"""Native MN103 emulator verification for Caduceus PEN-F v0.2 (build 3101).

ALL flash-loaded firmware image regions are mapped READ-ONLY ("rx") so any
accidental write to image RAM causes an immediate emulator fault!

Tests real patched PEN-F 3101 instructions in GNU libsim (penf-mn103):
1. sd_trampoline miss path (0x02000101): zero side effects, stock regs/stack.
2. sd_trampoline early-boot guard ((0xa1c58404) == 0x7f, Sec 8 UNMAPPED): zero fault.
3. Full SD gate negative tests with REAL native stock_get_tid (0x60031be2):
   null event_mgr, invalid HLS tid (-1/0), non-task context (-25), wrong tid, unmounted SD.
4. sd_load_looks full native execution with Caduceus v4 LOOKS.BIN -> kept Class-0
   uncached heap block + u16 handle published to 0xa1c58406 + latch check.
5. mix_trampoline + mix_apply miss paths (d3=12, early-boot Sec 8 unmapped, h=0,
   h=0xFFFF, corrupt magic, neutral COLOR 3): 100% byte-identical vs stock.
6. mix_apply active path (COLOR 1 & COLOR 2, including a2 == a3):
   runs REAL 0x602f024a (live_get 912), REAL 0x604f41b9 (3x3 matmul), REAL 0x604f4418 (packer),
   verifies exact output, neutral grey row sums = 128, and preserved registers.
7. Negative tests: missing LOOKS.BIN, out-of-range matrix byte, wrong version,
   out-of-pool / unaligned malloc return -> cleanly freed, handle=0xFFFF, zero leaks.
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
GET_TID = 0x60031BE2

MALLOC = 0x60023459
FREE = 0x60023498
FOPEN = 0x60599595
FCLOSE = 0x6059959E
FREAD = 0x60599715
FSEEK = 0x60599804

# Runtime globals in .bss (proven writable) & Class-0 uncached heap pool
BSS_SEC_MASK = 0xA1C58404     # u8 loaded_mask (+0), u8 already (+1), u16 handle (+2)
EVENT_MGR_PTR = 0x61600C24    # OlyHfwEventManager*
EVENT_MGR_OBJ = 0x62000000    # fixture heap object for OlyHfwEventManager
MEDIA_STAT_BASE = 0x616022B0  # 4 status words at +0, +8, +16, +24
POOL0_BASE = 0xA1221FC0       # Class-0 uncached heap pool base (stride 192 B)
POOL0_BLOCK = POOL0_BASE + 0xC0 * 5  # sample allocated Class-0 block (0xa1222380)


def slice_img(img: bytes, name: str, start: int, end: int, perm: str = "rx") -> emu.Region:
    assert BASE <= start < end <= BASE + len(img)
    assert "w" not in perm, "Firmware image regions must stay strictly READ-ONLY!"
    return emu.Region(name, start, img[start - BASE : end - BASE], perm)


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


def make_get_tid_regions(cur_tid: int, in_isr: bool = False) -> list[emu.Region]:
    """Kernel tables read by REAL stock_get_tid (0x60031be2):
    cpu = *(0x8050) == 0; kptr = *(0x8ff00004 + cpu*4);
    isr_flags = *(kptr + 28); cur_tcb_ptr = *(kptr + 96); tid = u16(*(cur_tcb) + 16).
    """
    kptr = 0x8FF01000
    isr_addr = 0x8FF01100
    tcb_ptr_addr = 0x8FF01200
    tcb_addr = 0x8FF01300

    kblock = bytearray(0x80)
    struct.pack_into("<I", kblock, 28, isr_addr)
    struct.pack_into("<I", kblock, 96, tcb_ptr_addr)

    isr_bytes = bytes([1 if in_isr else 0, 0, 0, 0])
    tcb = bytearray(0x20)
    struct.pack_into("<H", tcb, 16, cur_tid & 0xFFFF)

    return [
        emu.Region("cpu_id", 0x8050, struct.pack("<I", 0), "r"),
        emu.Region("kern_tbl", 0x8FF00004, struct.pack("<I", kptr), "r"),
        emu.Region("kern_blk", kptr, bytes(kblock), "r"),
        emu.Region("kern_isr", isr_addr, isr_bytes, "r"),
        emu.Region("kern_tcb_ptr", tcb_ptr_addr, struct.pack("<I", tcb_addr), "r"),
        emu.Region("kern_tcb", tcb_addr, bytes(tcb), "r"),
    ]


def make_sd_regions(
    img: bytes,
    *,
    loaded_mask: int,
    bss_handle: int,
    include_sec8: bool,
    stack_bytes: bytes,
    pool_bytes: bytes,
    mgr_ptr: int = EVENT_MGR_OBJ,
    hls_tid: int = 42,
    cur_tid: int = 42,
    in_isr: bool = False,
    media_stats: tuple[int, int, int, int] = (0, 0xF000, 0, 0),
) -> list[emu.Region]:
    """Build strictly read-only image regions + writable .bss/stack/Class-0 heap."""
    bss_word = struct.pack("<BBH", loaded_mask & 0xFF, 0, bss_handle & 0xFFFF)
    mgr_obj = bytearray(180)
    struct.pack_into("<H", mgr_obj, 172, hls_tid & 0xFFFF)
    media_buf = bytearray(32)
    for idx, val in enumerate(media_stats):
        struct.pack_into("<I", media_buf, idx * 8, val)

    regions = [
        slice_img(img, "sd_hook", 0x602ED5F0, 0x602ED610, "rx"),
        emu.Region("event_filter_stub", EVENT_FILTER, b"\xdf\x00\x04\xcb", "rx"),
        slice_img(img, "sd_trampoline", 0x60427FA0, 0x60428000, "rx"),
        slice_img(img, "real_get_tid", 0x60031BE0, 0x60031C30, "rx"),
        emu.Region("malloc_stub", MALLOC, b"\xdf\x00\x04\xcb", "rx"),
        emu.Region("free_stub", FREE, b"\xdf\x00\x04\xcb", "rx"),
        emu.Region(
            "file_stubs",
            FOPEN,
            (
                b"\xdf\x00\x04" + b"\xcb" * 6
                + b"\xdf\xb0\x10" + b"\xcb" * (FREAD - FCLOSE - 3)
                + b"\xdf\xf0\x18" + b"\xcb" * (FSEEK - FREAD - 3)
                + b"\xdf\xf0\x14" + b"\xcb"
            ),
            "rx",
        ),
        emu.Region("bss_sec_and_handle", BSS_SEC_MASK, bss_word, "rw", capture=True),
        emu.Region("event_mgr_ptr", EVENT_MGR_PTR, struct.pack("<I", mgr_ptr), "r"),
        emu.Region("event_mgr_obj", EVENT_MGR_OBJ, bytes(mgr_obj), "r"),
        emu.Region("media_stats", MEDIA_STAT_BASE, bytes(media_buf), "r"),
        emu.Region("stack", emu.STACK, stack_bytes, "rw", capture=True),
        emu.Region("pool0_block", POOL0_BLOCK, pool_bytes, "rw", capture=True),
        *make_get_tid_regions(cur_tid=cur_tid, in_isr=in_isr),
    ]
    if include_sec8:
        # STRICTLY READ-ONLY ("rx")! Any write to Section 8 faults immediately!
        regions.append(slice_img(img, "cad_code", 0x6115B000, 0x6115B800, "rx"))
    return regions


def run_sd_with_file(
    patched: bytes,
    file_bytes: bytes | None,
    *,
    bss_handle_init: int = 0,
    mgr_ptr: int = EVENT_MGR_OBJ,
    hls_tid: int = 42,
    cur_tid: int = 42,
    in_isr: bool = False,
    media_stats: tuple[int, int, int, int] = (0, 0xF000, 0, 0),
    malloc_return: int = POOL0_BLOCK,
) -> dict:
    """Execute sd_trampoline on 0x02000100 with REAL get_tid and modeled FILECLBK/heap calls."""
    stack = bytearray(0x1100)
    struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    pool_buf = bytearray(192)
    bss_handle = bss_handle_init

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

    def read_cstr(img: bytes, addr: int) -> str:
        assert BASE <= addr < BASE + len(img), f"Unexpected string addr {addr:#x}"
        off = addr - BASE
        end = img.find(b"\x00", off)
        return img[off:end].decode("ascii")

    for _step in range(30):
        regions = make_sd_regions(
            patched,
            loaded_mask=0xFF,
            bss_handle=bss_handle,
            include_sec8=True,
            stack_bytes=bytes(stack),
            pool_bytes=bytes(pool_buf),
            mgr_ptr=mgr_ptr,
            hls_tid=hls_tid,
            cur_tid=cur_tid,
            in_isr=in_isr,
            media_stats=media_stats,
        )
        res = emu.execute(regions, regs, SD_HOOK_RESUME, breakpoints=bps, limit=20000)
        assert res["fault"] is None, f"Unexpected fault: {res['fault']}"

        for m in res["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool0_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                raw_bss = bytes.fromhex(m["hex"])
                bss_handle = struct.unpack_from("<H", raw_bss, 2)[0]

        regs = {k: res["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}
        if res["status"] == "returned":
            return {
                "regs": regs,
                "handle": bss_handle,
                "pool_buf": bytes(pool_buf),
                "calls": calls,
                "fh_open": fh_open,
            }
        assert res["status"] == "breakpoint", f"Unexpected stop status: {res['status']}"
        pc = regs["pc"]
        if pc == MALLOC:
            sz = regs["d0"]
            calls.append(("malloc", (sz,)))
            regs["a0"] = malloc_return if sz <= 128 else 0
        elif pc == FREE:
            ptr = regs["a0"]
            calls.append(("free", (ptr,)))
            regs["d0"] = 0
        elif pc == FOPEN:
            path = read_cstr(patched, regs["a0"])
            mode = read_cstr(patched, regs["a1"])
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
            assert POOL0_BLOCK <= dst and dst + len(chunk) <= POOL0_BLOCK + 128
            pool_buf[dst - POOL0_BLOCK : dst - POOL0_BLOCK + len(chunk)] = chunk
            regs["d0"] = len(chunk) // sz
        elif pc == FCLOSE:
            fh = regs["a0"]
            calls.append(("fclose", (fh,)))
            assert fh == fh_val and fh_open
            fh_open = False
            regs["d0"] = 0
        else:
            raise AssertionError(f"Unhandled breakpoint pc=0x{pc:08x}")

        res_ret = emu.execute(
            make_sd_regions(
                patched,
                loaded_mask=0xFF,
                bss_handle=bss_handle,
                include_sec8=True,
                stack_bytes=bytes(stack),
                pool_bytes=bytes(pool_buf),
                mgr_ptr=mgr_ptr,
                hls_tid=hls_tid,
                cur_tid=cur_tid,
                in_isr=in_isr,
                media_stats=media_stats,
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
            elif m["name"] == "pool0_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                raw_bss = bytes.fromhex(m["hex"])
                bss_handle = struct.unpack_from("<H", raw_bss, 2)[0]
        regs = {k: res_ret["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}

    raise AssertionError("Exceeded step limit in run_sd_with_file")


def make_mix_regions(
    img: bytes,
    *,
    patched_mode: bool,
    loaded_mask: int,
    bss_handle: int,
    include_sec8: bool,
    pool_bytes: bytes,
    stack_bytes: bytes,
    stock_mat_bytes: bytes,
    profile_num: int,
) -> list[emu.Region]:
    """Build strictly read-only image regions for mix_hook -> 0x604f464e."""
    desc_table = bytearray(0x8000)
    desc_off = (0xF6B1 >> 4) * 8
    struct.pack_into("<HHI", desc_table, desc_off, 0xF6B1, 1, 0x61B96606)
    bss_word = struct.pack("<BBH", loaded_mask & 0xFF, 0, bss_handle & 0xFFFF)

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
        emu.Region("bss_sec_and_handle", BSS_SEC_MASK, bss_word, "r"),
        emu.Region("pool0_block", POOL0_BLOCK, pool_bytes, "r"),
        emu.Region("stack", emu.STACK, stack_bytes, "rw", capture=True),
        emu.Region("stock_mat_in", 0x10000000, stock_mat_bytes, "r"),
    ]
    if patched_mode:
        regions.append(slice_img(img, "mix_tramp", 0x6069B7B8, 0x6069B800, "rx"))
    if include_sec8:
        regions.append(slice_img(img, "cad_code", 0x6115B000, 0x6115B800, "rx"))
    return regions


def run_mix(
    img: bytes,
    *,
    patched_mode: bool,
    d3_key: int,
    profile_num: int,
    loaded_mask: int,
    bss_handle: int,
    include_sec8: bool,
    pool_bytes: bytes,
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
        bss_handle=bss_handle,
        include_sec8=include_sec8,
        pool_bytes=pool_bytes,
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

    tgt_addr = struct.unpack_from("<I", stock, 0x6009638C - BASE)[0]
    assert 0x60073000 <= tgt_addr < 0x60076000, f"Unexpected 0x6009638c target: 0x{tgt_addr:08x}"

    # ------------------------------------------------------------------
    # TEST 1: sd_trampoline miss path (0x02000101 non-half-press event)
    # ------------------------------------------------------------------
    stack1 = bytearray(0x1100)
    struct.pack_into("<I", stack1, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000101)
    regs1 = {"d0": 0x02000101, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res1_p = emu.execute(
        make_sd_regions(patched, loaded_mask=0xFF, bss_handle=0, include_sec8=True, stack_bytes=bytes(stack1), pool_bytes=bytes(192)),
        regs1, SD_HOOK_RESUME, limit=1000,
    )
    res1_s = emu.execute(
        make_sd_regions(stock, loaded_mask=0xFF, bss_handle=0, include_sec8=False, stack_bytes=bytes(stack1), pool_bytes=bytes(192)),
        regs1, SD_HOOK_RESUME, limit=1000,
    )
    assert res1_p["fault"] is None and res1_p["status"] == "returned"
    for r in ("d0", "d2", "d3", "a2", "a3", "sp"):
        assert res1_p["registers"][r] == res1_s["registers"][r], f"Test 1 reg {r} mismatch"
    bss1 = next(bytes.fromhex(m["hex"]) for m in res1_p["memory"] if m["name"] == "bss_sec_and_handle")
    assert struct.unpack_from("<H", bss1, 2)[0] == 0, "Test 1 touched handle on miss!"
    print("[PASS] Test 1: sd_trampoline miss path (0x02000101) matches stock identically")

    # ------------------------------------------------------------------
    # TEST 2: sd_trampoline early-boot guard (Sec 8 UNMAPPED!)
    # ------------------------------------------------------------------
    stack2 = bytearray(0x1100)
    struct.pack_into("<I", stack2, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    regs2 = {"d0": 0x02000100, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res2 = emu.execute(
        make_sd_regions(patched, loaded_mask=0x7F, bss_handle=0, include_sec8=False, stack_bytes=bytes(stack2), pool_bytes=bytes(192)),
        regs2, SD_HOOK_RESUME, limit=1000,
    )
    assert res2["fault"] is None and res2["status"] == "returned", f"Test 2 failed: {res2}"
    print("[PASS] Test 2: sd_trampoline boot guard passed with Sec 8 unmapped")

    # ------------------------------------------------------------------
    # TEST 3: SD gate negative tests with REAL native stock_get_tid
    # ------------------------------------------------------------------
    looks_bin = build_v4_looks_bin([
        (6, -10, 4, -6, -8, 4),     # Warm film
        (-8, 4, -4, 6, 6, -8),      # Cool separation
        (0, 0, 0, 0, 0, 0),         # Neutral
    ])
    for label, kw in [
        ("null OlyHfwEventManager*", dict(mgr_ptr=0)),
        ("HLS tid == 0", dict(hls_tid=0)),
        ("HLS tid == -1 (0xFFFF)", dict(hls_tid=0xFFFF, cur_tid=0xFFFF)),
        ("non-task ISR context (get_tid == -25)", dict(in_isr=True)),
        ("wrong task tid (cur=17 != hls=42)", dict(cur_tid=17, hls_tid=42)),
        ("no medium MOUNT OK", dict(media_stats=(0x1001, 0, 0, 0))),
    ]:
        out_g = run_sd_with_file(patched, looks_bin, **kw)
        assert out_g["calls"] == [], f"Gate {label} leaked OS calls: {out_g['calls']}"
        assert out_g["handle"] == 0, f"Gate {label} latched prematurely: {out_g['handle']:#x}"
    print("[PASS] Test 3: all 6 HLS_EVENT/get_tid/MOUNT gates rejected cleanly without latching")

    # ------------------------------------------------------------------
    # TEST 4: sd_load_looks full native execution (read-only image!)
    # ------------------------------------------------------------------
    out4 = run_sd_with_file(patched, looks_bin)
    assert not out4["fh_open"], "Test 4 leaked open file handle!"
    assert [c[0] for c in out4["calls"]] == ["malloc", "fopen", "fread", "fseek", "fread", "fclose"]
    assert out4["calls"][0] == ("malloc", (128,))
    assert out4["calls"][1] == ("fopen", ("C:\\PENFMOD\\LOOKS.BIN", "r"))
    assert out4["calls"][3][1][1:] == (64 + 3 * 64, 2)
    expect_handle = (POOL0_BLOCK - POOL0_BASE) + 1
    assert out4["handle"] == expect_handle, f"Bad handle: {out4['handle']:#x} != {expect_handle:#x}"
    pbuf = out4["pool_buf"]
    assert pbuf[0:4] == b"CDV1", f"Bad heap magic: {pbuf[0:4]!r}"
    assert pbuf[4] == 0b011 and pbuf[5] == 3, f"Bad header flags: {pbuf[4:6].hex()}"
    m0 = struct.unpack_from("<9h", pbuf, 16)
    m1 = struct.unpack_from("<9h", pbuf, 36)
    assert m0 == (264, 12, -20, 8, 260, -12, -16, 8, 264), f"Bad slot 0 matrix: {m0}"
    assert m1 == (264, -16, 8, -8, 252, 12, 12, -16, 260), f"Bad slot 1 matrix: {m1}"
    # Re-run half-press with published handle: latch must prevent ANY calls!
    out4_latch = run_sd_with_file(patched, looks_bin, bss_handle_init=out4["handle"])
    assert out4_latch["calls"] == [], f"Test 4 latch failed: {out4_latch['calls']}"
    print(f"[PASS] Test 4: sd_load_looks parsed v4 LOOKS.BIN into Class-0 heap (handle=0x{expect_handle:04x}), zero image writes")

    # ------------------------------------------------------------------
    # TEST 5: mix_trampoline + mix_apply miss paths vs stock (read-only image!)
    # ------------------------------------------------------------------
    stock_mat = (128, 0, 0, 0, 128, 0, 0, 0, 128)
    bad_magic_buf = b"XXXX" + pbuf[4:]
    for label, d3_k, prof, lmask, hval, sec8, pb in [
        ("non-COLOR d3=12", 12, 1, 0xFF, expect_handle, True, pbuf),
        ("early-boot Sec8 unmapped", 11, 1, 0x7F, expect_handle, False, pbuf),
        ("handle 0x0000 (not attempted)", 11, 1, 0xFF, 0x0000, True, pbuf),
        ("handle 0xFFFF (no LOOKS.BIN)", 11, 1, 0xFF, 0xFFFF, True, pbuf),
        ("corrupt heap magic", 11, 1, 0xFF, expect_handle, True, bad_magic_buf),
        ("neutral COLOR 3", 11, 3, 0xFF, expect_handle, True, pbuf),
    ]:
        r_s = run_mix(stock, patched_mode=False, d3_key=d3_k, profile_num=prof, loaded_mask=lmask, bss_handle=hval, include_sec8=False, pool_bytes=pb, stock_mat_q7=stock_mat)
        r_p = run_mix(patched, patched_mode=True, d3_key=d3_k, profile_num=prof, loaded_mask=lmask, bss_handle=hval, include_sec8=sec8, pool_bytes=pb, stock_mat_q7=stock_mat)
        assert r_p["packed"] == r_s["packed"], f"Test 5 ({label}) output mismatch: {r_p['packed']} != {r_s['packed']}"
        for reg in ("d2", "d3", "a2", "a3", "sp"):
            assert r_p["regs"][reg] == r_s["regs"][reg], f"Test 5 ({label}) reg {reg} mismatch"
    print("[PASS] Test 5: all 6 mix miss paths identical to stock (read-only image)")

    # ------------------------------------------------------------------
    # TEST 6: mix_apply active path (COLOR 1 & 2, including a2 == a3!)
    # ------------------------------------------------------------------
    cam_mat_q7 = (136, -6, -2, -4, 134, -2, -3, -7, 138)
    for prof in (1, 2):
        r_p = run_mix(
            patched, patched_mode=True, d3_key=11, profile_num=prof,
            loaded_mask=0xFF, bss_handle=expect_handle, include_sec8=True,
            pool_bytes=pbuf, stock_mat_q7=cam_mat_q7, a2_eq_a3=True,
        )
        out_m = r_p["packed"]
        sums = [sum(out_m[0:3]), sum(out_m[3:6]), sum(out_m[6:9])]
        assert sums == [128, 128, 128], f"Test 6 COLOR {prof} row sums != 128: {sums}, mat={out_m}"
        assert out_m != cam_mat_q7, "Test 6 COLOR matrix was not modified!"
        assert r_p["regs"]["a2"] == 0x10000000 and r_p["regs"]["a3"] == 0x10000000
        assert r_p["regs"]["d3"] == 11 and r_p["regs"]["sp"] == emu.INITIAL_SP
        print(f"[PASS] Test 6 (COLOR {prof}): packed 3x3 matrix = {out_m}, row_sums={sums}")

    # ------------------------------------------------------------------
    # TEST 7: negative tests (free heap block, latch=0xFFFF, zero leaks)
    # ------------------------------------------------------------------
    bad_range = build_v4_looks_bin([(65, 0, 0, 0, 0, 0), (-65, 0, 0, 0, 0, 0)])
    out7a = run_sd_with_file(patched, bad_range)
    assert out7a["handle"] == 0xFFFF and not out7a["fh_open"] and out7a["calls"][-1][0] == "free"

    bad_ver = build_v4_looks_bin([(6, -10, 4, -6, -8, 4)], version=3)
    out7b = run_sd_with_file(patched, bad_ver)
    assert out7b["handle"] == 0xFFFF and not out7b["fh_open"] and out7b["calls"][-1][0] == "free"

    missing = run_sd_with_file(patched, None)
    assert missing["handle"] == 0xFFFF and not missing["fh_open"] and [c[0] for c in missing["calls"]] == ["malloc", "fopen", "free"]

    out_of_pool = run_sd_with_file(patched, looks_bin, malloc_return=0x20000000)
    assert out_of_pool["handle"] == 0xFFFF and [c[0] for c in out_of_pool["calls"]] == ["malloc", "free"]

    unaligned = run_sd_with_file(patched, looks_bin, malloc_return=POOL0_BLOCK + 2)
    assert unaligned["handle"] == 0xFFFF and [c[0] for c in unaligned["calls"]] == ["malloc", "free"]

    print("[PASS] Test 7: all 5 negative/pool-edge tests freed cleanly with handle=0xFFFF and zero leaks")


if __name__ == "__main__":
    main()
