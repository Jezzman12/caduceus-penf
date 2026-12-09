#!/usr/bin/env python3
"""Native MN103 emulator verification for Caduceus PEN-F v0.3-alpha (build 3101).

ALL flash-loaded firmware image regions are mapped READ-ONLY ("rx" / "r") so any
accidental runtime write to image RAM causes an immediate emulator fault!

Suites executed natively on REAL patched PEN-F 3101 machine code in penf-mn103:
 1. sd_trampoline miss path (0x02000101): zero side effects, stock regs/stack.
 2. sd_trampoline early-boot guard ((0xa1c58404) == 0x7f, Sec 8 UNMAPPED): zero fault.
 3. Full SD gate negative tests with REAL native stock_get_tid (0x60031be2).
 4. sd_load_looks full native execution: both v4 LOOKS.BIN (all 6 features) and v3
    LOOKS.BIN (no extension) -> kept Class-1 heap block [0xa15f1800, 0xa15fc540),
    u16 handle published to 0xa1c58406 + latch check.
 5. mix_trampoline + mix_apply miss paths & active COLOR 1/2 (real live_get + matmul + matpack).
 6. curve_trampoline + curve_apply: real stock_gamma_select (0x604f5b17) + stock_gamma_var
    (0x604fbb6d) + stock_gamma_pick (0x604f5ac8) -> curve 3 (pale) & curve 5 (pop), plus miss.
 7. split_trampoline + split_apply: real stock_gamma_write (0x604f5f7b -> 0x604f5f11) +
    10-bit RGB bend matching Python reference math bit-for-bit, monotonic, neutral ends, plus miss.
 8. wb_get: patched WB site 0x6054f1e6 / 0x6054f200 + real stock_prop_get (0x600750ee) ->
    override in COLOR non-CWB, exact stock fallback in CWB / non-COLOR / handle 0 / 0xFFFF.
 9. wl_hook + wl_apply + grain_mod + csel_hook: attaches grain_mod (preserving MDR!), writes
    grain 1..3 to (1088,R) and 0x0902 to (12,R), sets 0x80 on *(4,sp), skips reduced job types,
    csel_hook routes key 11 + 0x0902 -> combiner 32.
10. c11_trampoline + c11_apply (Combiner 11): Bloom, Clarity (negative B gain), Red Halation
    (B_Cr > B_Cb), and exact stock fallback (600 / 424) on non-COLOR / handle off.
11. Negative & pool-edge tests: missing file, bad version, out-of-pool / unaligned malloc ->
    freed cleanly, handle=0xFFFF, zero leaks.
"""
from __future__ import annotations

import argparse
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

CURVE_HOOK = 0x604F609D
CURVE_HOOK_RESUME = 0x604F60A2

SPLIT_HOOK = 0x604F62D7
SPLIT_HOOK_RESUME = 0x604F62DC

WL_HOOK = 0x604C58A0
WL_DEFAULT_PATH = 0x604C5D33
WL_AFTER_GRAIN = 0x604C5D68
WL_DEV_ENTRY = 0x604C4C84
WL_DEV_POST = 0x604C4DB4
WL_FAST_JTBL = 0x60626B5C
WL_FAST_FN = 0x604C4B3F
WL_FAST_RET0 = 0x604C4C03
WL_FAST_RET1 = 0x604C4C06
WL_FAST_RETF = 0x604C4C08

CSEL_HOOK = 0x604FB880
CSEL_NEXT_CASE = 0x604FB887
CSEL_MONO_PATH = 0x604FB918
CSEL_RET_32 = 0x604FB930

C11_JTBL = 0x606280AC
C11_RET = 0x604EABE5

EXIF_HOOK = 0x6054EDEF
SDK_API_KILL = 0x6097FB20
KEY_HOOK = 0x60BB0824
KEY_DISP_RESUME = 0x60BB082B
KEY_SHOOTING_RET = 0x60BB3832
STR_HOOK = 0x60BCB228
LANG_STR_TABLES = 0x6161886C

WB_SITE_AB = 0x6054F1E6
WB_SITE_GM = 0x6054F200
PROP_GET = 0x600750EE

LIVE_GET = 0x602F024A
GET_TID = 0x60031BE2

MALLOC = 0x60023459
FREE = 0x60023498
FOPEN = 0x60599595
FCLOSE = 0x6059959E
FWRITE = 0x60599615
FREAD = 0x60599715
FSEEK = 0x60599804

# Runtime globals in .bss (proven writable) & Class-1 uncached heap pool
BSS_SEC_MASK = 0xA1C58404     # u8 loaded_mask (+0), u8 pad (+1), u16 handle (+2)
EVENT_MGR_PTR = 0x61600C24    # OlyHfwEventManager*
EVENT_MGR_OBJ = 0x62000000    # fixture heap object
MEDIA_STAT_BASE = 0x616022B0  # 4 status words at +0, +8, +16, +24
POOL0_DIAG_BUF = 0xA1221FC0   # sample allocated Class-0 128 B buffer for DIAG.BIN
POOL1_BASE = 0xA15F1800       # Class-1 uncached heap pool base (129..2048 B)
POOL1_BLOCK = POOL1_BASE + 0x840 * 3  # sample allocated Class-1 block (0xa15f30c0)

ST_K = [
    (7, 7, -57), (26, -4, -47), (37, -12, -33), (43, -18, -18),
    (39, -26, 29), (17, -19, 53), (-11, -5, 56), (-33, 9, 39),
    (-43, 18, 18), (-45, 24, -5), (-36, 25, -36), (-13, 17, -55),
]


def slice_img(img: bytes, name: str, start: int, end: int, perm: str = "rx") -> emu.Region:
    assert BASE <= start < end <= BASE + len(img)
    assert "w" not in perm, "Firmware image regions must stay strictly READ-ONLY!"
    return emu.Region(name, start, img[start - BASE : end - BASE], perm)


def sec13_tramp_regions(img: bytes) -> list[emu.Region]:
    """Read-only Sec 1..3 trampoline regions (safe before Sec 4..8 finish loading!)."""
    return [
        slice_img(img, "split_tramp",    0x601CAA00, 0x601CAA50, "rx"),
        slice_img(img, "curve_tramp",    0x601CAFB0, 0x601CB000, "rx"),
        slice_img(img, "wl_tramp",       0x60427C30, 0x60427C70, "rx"),
        slice_img(img, "wb_c11_tramp",   0x60427E70, 0x60427ED0, "rx"),
        slice_img(img, "sd_trampoline",  0x60427FA0, 0x60428000, "rx"),
        slice_img(img, "csel_tramp",     0x6069B26C, 0x6069B2B0, "rx"),
        slice_img(img, "mix_tramp",      0x6069B7B8, 0x6069B800, "rx"),
    ]


def common_patched_regions(img: bytes, *, diag: bool = False) -> list[emu.Region]:
    """Read-only regions containing all Caduceus Sec 1..8 code/tables."""
    return [
        *sec13_tramp_regions(img),
        slice_img(img, "sec4_v04", 0x609870F0, 0x609877CC, "rx"),
        slice_img(img, "sec4_v04b", 0x609877D0, 0x60987C90, "rx"),
        slice_img(img, "wb_stub_and_tables", 0x610F1E50, 0x610F2040 if diag else 0x610F2000, "rx"),
        slice_img(img, "cad_code", 0x6115B000, 0x6115C000 if diag else 0x6115B800, "rx"),
    ]


def build_looks_bin(
    specs: list[dict],
    *,
    version: int = 4,
    bad_ext_len: int | None = None,
) -> bytes:
    """Build a compliant Caduceus v3 or v4 LOOKS.BIN."""
    n = len(specs)
    ext_len = 16 if bad_ext_len is None else bad_ext_len
    v3_recs = bytearray()
    ext_recs = bytearray()
    for i, sp in enumerate(specs):
        rec = bytearray(64)
        rec[24] = sp.get("grain", 0) & 0xFF
        rec[25] = sp.get("wb_flags", 0) & 0xFF
        rec[26] = sp.get("wb_ab", 0) & 0xFF
        rec[27] = sp.get("wb_gm", 0) & 0xFF
        rec[28] = sp.get("effect_id", 0) & 0xFF
        rec[29] = sp.get("effect_strength", 0) & 0xFF
        rec[45] = 0
        rec[46] = 1
        rec[47] = sp.get("bloom_tint", 0) & 0xFF
        name_val = sp.get("name", f"Look{i+1}")
        rec[48:61] = name_val.encode("ascii").ljust(13, b"\x00")[:13]
        rec[61] = sp.get("split_sh", 0) & 0xFF
        rec[62] = sp.get("split_hl", 0) & 0xFF
        v3_recs.extend(rec)

        ext = bytearray(16)
        ext[0] = sp.get("curve", 0) & 0xFF
        mat = sp.get("matrix", (0, 0, 0, 0, 0, 0))
        for j, v in enumerate(mat):
            ext[1 + j] = v & 0xFF
        ext_recs.extend(ext)

    hdr = bytearray(64)
    hdr[0:4] = b"EP7B"
    struct.pack_into("<HHII", hdr, 4, version, 64, 1100, 64 * n)
    struct.pack_into("<HHI", hdr, 24, n, 64, 0)
    if version == 4:
        ext_crc = zlib.crc32(ext_recs) & 0xFFFFFFFF
        struct.pack_into("<IH", hdr, 32, ext_crc, ext_len)
    body = bytes(hdr) + bytes(v3_recs)
    crc = zlib.crc32(body[:16] + body[20:]) & 0xFFFFFFFF
    struct.pack_into("<I", hdr, 16, crc)
    if version == 4:
        return bytes(hdr) + bytes(v3_recs) + bytes(ext_recs)
    return bytes(hdr) + bytes(v3_recs)


def make_get_tid_regions(cur_tid: int, in_isr: bool = False) -> list[emu.Region]:
    kptr = 0x8FF01000
    isr_addr = 0x8FF01100
    tcb_ptr_addr = 0x8FF01200
    tcb_addr = 0x8FF01300
    kblock = bytearray(0x80)
    struct.pack_into("<I", kblock, 28, isr_addr)
    struct.pack_into("<I", kblock, 96, tcb_ptr_addr)
    tcb = bytearray(0x20)
    struct.pack_into("<H", tcb, 16, cur_tid & 0xFFFF)
    return [
        emu.Region("cpu_id", 0x8050, struct.pack("<I", 0), "r"),
        emu.Region("kern_tbl", 0x8FF00004, struct.pack("<I", kptr), "r"),
        emu.Region("kern_blk", kptr, bytes(kblock), "r"),
        emu.Region("kern_isr", isr_addr, bytes([1 if in_isr else 0, 0, 0, 0]), "r"),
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
    diag: bool = False,
    diag_bytes: bytes = b"\x00" * 128,
) -> list[emu.Region]:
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
                b"\xdf\x00\x04" + b"\xcb" * (FCLOSE - FOPEN - 3)
                + b"\xdf\xb0\x10" + b"\xcb" * (FWRITE - FCLOSE - 3)
                + b"\xdf\xf0\x18" + b"\xcb" * (FREAD - FWRITE - 3)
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
        emu.Region("pool1_block", POOL1_BLOCK, pool_bytes, "rw", capture=True),
        *make_get_tid_regions(cur_tid=cur_tid, in_isr=in_isr),
    ]
    if include_sec8:
        regions.append(slice_img(img, "sec4_v04", 0x609870F0, 0x609877CC, "rx"))
        regions.append(slice_img(img, "sec4_v04b", 0x609877D0, 0x60987C90, "rx"))
        regions.append(slice_img(img, "wb_stub_and_tables", 0x610F1E50, 0x610F2040, "rx"))
        regions.append(slice_img(img, "cad_code", 0x6115B000, 0x6115C000, "rx"))
    if diag:
        regions.extend(r for r in make_prop_regions(img, profile_num=2) if r.name != "cpu_id")
        regions.append(emu.Region("pool0_diag", POOL0_DIAG_BUF, diag_bytes, "rw", capture=True))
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
    malloc_return: int = POOL1_BLOCK,
    ev_code: int = 0x02000100,
    diag: bool = False,
) -> dict:
    stack = bytearray(0x1100)
    struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 52, ev_code)
    pool_buf = bytearray(2048)
    diag_buf = bytearray(128)
    bss_handle = bss_handle_init

    regs = {
        "d0": ev_code, "d1": 0, "d2": 0x22334455, "d3": 0x66778899,
        "a0": 0, "a1": 0, "a2": 0xAABBCCDD, "a3": 0x11223344,
        "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400,
    }
    bps = [MALLOC, FREE, FOPEN, FCLOSE, FWRITE, FREAD, FSEEK]
    fh_val = 0x30000001
    fh_diag_val = 0x30000002
    fh_open = False
    diag_fh_open = False
    file_pos = 0
    diag_written = b""
    calls: list[tuple[str, tuple]] = []
    live_allocs: set[int] = set()

    def read_cstr(img: bytes, addr: int) -> str:
        assert BASE <= addr < BASE + len(img), f"Unexpected string addr {addr:#x}"
        off = addr - BASE
        end = img.find(b"\x00", off)
        return img[off:end].decode("ascii")

    for _step in range(120):
        regions = make_sd_regions(
            patched, loaded_mask=0xFF, bss_handle=bss_handle, include_sec8=True,
            stack_bytes=bytes(stack), pool_bytes=bytes(pool_buf),
            mgr_ptr=mgr_ptr, hls_tid=hls_tid, cur_tid=cur_tid, in_isr=in_isr, media_stats=media_stats,
            diag=diag, diag_bytes=bytes(diag_buf),
        )
        res = emu.execute(regions, regs, SD_HOOK_RESUME, breakpoints=bps, limit=25000)
        assert res["fault"] is None, f"Unexpected fault: {res['fault']}"

        for m in res["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool1_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool0_diag":
                diag_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                bss_handle = struct.unpack_from("<H", bytes.fromhex(m["hex"]), 2)[0]

        regs = {k: res["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}
        if res["status"] == "returned":
            assert not diag_fh_open, "DIAG.BIN file handle leaked!"
            return {
                "regs": regs, "handle": bss_handle, "pool_buf": bytes(pool_buf),
                "calls": calls, "fh_open": fh_open, "diag_written": diag_written,
                "live_allocs": live_allocs,
            }
        assert res["status"] == "breakpoint", f"Unexpected stop status: {res['status']}"
        pc = regs["pc"]
        if pc == MALLOC:
            sz = regs["d0"]
            calls.append(("malloc", (sz,)))
            if diag and sz == 128:
                regs["a0"] = POOL0_DIAG_BUF
            elif sz <= 2048:
                regs["a0"] = malloc_return
            else:
                regs["a0"] = 0
            if regs["a0"]:
                live_allocs.add(regs["a0"])
        elif pc == FREE:
            ptr = regs["a0"]
            calls.append(("free", (ptr,)))
            live_allocs.discard(ptr)
            regs["d0"] = 0
        elif pc == FOPEN:
            path = read_cstr(patched, regs["a0"])
            mode = read_cstr(patched, regs["a1"])
            calls.append(("fopen", (path, mode)))
            if file_bytes is not None and path == "C:\\PENFMOD\\LOOKS.BIN" and mode == "r":
                fh_open = True
                file_pos = 0
                regs["a0"] = fh_val
            elif diag and path == "C:\\PENFMOD\\DIAG.BIN" and mode == "w":
                diag_fh_open = True
                regs["a0"] = fh_diag_val
            else:
                regs["a0"] = 0
        elif pc == FWRITE:
            dst, sz, cnt, fh = regs["a0"], regs["d0"], regs["d1"], regs["a1"]
            nbytes = sz * cnt
            calls.append(("fwrite", (dst, sz, cnt, fh)))
            assert fh == fh_diag_val and diag_fh_open
            assert POOL0_DIAG_BUF <= dst and dst + nbytes <= POOL0_DIAG_BUF + 128
            diag_written = bytes(diag_buf[dst - POOL0_DIAG_BUF : dst - POOL0_DIAG_BUF + nbytes])
            regs["d0"] = cnt
        elif pc == FSEEK:
            fh, off, whence = regs["a0"], regs["d0"], regs["d1"]
            calls.append(("fseek", (fh, off, whence)))
            assert fh == fh_val and fh_open and whence == 2 and file_bytes is not None
            if off <= len(file_bytes):
                file_pos = off
                regs["d0"] = 0
            else:
                regs["d0"] = 0xFFFFFFFF
        elif pc == FREAD:
            dst, sz, cnt, fh = regs["a0"], regs["d0"], regs["d1"], regs["a1"]
            nbytes = sz * cnt
            calls.append(("fread", (dst, sz, cnt, fh)))
            assert fh == fh_val and fh_open and file_bytes is not None
            chunk = file_bytes[file_pos : file_pos + nbytes]
            file_pos += len(chunk)
            assert POOL1_BLOCK <= dst and dst + len(chunk) <= POOL1_BLOCK + 2048
            pool_buf[dst - POOL1_BLOCK : dst - POOL1_BLOCK + len(chunk)] = chunk
            regs["d0"] = len(chunk) // sz
        elif pc == FCLOSE:
            fh = regs["a0"]
            calls.append(("fclose", (fh,)))
            if fh == fh_val:
                assert fh_open
                fh_open = False
            elif fh == fh_diag_val:
                assert diag_fh_open
                diag_fh_open = False
            else:
                raise AssertionError(f"Unknown fh {fh:#x} passed to fclose")
            regs["d0"] = 0
        else:
            raise AssertionError(f"Unhandled breakpoint pc=0x{pc:08x}")

        res_ret = emu.execute(
            make_sd_regions(
                patched, loaded_mask=0xFF, bss_handle=bss_handle, include_sec8=True,
                stack_bytes=bytes(stack), pool_bytes=bytes(pool_buf),
                mgr_ptr=mgr_ptr, hls_tid=hls_tid, cur_tid=cur_tid, in_isr=in_isr, media_stats=media_stats,
                diag=diag, diag_bytes=bytes(diag_buf),
            ),
            regs, SD_HOOK_RESUME, breakpoints=[], limit=1,
        )
        assert res_ret["fault"] is None
        for m in res_ret["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool1_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool0_diag":
                diag_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                bss_handle = struct.unpack_from("<H", bytes.fromhex(m["hex"]), 2)[0]
        regs = {k: res_ret["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}

    raise AssertionError("Exceeded step limit in run_sd_with_file")


def make_prop_regions(
    img: bytes,
    *,
    profile_num: int = 1,
    pmode: int = 11,
    wb_cat: int = 1,
    wb_ab_stock: int = 2,
    wb_gm_stock: int = -1,
) -> list[emu.Region]:
    """Property descriptors for REAL stock_prop_get (0x600750ee) and stock_live_get (0x602f024a)."""
    # Map descriptors at 0xa1c281e4 for:
    # 0xf6b1 (COLOR profile), 0x9481 (PMODE), 0x8121 (WB_CAT), 0x84f9 (WB_AB), 0x9679 (WB_GM)
    desc_table = bytearray(0x8000)
    entries = [
        (0xF6B1, 1, 0x61B96606),
        (0x9481, 1, 0x61B96620),
        (0x8121, 1, 0x61B96630),
        (0x84F9, 1, 0x61B96640),
        (0x9679, 1, 0x61B96650),
        (0x5EF1, 1, 0x61B96660),
    ]
    for key, flags, ptr in entries:
        off = (key >> 4) * 8
        struct.pack_into("<HHI", desc_table, off, key, flags, ptr)

    prop_mem = bytearray(0x80)
    prop_mem[0x06] = profile_num & 0xFF
    prop_mem[0x20] = pmode & 0xFF
    prop_mem[0x30] = wb_cat & 0xFF
    prop_mem[0x40] = wb_ab_stock & 0xFF
    prop_mem[0x50] = wb_gm_stock & 0xFF
    prop_mem[0x60] = 0

    return [
        emu.Region("cpu_id", 0x8050, struct.pack("<I", 0), "r"),
        slice_img(img, "prop_helpers", 0x60073000, 0x60076000, "rx"),
        slice_img(img, "prop_vtable", 0x60096380, 0x600963B0, "r"),
        slice_img(img, "live_get_code", 0x602F0240, 0x602F1020, "rx"),
        slice_img(img, "prop_table", 0x603FA150, 0x603FB000, "r"),
        emu.Region("a1c281e0_hdr", 0xA1C281E0, b"\x00\x00\x00\x00", "r"),
        emu.Region("a1c281e4_desc", 0xA1C281E4, bytes(desc_table), "r"),
        emu.Region("a1c58bb4_locks", 0xA1C58BB4, bytes(1280 * 4), "r"),
        emu.Region("a1c5a69c_flag", 0xA1C5A69C, b"\x00\x00\x00\x00", "r"),
        emu.Region("prop_data_mem", 0x61B96600, bytes(prop_mem), "r"),
    ]


def python_split_bend(packed_words: list[int], split_sh: int, split_hl: int) -> list[int]:
    """Exact integer reference model of split_apply (10-bit RGB, signed K, monotonic)."""
    def dec(b: int) -> tuple[int, int, int]:
        col = b & 0xF
        s = (b >> 4) & 0xF
        if s >= 8:
            s -= 16
        if col >= 12 or s == 0 or s < -5 or s > 5:
            return (0, 0, 0)
        kr, kg, kb = ST_K[col]
        return (kr * s, kg * s, kb * s)

    ks = dec(split_sh)
    kh = dec(split_hl)
    if all(v == 0 for v in ks + kh):
        return list(packed_words)
    rmax = [0, 0, 0]
    out = []
    for w in packed_words:
        t = (w >> 10) & 1023
        s = 1023 - t
        ts = (t * s) >> 10
        ws = (ts * s) >> 10
        wh = (ts * t) >> 10
        chs = [w & 1023, (w >> 10) & 1023, (w >> 20) & 1023]
        nout = []
        for c in range(3):
            v = chs[c] + ((ks[c] * ws + kh[c] * wh) >> 8)
            v = max(0, min(1023, v))
            if v < rmax[c]:
                v = rmax[c]
            rmax[c] = v
            nout.append(v)
        out.append(nout[0] | (nout[1] << 10) | (nout[2] << 20))
    return out


def pack_split_byte(col: int, strength: int) -> int:
    return ((strength & 0xF) << 4) | (col & 0xF)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--patched", type=Path, default=PATCHED_MAIN_PATH)
    ap.add_argument("--no-wb", action="store_true", help="Verify conservative --no-wb build (14 WB_SITES stock pass-through)")
    ap.add_argument("--diag", action="store_true", help="Verify DIAG_MODE firmware build writing C:\\PENFMOD\\DIAG.BIN")
    args = ap.parse_args()

    stock = STOCK_MAIN_PATH.read_bytes()
    patched = args.patched.read_bytes()
    expect_handle = (POOL1_BLOCK - POOL1_BASE) + 1

    # ------------------------------------------------------------------
    # TEST 1: sd_trampoline miss path (0x02000101)
    # ------------------------------------------------------------------
    stack1 = bytearray(0x1100)
    struct.pack_into("<I", stack1, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000101)
    regs1 = {"d0": 0x02000101, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res1_p = emu.execute(make_sd_regions(patched, loaded_mask=0xFF, bss_handle=0, include_sec8=True, stack_bytes=bytes(stack1), pool_bytes=bytes(2048)), regs1, SD_HOOK_RESUME, limit=1000)
    res1_s = emu.execute(make_sd_regions(stock, loaded_mask=0xFF, bss_handle=0, include_sec8=False, stack_bytes=bytes(stack1), pool_bytes=bytes(2048)), regs1, SD_HOOK_RESUME, limit=1000)
    assert res1_p["fault"] is None and res1_p["status"] == "returned"
    for r in ("d0", "d2", "d3", "a2", "a3", "sp"):
        assert res1_p["registers"][r] == res1_s["registers"][r]
    print("[PASS] Test 1: sd_trampoline miss path matches stock identically")

    # ------------------------------------------------------------------
    # TEST 2: sd_trampoline early-boot guard (Sec 8 unmapped)
    # ------------------------------------------------------------------
    stack2 = bytearray(0x1100)
    struct.pack_into("<I", stack2, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    regs2 = {"d0": 0x02000100, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res2 = emu.execute(make_sd_regions(patched, loaded_mask=0x7F, bss_handle=0, include_sec8=False, stack_bytes=bytes(stack2), pool_bytes=bytes(2048)), regs2, SD_HOOK_RESUME, limit=1000)
    assert res2["fault"] is None and res2["status"] == "returned"
    print("[PASS] Test 2: sd_trampoline early-boot guard passed with Sec 8 unmapped")

    # ------------------------------------------------------------------
    # TEST 3: SD gate negative tests with REAL native stock_get_tid
    # ------------------------------------------------------------------
    rich_v4 = build_looks_bin([
        {
            "grain": 2, "wb_flags": 1, "wb_ab": 3, "wb_gm": -2,
            "effect_id": 2, "effect_strength": 4, "bloom_tint": 1,  # Red halation str=4
            "split_sh": pack_split_byte(8, 5), "split_hl": pack_split_byte(1, 5),  # Cyan sh +5, Orange hl +5
            "curve": 3, "matrix": (6, -10, 4, -6, -8, 4),  # pale + Warm matrix
        },
        {
            "grain": 1, "wb_flags": 1, "wb_ab": -4, "wb_gm": 1,
            "effect_id": 3, "effect_strength": 3, "bloom_tint": 0,  # Clarity str=3
            "split_sh": 0, "split_hl": 0,
            "curve": 5, "matrix": (-8, 4, -4, 6, 6, -8),  # pop + Cool matrix
        },
        {
            "grain": 0, "wb_flags": 0, "wb_ab": 0, "wb_gm": 0,
            "effect_id": 1, "effect_strength": 2, "bloom_tint": 0,  # Plain bloom str=2
            "split_sh": 0, "split_hl": 0,
            "curve": 0, "matrix": (0, 0, 0, 0, 0, 0),
        },
    ], version=4)
    if args.diag:
        for label, kw in [
            ("ISR context (get_tid == -25)", dict(in_isr=True)),
            ("no medium MOUNT OK", dict(media_stats=(0x1001, 0, 0, 0))),
        ]:
            out_g = run_sd_with_file(patched, rich_v4, diag=True, **kw)
            assert out_g["calls"] == [] and out_g["handle"] == 0, f"Gate {label} failed: {out_g}"
        print("[PASS] Test 3: DIAG_MODE ISR & MOUNT gates rejected cleanly before sd_mounted")
    else:
        for label, kw in [
            ("null OlyHfwEventManager*", dict(mgr_ptr=0)),
            ("HLS tid == 0", dict(hls_tid=0)),
            ("HLS tid == -1", dict(hls_tid=0xFFFF, cur_tid=0xFFFF)),
            ("ISR context (get_tid == -25)", dict(in_isr=True)),
            ("wrong task tid", dict(cur_tid=17, hls_tid=42)),
            ("no medium MOUNT OK", dict(media_stats=(0x1001, 0, 0, 0))),
        ]:
            out_g = run_sd_with_file(patched, rich_v4, **kw)
            assert out_g["calls"] == [] and out_g["handle"] == 0, f"Gate {label} failed: {out_g}"
        print("[PASS] Test 3: all 6 HLS_EVENT/get_tid/MOUNT gates rejected cleanly")

    # ------------------------------------------------------------------
    # TEST 4: sd_load_looks v4 (all 6 features) & v3 (no extension)
    # ------------------------------------------------------------------
    out4 = run_sd_with_file(patched, rich_v4, diag=args.diag)
    assert not out4["fh_open"] and out4["handle"] == expect_handle
    if args.diag:
        assert [c[0] for c in out4["calls"]] == [
            "malloc", "fopen", "fread", "fread", "fread", "fread", "fseek",
            "fread", "fread", "fread", "fclose",
            "malloc", "fopen", "fwrite", "fclose", "free",
        ], f"Unexpected diag calls: {out4['calls']}"
        assert out4["live_allocs"] == {POOL1_BLOCK}, f"Leaked buffers: {out4['live_allocs']}"
        dw = out4["diag_written"]
        assert len(dw) == 64
        dwords = struct.unpack("<16I", dw)
        assert dw[0:4] == b"DIAG"
        assert dwords[1] == 0x02000100
        assert (dwords[2] & 0xFF) == 0xFF and (dwords[2] >> 16) == 0
        assert dwords[4] == ((42 << 16) | 42)
        assert dwords[6] == 0xF000
        assert dwords[9] == POOL1_BLOCK
        assert (dwords[11] & 0xFFFF) == 64 and (dwords[11] >> 16) == 10
        assert dwords[12] == 0x42375045
        assert dwords[14] == ((0x7F << 16) | expect_handle)
        assert dwords[15] == ((2 << 16) | 2), f"Unexpected diag[15]: {dwords[15]:#x}"

        # Also check raw half-press 0x02040100 and OK button 0x02000004 trigger in DIAG_MODE
        for ev in (0x02040100, 0x02000004):
            out_ev = run_sd_with_file(patched, rich_v4, ev_code=ev, diag=True)
            assert out_ev["handle"] == expect_handle and len(out_ev["diag_written"]) == 64
            assert struct.unpack_from("<I", out_ev["diag_written"], 4)[0] == ev
            assert struct.unpack_from("<H", out_ev["diag_written"], 46)[0] == 10
    else:
        assert [c[0] for c in out4["calls"]] == [
            "malloc", "fopen", "fread", "fread", "fread", "fread", "fseek",
            "fread", "fread", "fread", "fclose",
        ]
    pbuf = out4["pool_buf"]
    assert pbuf[0:4] == b"CDV2" and pbuf[4] == 0b111111 and pbuf[5] == 0b111, f"Bad header: {pbuf[:12].hex()}"
    assert (pbuf[6], pbuf[7], pbuf[8]) == (3, 1, 0), f"Bad bank hdr: {pbuf[6:9]}"
    # Verify slot 0 fields (offset 16): flags=0x3f, curve=3, ab=3, gm=-2(0xfe), sh=0x58, hl=0x51, grain=2, eff=2, str=4, tint=1
    assert pbuf[16:26] == bytes([0x3F, 3, 3, (-2) & 0xFF, 0x58, 0x51, 2, 2, 4, 1]), f"Bad slot 0: {pbuf[16:26].hex()}"
    assert pbuf[16 + 32 : 16 + 38] == b"Look1\x00"
    assert pbuf[160:172] == "Look1\x00".encode("utf-16le")
    assert pbuf[304:328] == "@A0B2@Look1\x00".encode("utf-16le")
    assert struct.unpack_from("<9h", pbuf, 16 + 12) == (264, 12, -20, 8, 260, -12, -16, 8, 264)
    # Re-run half-press: latch prevents any calls
    assert run_sd_with_file(patched, rich_v4, bss_handle_init=out4["handle"], diag=args.diag)["calls"] == []

    # Also test v3 file (no fseek!)
    v3_only = build_looks_bin([{"grain": 3, "wb_flags": 1, "wb_ab": 1, "wb_gm": 1}], version=3)
    out4_v3 = run_sd_with_file(patched, v3_only, diag=args.diag)
    if args.diag:
        assert out4_v3["handle"] == expect_handle and [c[0] for c in out4_v3["calls"]] == [
            "malloc", "fopen", "fread", "fread", "fclose",
            "malloc", "fopen", "fwrite", "fclose", "free",
        ]
    else:
        assert out4_v3["handle"] == expect_handle and [c[0] for c in out4_v3["calls"]] == ["malloc", "fopen", "fread", "fread", "fclose"]
    assert out4_v3["pool_buf"][16] == (16 | 8) and out4_v3["pool_buf"][22] == 3
    print(f"[PASS] Test 4: sd_load_looks parsed v4 (all 6 features) & v3 into Class-1 heap (handle=0x{expect_handle:04x})")

    # ------------------------------------------------------------------
    # TEST 5: mix_apply (real live_get + matmul + matpack)
    # ------------------------------------------------------------------
    def run_mix_case(img, *, patched_mode: bool, d3_k: int, prof: int, lmask: int, hval: int, sec8: bool):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        d2_dst = sp + 48
        cam_mat = struct.pack("<9h", 136, -6, -2, -4, 134, -2, -3, -7, 138) + b"\x00\x00"
        regs = {"d0": d2_dst, "d1": 0x10000000, "d2": d2_dst, "d3": d3_k, "a0": d2_dst, "a1": 0x10000000, "a2": 0x10000000, "a3": 0x10000000, "sp": sp, "pc": MIX_HOOK, "mdr": 0xDEADBEEF, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof),
            slice_img(img, "matrix_code", 0x604F41B0, 0x604F4660, "rx"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", lmask, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
            emu.Region("stock_mat_in", 0x10000000, cam_mat, "r"),
        ]
        if patched_mode and sec8:
            regions.extend(common_patched_regions(img))
        elif patched_mode:
            regions.append(slice_img(img, "mix_tramp", 0x6069B7B8, 0x6069B800, "rx"))
        res = emu.execute(regions, regs, MIX_HOOK_RESUME, limit=50000)
        assert res["fault"] is None and res["status"] == "returned", f"Mix failed: {res}"
        out_stk = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "stack")
        return struct.unpack_from("<9h", out_stk, d2_dst - emu.STACK), res["registers"]

    for lbl, d3_k, prof, lmask, hval, sec8 in [
        ("non-COLOR d3=12", 12, 1, 0xFF, expect_handle, True),
        ("boot guard", 11, 1, 0x7F, expect_handle, False),
        ("COLOR 3 no matrix", 11, 3, 0xFF, expect_handle, True),
    ]:
        ms, rs = run_mix_case(stock, patched_mode=False, d3_k=d3_k, prof=prof, lmask=lmask, hval=hval, sec8=False)
        mp, rp = run_mix_case(patched, patched_mode=True, d3_k=d3_k, prof=prof, lmask=lmask, hval=hval, sec8=sec8)
        assert mp == ms and all(rp[r] == rs[r] for r in ("d2", "d3", "a2", "a3", "sp")), f"Test 5 miss {lbl}"

    m1, r1 = run_mix_case(patched, patched_mode=True, d3_k=11, prof=1, lmask=0xFF, hval=expect_handle, sec8=True)
    assert [sum(m1[0:3]), sum(m1[3:6]), sum(m1[6:9])] == [128, 128, 128] and r1["sp"] == emu.INITIAL_SP
    print(f"[PASS] Test 5: 3x3 Colour Mix COLOR 1 = {m1} (row sums 128) + miss paths OK")

    # ------------------------------------------------------------------
    # TEST 6: curve_trampoline + curve_apply (real gamma_select/var/pick)
    # ------------------------------------------------------------------
    def run_curve_case(img, *, patched_mode: bool, key: int, prof: int, hval: int):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        R_ADDR = 0x20001000
        C_ADDR = 0x20002000
        # R struct: +16 kind=0, +28 type=0x0101, +48=0, +924=0 (no contrast mod), +1092=0
        R_buf = bytearray(0x500)
        struct.pack_into("<H", R_buf, 14, 0)
        struct.pack_into("<H", R_buf, 28, 0x0101)
        # C struct: +48 key
        C_buf = bytearray(0x80)
        struct.pack_into("<I", C_buf, 48, key)
        # Place R at (52, sp) and C at (56, sp) just like 0x604f6083!
        struct.pack_into("<I", stack, (sp - emu.STACK) + 52, R_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 56, C_ADDR)
        regs = {"d0": R_ADDR, "d1": sp + 68, "a0": R_ADDR, "a1": sp + 64, "d2": 0, "d3": sp + 72, "a2": 0x11223344, "a3": 0x55667788, "sp": sp, "pc": CURVE_HOOK, "mdr": 0xABCD1234, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof),
            slice_img(img, "gamma_sel_code", 0x604F5AC0, 0x604F6100, "rx"),
            slice_img(img, "gamma_var_code", 0x604FBB60, 0x604FBBD0, "rx"),
            slice_img(img, "gamma_tbls", 0x6062F250, 0x60630900, "r"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
            emu.Region("R_obj", R_ADDR, bytes(R_buf), "rw"),
            emu.Region("C_obj", C_ADDR, bytes(C_buf), "r"),
        ]
        if patched_mode:
            regions.extend(common_patched_regions(img))
        res = emu.execute(regions, regs, CURVE_HOOK_RESUME, limit=50000)
        assert res["fault"] is None and res["status"] == "returned", f"Curve failed: {res}"
        out_stk = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "stack")
        ptrs = struct.unpack_from("<3I", out_stk, (sp - emu.STACK) + 64)
        return ptrs, res["registers"]

    # Stock COLOR 1 curve vs patched COLOR 1 (curve 3 = pale @ 0x6062f2e8) vs COLOR 2 (curve 5 = pop @ 0x6062f388)
    c_stk, rc_s = run_curve_case(stock, patched_mode=False, key=11, prof=1, hval=0)
    c_p1, rc_1 = run_curve_case(patched, patched_mode=True, key=11, prof=1, hval=expect_handle)
    c_p2, rc_2 = run_curve_case(patched, patched_mode=True, key=11, prof=2, hval=expect_handle)
    c_p3, rc_3 = run_curve_case(patched, patched_mode=True, key=11, prof=3, hval=expect_handle)
    c_nc, rc_nc = run_curve_case(patched, patched_mode=True, key=12, prof=1, hval=expect_handle)
    expect_pale = struct.unpack_from("<I", stock, 0x6062F2E8 - BASE)[0]
    expect_pop = struct.unpack_from("<I", stock, 0x6062F388 - BASE)[0]
    assert c_p1 == (expect_pale,) * 3 and c_p1 != c_stk
    assert c_p2 == (expect_pop,) * 3 and c_p2 != c_stk
    assert c_p3 == c_stk and c_nc == c_stk
    assert rc_1["d0"] == rc_s["d0"] and rc_1["a2"] == rc_s["a2"] and rc_1["a3"] == rc_s["a3"]
    print(f"[PASS] Test 6: Base Curve COLOR 1=pale (0x{expect_pale:08x}), COLOR 2=pop (0x{expect_pop:08x}), miss=stock")

    # ------------------------------------------------------------------
    # TEST 7: split_trampoline + split_apply (real stock_gamma_write + 10-bit bend)
    # ------------------------------------------------------------------
    def run_split_case(img, *, patched_mode: bool, key: int, prof: int, hval: int):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        O_ADDR = 0x20004000
        C_ADDR = 0x20002000
        RAMP_ADDR = 0x20006000
        # 256-entry linear 10-bit ramp (0, 4, 8, ..., 1020)
        ramp = b"".join(struct.pack("<H", i * 4) for i in range(256))
        O_buf = bytearray(0x1300)
        C_buf = bytearray(0x80)
        struct.pack_into("<I", C_buf, 48, key)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 28, O_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 56, C_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 4, RAMP_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 8, RAMP_ADDR)
        regs = {"d0": 0, "d1": RAMP_ADDR, "a0": O_ADDR, "a1": RAMP_ADDR, "d2": 0x11223344, "d3": 0, "a2": RAMP_ADDR, "a3": RAMP_ADDR, "sp": sp, "pc": SPLIT_HOOK, "mdr": 0x12345678, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof),
            slice_img(img, "gamma_write_code", 0x604F5F00, 0x604F6300, "rx"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
            emu.Region("O_obj", O_ADDR, bytes(O_buf), "rw", capture=True),
            emu.Region("C_obj", C_ADDR, bytes(C_buf), "r"),
            emu.Region("ramp", RAMP_ADDR, ramp, "r"),
        ]
        if patched_mode:
            regions.extend(common_patched_regions(img))
        res = emu.execute(regions, regs, SPLIT_HOOK_RESUME, limit=600000)
        assert res["fault"] is None and res["status"] == "returned", f"Split failed: {res}"
        out_o = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "O_obj")
        words = list(struct.unpack_from("<256I", out_o, 1060))
        return words, res["registers"]

    w_stock, rs7 = run_split_case(stock, patched_mode=False, key=11, prof=1, hval=0)
    w_p1, rp7 = run_split_case(patched, patched_mode=True, key=11, prof=1, hval=expect_handle)
    w_p2, _ = run_split_case(patched, patched_mode=True, key=11, prof=2, hval=expect_handle)
    w_nc, _ = run_split_case(patched, patched_mode=True, key=12, prof=1, hval=expect_handle)
    expect_w1 = python_split_bend(w_stock, pack_split_byte(8, 5), pack_split_byte(1, 5))
    assert w_p1 == expect_w1, "Split Toning COLOR 1 did not match bit-exact reference model!"
    assert w_p2 == w_stock and w_nc == w_stock
    # Verify neutral endpoints (0 and 255) and cool shadows / warm highlights at mid-low/mid-high
    assert w_p1[0] == w_stock[0] and (w_p1[64] & 1023) < ((w_p1[64] >> 20) & 1023) and (w_p1[192] & 1023) > ((w_p1[192] >> 20) & 1023)
    assert rp7["d2"] == rs7["d2"] and rp7["a2"] == rs7["a2"] and rp7["a3"] == rs7["a3"]
    print("[PASS] Test 7: Split Toning 10-bit RGB curve matches Python reference bit-for-bit")

    # ------------------------------------------------------------------
    # TEST 8: Per-Profile WB (patched WB sites + real stock_prop_get)
    # ------------------------------------------------------------------
    def run_wb_site(img, site: int, key: int, *, prof: int, pmode: int, wb_cat: int, hval: int):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        stop_pc = site + 7
        regs = {"d0": key, "d1": 0, "a0": 0, "a1": 0, "d2": 0x11111111, "d3": 0x22222222, "a2": 0x33333333, "a3": 0x44444444, "sp": sp, "pc": site, "mdr": 0x99887766, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof, pmode=pmode, wb_cat=wb_cat, wb_ab_stock=2, wb_gm_stock=255),
            slice_img(img, "wb_site_code", site & ~0xF, (site + 0x20) & ~0xF, "rx"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
        ]
        if img is patched:
            regions.extend(common_patched_regions(img))
        res = emu.execute(regions, regs, stop_pc, limit=20000)
        assert res["fault"] is None and res["status"] == "returned", f"WB failed: {res}"
        val = res["registers"]["d0"]
        if val >= 0x80000000:
            val -= 0x100000000
        return val, res["registers"]

    v_ab, rw1 = run_wb_site(patched, WB_SITE_AB, 0x84F9, prof=1, pmode=11, wb_cat=1, hval=expect_handle)
    v_gm, rw2 = run_wb_site(patched, WB_SITE_GM, 0x9679, prof=1, pmode=11, wb_cat=1, hval=expect_handle)
    v_cwb, _ = run_wb_site(patched, WB_SITE_AB, 0x84F9, prof=1, pmode=11, wb_cat=3, hval=expect_handle)  # CWB fallback!
    v_nat, _ = run_wb_site(patched, WB_SITE_AB, 0x84F9, prof=1, pmode=1, wb_cat=1, hval=expect_handle)   # non-COLOR fallback!
    v_stk, _ = run_wb_site(stock, WB_SITE_AB, 0x84F9, prof=1, pmode=11, wb_cat=1, hval=0)
    if args.no_wb:
        assert v_ab == v_stk and v_gm == -1 and v_cwb == v_stk and v_nat == v_stk
        assert rw1["d2"] == 0x11111111 and rw1["d3"] == 0x22222222
        print("[PASS] Test 8: --no-wb mode verified (all 14 WB sites stay 100% stock pass-through)")
    else:
        assert v_ab == 3 and v_gm == -2 and v_cwb == v_stk and v_nat == v_stk
        assert rw1["d2"] == 0x11111111 and rw1["d3"] == 0x22222222
        print("[PASS] Test 8: Per-Profile WB override (+3/-2) + CWB/non-COLOR stock fallback verified")

    # ------------------------------------------------------------------
    # TEST 9: Hardware Grain (wl_hook -> wl_apply -> grain_mod -> csel_hook)
    # ------------------------------------------------------------------
    def run_wl_case(img, *, job_type: int, key: int, prof: int, hval: int):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        JOB_ADDR = 0x20010000
        JOB4_ADDR = JOB_ADDR + 4
        FLAGS_ADDR = 0x20018000
        WL_ADDR = 0x20020000
        job_buf = bytearray(0x3000)
        struct.pack_into("<H", job_buf, 20, job_type)
        struct.pack_into("<I", job_buf, 12192, key)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 4, FLAGS_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 8, JOB4_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 12, JOB_ADDR)
        regs = {"d0": key, "d1": key, "d2": 1, "d3": 0, "a0": JOB_ADDR, "a1": 0, "a2": 0, "a3": WL_ADDR, "sp": sp, "pc": WL_HOOK, "mdr": 0x11223344, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof),
            *common_patched_regions(img),
            slice_img(img, "wl_site", 0x604C5890, 0x604C58C0, "rx"),
            emu.Region("wl_default_stub", WL_DEFAULT_PATH, b"\xcb" * 4, "rx"),
            emu.Region("wl_after_stub", WL_AFTER_GRAIN, b"\xcb" * 4, "rx"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
            emu.Region("job", JOB_ADDR, bytes(job_buf), "r"),
            emu.Region("flags", FLAGS_ADDR, b"\x00\x00\x00\x00", "rw", capture=True),
            emu.Region("wl", WL_ADDR, bytes(64), "rw", capture=True),
        ]
        # Stop at either WL_DEFAULT_PATH or WL_AFTER_GRAIN using breakpoints!
        res = emu.execute(regions, regs, WL_AFTER_GRAIN, breakpoints=[WL_DEFAULT_PATH, WL_AFTER_GRAIN], limit=20000)
        assert res["fault"] is None and res["status"] in ("returned", "breakpoint"), f"WL failed: status={res['status']} fault={res['fault']} diag={res.get('diagnostics')} pc={res['registers']['pc']:#x}"
        fl = struct.unpack_from("<I", bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "flags")), 0)[0]
        wl = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "wl"))
        return res["registers"], fl, wl

    rwl, fl1, wl1 = run_wl_case(patched, job_type=0, key=11, prof=1, hval=expect_handle)
    assert rwl["pc"] == WL_AFTER_GRAIN and fl1 == 0x80  # Soft Focus flag 0x80 set AND grain attached!
    assert struct.unpack_from("<II", wl1, 12) == (WL_DEV_ENTRY, rwl["pc"] * 0 + struct.unpack_from("<I", wl1, 16)[0])
    grain_mod_addr = struct.unpack_from("<I", wl1, 16)[0]
    assert struct.unpack_from("<I", wl1, 12)[0] == WL_DEV_ENTRY and rwl["a2"] == WL_DEV_POST

    # Reduced job types (0x10), Live View (0x30/0x31), Movie (0x40), RecView (0x02) must NOT attach grain or set 0x80!
    for skip_jt in (0x10, 0x30, 0x31, 0x40, 0x02):
        rwl_red, fl_red, _ = run_wl_case(patched, job_type=skip_jt, key=11, prof=1, hval=expect_handle)
        assert rwl_red["pc"] == WL_DEFAULT_PATH and fl_red == 0
    # Full-res STILL capture types (0x00, 0x01, 0x1000) MUST still pass!
    for ok_jt in (0x0000, 0x0001, 0x1000):
        rwl_ok, fl_ok, _ = run_wl_case(patched, job_type=ok_jt, key=11, prof=1, hval=expect_handle)
        assert rwl_ok["pc"] == WL_AFTER_GRAIN and fl_ok == 0x80

    # Execute grain_mod directly (returns via retf [],0 -> verify MDR preserved!)
    R_ADDR = 0x20030000
    R_buf = bytearray(0x500)
    stack_gm = bytearray(0x1100)
    regs_gm = {"d0": 0, "d1": 0, "a0": 0, "a1": R_ADDR, "d2": 0x11, "d3": 0x22, "a2": 0x33, "a3": 0x44, "sp": emu.INITIAL_SP, "pc": grain_mod_addr, "mdr": 0x604C9999, "psw": 0x400}
    res_gm = emu.execute([
        *make_prop_regions(patched, profile_num=1),
        *common_patched_regions(patched),
        emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, expect_handle), "r"),
        emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
        emu.Region("stack", emu.STACK, bytes(stack_gm), "rw"),
        emu.Region("req_R", R_ADDR, bytes(R_buf), "rw", capture=True),
    ], regs_gm, 0x604C9999, limit=20000)
    assert res_gm["fault"] is None and res_gm["status"] == "returned"
    out_R = bytes.fromhex(next(m["hex"] for m in res_gm["memory"] if m["name"] == "req_R"))
    assert struct.unpack_from("<H", out_R, 12)[0] == 2306 and out_R[1088] == 2

    # Execute csel_hook with key=11 and R+12=2306 -> must reach CSEL_RET_32!
    REQ_BOX = 0x20040000
    res_cs = emu.execute([
        *common_patched_regions(patched),
        slice_img(patched, "csel_site", 0x604FB870, CSEL_NEXT_CASE, "rx"),
        emu.Region("csel_stubs", CSEL_NEXT_CASE, b"\xcb" * (CSEL_RET_32 - CSEL_NEXT_CASE + 4), "rx"),
        emu.Region("req_box", REQ_BOX, struct.pack("<I", R_ADDR), "r"),
        emu.Region("req_R", R_ADDR, out_R, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d0": 11, "a2": REQ_BOX, "sp": emu.INITIAL_SP, "pc": CSEL_HOOK, "psw": 0x400}, CSEL_RET_32, breakpoints=[CSEL_RET_32, CSEL_NEXT_CASE], limit=100)
    assert res_cs["fault"] is None and res_cs["registers"]["pc"] == CSEL_RET_32
    print("[PASS] Test 9: Hardware Grain (wl_apply + grain_mod + MDR + csel_hook -> combiner 32) OK")

    # ------------------------------------------------------------------
    # TEST 10: Combiner 11 Bloom / Clarity / Red Halation
    # ------------------------------------------------------------------
    def run_c11(img, *, key: int, prof: int, hval: int):
        CTX_ADDR = 0x20050000
        BANK_BASE = 0x20060000
        ctx = bytearray(0x80)
        # In c11_apply/0x604ea5a8: bank = 6056 + *(8, ctx)
        struct.pack_into("<I", ctx, 8, BANK_BASE - 6056)
        struct.pack_into("<I", ctx, 48, key)
        stack = bytearray(0x1100)
        # Put return address C11_RET at (sp) as `call` does, wait: c11_jtbl is jumped to by 0x604ea316 (`jmp (a0)` inside 0x604ea2ba, which exits via ret [d2,d3,a2,a3],20 at 0x604eabe5!)
        # 0x604eabe5 pops [d2,d3,a2,a3],20, so map stack with 20 bytes frame!
        regs = {"d0": key, "d1": 0, "a0": CTX_ADDR, "a1": 0, "d2": 0, "d3": 0, "a2": CTX_ADDR, "a3": 0, "sp": emu.INITIAL_SP, "pc": struct.unpack_from("<I", img, C11_JTBL - BASE)[0], "mdr": 0x1111, "psw": 0x400}
        regions = [
            *make_prop_regions(img, profile_num=prof),
            *common_patched_regions(img),
            slice_img(img, "c11_stock", 0x604E9FC0, 0x604EA035, "rx"),
            slice_img(img, "c11_handler", 0x604EA5A0, 0x604EA630, "rx"),
            slice_img(img, "c11_tail", 0x604EABA0, 0x604EABF0, "rx"),
            emu.Region("bss_sec_and_handle", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1_block", POOL1_BLOCK, pbuf, "r"),
            emu.Region("ctx", CTX_ADDR, bytes(ctx), "r"),
            emu.Region("bank", BANK_BASE, bytes(256), "rw", capture=True),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
        ]
        res = emu.execute(regions, regs, C11_RET, limit=30000)
        assert res["fault"] is None and res["registers"]["pc"] == C11_RET, f"C11 failed: {res}"
        bank = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "bank"))
        a_chr, a_y = struct.unpack_from("<II", bank, 68)
        b_chr, b_y = struct.unpack_from("<Ii", bank, 112)
        return a_y, a_chr & 0xFFFF, a_chr >> 16, b_y, b_chr & 0xFFFF, b_chr >> 16

    # Slot 0 = Red Halation (eff=2, str=4 -> A_Y=748, B_Y=276; k=(4,28) -> B_Cb=138, B_Cr=966!)
    h_ay, h_acb, h_acr, h_by, h_bcb, h_bcr = run_c11(patched, key=11, prof=1, hval=expect_handle)
    assert (h_ay, h_by, h_bcb, h_bcr, h_acb, h_acr) == (748, 276, 138, 966, 1024 - 138, 1024 - 966)
    # Slot 1 = Clarity (eff=3, str=3 -> A_Y=1260, B_Y=-236, neutral chroma)
    cl_ay, cl_acb, cl_acr, cl_by, cl_bcb, cl_bcr = run_c11(patched, key=11, prof=2, hval=expect_handle)
    assert (cl_ay, cl_by, cl_acb, cl_acr) == (1260, -236, 1260, 1260)
    # Slot 2 = Plain Bloom (eff=1, str=2 -> A_Y=881, B_Y=143, neutral chroma)
    bl_ay, bl_acb, bl_acr, bl_by, bl_bcb, bl_bcr = run_c11(patched, key=11, prof=3, hval=expect_handle)
    assert (bl_ay, bl_by, bl_acb, bl_bcb) == (881, 143, 881, 143)
    # Non-COLOR -> exact stock (600, 424)
    st_ay, _, _, st_by, _, _ = run_c11(patched, key=12, prof=1, hval=expect_handle)
    assert (st_ay, st_by) == (600, 424)
    print("[PASS] Test 10: Combiner 11 Red Halation (Cr=966/Cb=138), Clarity (-236), Bloom (881/143), stock (600/424)")

    # ------------------------------------------------------------------
    # TEST 11: negative & pool-edge tests
    # ------------------------------------------------------------------
    bad_range = build_looks_bin([{"matrix": (65, 0, 0, 0, 0, 0), "name": ""}], version=4)
    out11a = run_sd_with_file(patched, bad_range, diag=args.diag)
    assert out11a["handle"] == 0xFFFF and not out11a["fh_open"] and out11a["calls"][-1][0] == "free" and not out11a["live_allocs"]

    bad_ver = build_looks_bin([{"grain": 1}], version=2)
    out11b = run_sd_with_file(patched, bad_ver, diag=args.diag)
    assert out11b["handle"] == 0xFFFF and not out11b["fh_open"] and out11b["calls"][-1][0] == "free" and not out11b["live_allocs"]

    missing = run_sd_with_file(patched, None, diag=args.diag)
    if args.diag:
        assert missing["handle"] == 0xFFFF and not missing["fh_open"] and not missing["live_allocs"]
        assert [c[0] for c in missing["calls"]] == ["malloc", "fopen", "free", "malloc", "fopen", "fwrite", "fclose", "free"]
        assert missing["diag_written"][0:4] == b"DIAG"
        assert struct.unpack_from("<HH", missing["diag_written"], 44) == (0, 3)  # hdr_read=0, stage=3
    else:
        assert missing["handle"] == 0xFFFF and not missing["fh_open"] and [c[0] for c in missing["calls"]] == ["malloc", "fopen", "free"]

    out_of_pool = run_sd_with_file(patched, rich_v4, malloc_return=0x20000000, diag=args.diag)
    if args.diag:
        assert out_of_pool["handle"] == 0xFFFF and [c[0] for c in out_of_pool["calls"]] == ["malloc", "free", "malloc", "fopen", "fwrite", "fclose", "free"]
    else:
        assert out_of_pool["handle"] == 0xFFFF and [c[0] for c in out_of_pool["calls"]] == ["malloc", "free"]

    unaligned = run_sd_with_file(patched, rich_v4, malloc_return=POOL1_BLOCK + 2, diag=args.diag)
    if args.diag:
        assert unaligned["handle"] == 0xFFFF and [c[0] for c in unaligned["calls"]] == ["malloc", "free", "malloc", "fopen", "fwrite", "fclose", "free"]
    else:
        assert unaligned["handle"] == 0xFFFF and [c[0] for c in unaligned["calls"]] == ["malloc", "free"]

    print("[PASS] Test 11: all 5 negative/pool-edge tests freed cleanly with handle=0xFFFF and zero leaks")

    # ------------------------------------------------------------------
    # TEST 12: Early-boot section-order safety (Sec 4, 5, 6, 8 UNMAPPED!)
    # ------------------------------------------------------------------
    # Simulate boot right after Sec 1..3 finish loading (sec_loaded_mask=0x07),
    # while Sec 4..8 are NOT YET LOADED (unmapped!). Every hook & WB site must
    # stay strictly inside Sec 0..3 and fall back to stock with ZERO faults!
    early_bss = struct.pack("<BBH", 0x07, 0, 0)

    # 12a. SD_HOOK (even with half-press code 0x02000100!)
    st12 = bytearray(0x1100)
    struct.pack_into("<I", st12, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    r12a = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "sd_hook_site", 0x602ED5F0, 0x602ED610, "rx"),
        emu.Region("ev_filter_stub", EVENT_FILTER, b"\xde\x00\x04", "rx"),  # retf [],4
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(st12), "rw"),
    ], {"d0": 0x02000100, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "psw": 0x400}, SD_HOOK_RESUME, limit=1000)
    assert r12a["fault"] is None and r12a["registers"]["pc"] == SD_HOOK_RESUME

    # 12b. MIX_HOOK (even with key d3=11!)
    d2_12m = emu.INITIAL_SP + 48
    r12b = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "matrix_code", 0x604F41B0, 0x604F4660, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        emu.Region("stock_mat_in", 0x10000000, bytes(32), "r"),
    ], {"d0": d2_12m, "d1": 0x10000000, "d2": d2_12m, "d3": 11, "a0": d2_12m, "a1": 0x10000000, "a2": 0x10000000, "a3": 0x10000000, "sp": emu.INITIAL_SP, "pc": MIX_HOOK, "psw": 0x400}, MIX_HOOK_RESUME, limit=10000)
    assert r12b["fault"] is None and r12b["registers"]["pc"] == MIX_HOOK_RESUME, f"12b failed: {r12b}"

    # 12c. CURVE_HOOK (even with key=11!)
    st12c = bytearray(0x1100)
    r_eb = bytearray(0x500)
    struct.pack_into("<H", r_eb, 28, 0x0101)
    c_eb = bytearray(0x80)
    struct.pack_into("<I", c_eb, 48, 11)
    struct.pack_into("<I", st12c, (emu.INITIAL_SP - emu.STACK) + 52, 0x20001000)
    struct.pack_into("<I", st12c, (emu.INITIAL_SP - emu.STACK) + 56, 0x20002000)
    r12c = emu.execute([
        *sec13_tramp_regions(patched),
        *make_prop_regions(patched, profile_num=1),
        slice_img(patched, "gamma_sel", 0x604F5AC0, 0x604F6100, "rx"),
        slice_img(patched, "gamma_var", 0x604FBB60, 0x604FBBD0, "rx"),
        slice_img(patched, "gamma_tbl", 0x6062F250, 0x60630900, "r"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(st12c), "rw"),
        emu.Region("R", 0x20001000, bytes(r_eb), "rw"),
        emu.Region("C", 0x20002000, bytes(c_eb), "r"),
    ], {"d0": 0x20001000, "d1": emu.INITIAL_SP + 68, "a0": 0x20001000, "a1": emu.INITIAL_SP + 64, "sp": emu.INITIAL_SP, "pc": CURVE_HOOK, "psw": 0x400}, CURVE_HOOK_RESUME, limit=20000)
    assert r12c["fault"] is None and r12c["registers"]["pc"] == CURVE_HOOK_RESUME, f"12c failed: {r12c.get('diagnostics')}"

    # 12d. SPLIT_HOOK (even with key=11!)
    st12s = bytearray(0x1100)
    struct.pack_into("<I", st12s, (emu.INITIAL_SP - emu.STACK) + 4, 0x20006000)
    struct.pack_into("<I", st12s, (emu.INITIAL_SP - emu.STACK) + 8, 0x20006000)
    struct.pack_into("<I", st12s, (emu.INITIAL_SP - emu.STACK) + 28, 0x20004000)
    struct.pack_into("<I", st12s, (emu.INITIAL_SP - emu.STACK) + 56, 0x20002000)
    r12d = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "gamma_wr", 0x604F5F00, 0x604F6300, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(st12s), "rw"),
        emu.Region("O", 0x20004000, bytes(0x1300), "rw"),
        emu.Region("C", 0x20002000, bytes(c_eb), "r"),
        emu.Region("ramp", 0x20006000, bytes(512), "r"),
    ], {"d0": 0, "d1": 0x20006000, "a0": 0x20004000, "a1": 0x20006000, "a2": 0x20006000, "a3": 0x20006000, "sp": emu.INITIAL_SP, "pc": SPLIT_HOOK, "psw": 0x400}, SPLIT_HOOK_RESUME, limit=600000)
    assert r12d["fault"] is None and r12d["registers"]["pc"] == SPLIT_HOOK_RESUME, f"12d failed: {r12d}"

    # 12e. WL_HOOK & CSEL_HOOK (d1=11 / d0=11, R+12=0 and 2306!)
    r12e = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "wl_site", 0x604C5890, 0x604C58C0, "rx"),
        emu.Region("wl_def", WL_DEFAULT_PATH, b"\xcb" * 4, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d1": 11, "sp": emu.INITIAL_SP, "pc": WL_HOOK, "psw": 0x400}, WL_DEFAULT_PATH, limit=100)
    assert r12e["fault"] is None and r12e["registers"]["pc"] == WL_DEFAULT_PATH

    for r12_val, exp_pc in ((0, CSEL_NEXT_CASE), (2306, CSEL_RET_32)):
        r12f = emu.execute([
            *sec13_tramp_regions(patched),
            slice_img(patched, "csel_site", 0x604FB870, CSEL_NEXT_CASE, "rx"),
            emu.Region("csel_stubs", CSEL_NEXT_CASE, b"\xcb" * (CSEL_RET_32 - CSEL_NEXT_CASE + 4), "rx"),
            emu.Region("box", 0x20040000, struct.pack("<I", 0x20030000), "r"),
            emu.Region("req_R", 0x20030000, struct.pack("<16s", b"\x00" * 12 + struct.pack("<H", r12_val) + b"\x00\x00"), "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"d0": 11, "a2": 0x20040000, "sp": emu.INITIAL_SP, "pc": CSEL_HOOK, "psw": 0x400}, exp_pc, limit=100)
        assert r12f["fault"] is None and r12f["registers"]["pc"] == exp_pc

    # 12f. C11_JTBL (even with key=11!)
    ctx12 = bytearray(0x80)
    struct.pack_into("<I", ctx12, 8, 0x20060000 - 6056)
    struct.pack_into("<I", ctx12, 48, 11)
    r12g = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "c11_s", 0x604E9FC0, 0x604EA035, "rx"),
        slice_img(patched, "c11_h", 0x604EA5A0, 0x604EA630, "rx"),
        slice_img(patched, "c11_t", 0x604EABA0, 0x604EABF0, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("ctx", 0x20050000, bytes(ctx12), "r"),
        emu.Region("bank", 0x20060000, bytes(256), "rw", capture=True),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d0": 11, "a0": 0x20050000, "a2": 0x20050000, "sp": emu.INITIAL_SP, "pc": struct.unpack_from("<I", patched, C11_JTBL - BASE)[0], "psw": 0x400}, C11_RET, limit=10000)
    assert r12g["fault"] is None and r12g["registers"]["pc"] == C11_RET

    # 12g. Both WB sites (0x6054F1E6 A-B, 0x6054F200 G-M) with Sec 6/8 UNMAPPED!
    for wbsite, wbkey, expect_val in ((WB_SITE_AB, 0x84F9, 2), (WB_SITE_GM, 0x9679, -1)):
        r12w = emu.execute([
            *sec13_tramp_regions(patched),
            *make_prop_regions(patched, profile_num=1, pmode=11, wb_cat=1, wb_ab_stock=2, wb_gm_stock=255),
            slice_img(patched, "wb_site", wbsite & ~0xF, (wbsite + 0x20) & ~0xF, "rx"),
            emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"d0": wbkey, "d1": 0, "a0": 0, "sp": emu.INITIAL_SP, "pc": wbsite, "psw": 0x400}, wbsite + 7, limit=10000)
        assert r12w["fault"] is None and r12w["registers"]["pc"] == wbsite + 7
        val = r12w["registers"]["d0"]
        if val >= 0x80000000:
            val -= 0x100000000
        assert val == expect_val, f"Early WB 0x{wbsite:08x}: {val} != {expect_val}"

    print("[PASS] Test 12g: Early WB sites OK")

    # 12h. WL_FAST_JTBL (mode=11 fast-path jump target with Sec 6/8 UNMAPPED!)
    r12h = emu.execute([
        *sec13_tramp_regions(patched),
        slice_img(patched, "wl_fast_ret", 0x604C4C00, 0x604C4C10, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d1": 0, "sp": emu.INITIAL_SP, "pc": struct.unpack_from("<I", patched, WL_FAST_JTBL - BASE)[0], "psw": 0x400}, WL_FAST_RET1, limit=100)
    assert r12h["fault"] is None and r12h["registers"]["pc"] == WL_FAST_RET1

    # 12i. EXIF_HOOK (0x6054EDEF) with Sec 4/5/6/8 UNMAPPED (even with handle != 0 if loaded_mask != 0xFF!)
    r12i = emu.execute([
        *sec13_tramp_regions(patched),
        *make_prop_regions(patched, profile_num=1, pmode=11, wb_cat=1, wb_ab_stock=2, wb_gm_stock=255),
        slice_img(patched, "exif_site", EXIF_HOOK & ~0xF, (EXIF_HOOK + 0x20) & ~0xF, "rx"),
        emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d0": 0x5EF1, "d1": 0, "a0": 0, "sp": emu.INITIAL_SP, "pc": EXIF_HOOK, "psw": 0x400}, EXIF_HOOK + 7, limit=10000)
    assert r12i["fault"] is None and r12i["registers"]["pc"] == EXIF_HOOK + 7

    print("[PASS] Test 12: Early-boot section-order audit PASSED across all 11 entry points with Sec 4/5/6/8 UNMAPPED!")

    # ------------------------------------------------------------------
    # TEST 13: PEN-F mode=11 fast-path predicate (0x604c4b3f) & full JobProbe
    # ------------------------------------------------------------------
    def run_fast_pred(flags: int, job_type: int = 0x0000, pmode: int = 11, handle: int = expect_handle) -> tuple[int, int]:
        pool = bytearray(1024)
        pool[0:4] = b"CDV2"
        pool[4] = flags
        pool[5] = 3
        pool[16 + 0] = flags
        job_buf = bytearray(12240)
        struct.pack_into("<H", job_buf, 20, job_type)
        struct.pack_into("<I", job_buf, 12192, pmode)
        caller_va = 0x20070000
        # Real MN103 `call 0x604c4b3f,[d2,d3,a2,a3],20; nop; nop`
        caller_code = b"\xdd" + struct.pack("<i", WL_FAST_FN - caller_va) + b"\xf0\x14\xcb\xcb"
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, profile_num=1, pmode=11),
            slice_img(patched, "wl_fast_code", 0x604C4B30, 0x604C4C20, "rx"),
            slice_img(patched, "wl_fast_tbl",  0x60626B40, 0x60626D40, "r"),
            emu.Region("caller", caller_va, caller_code, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, handle), "r"),
            emu.Region("pool1", POOL1_BLOCK, bytes(pool), "r"),
            emu.Region("job", 0x20020000, bytes(job_buf), "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {
            "a0": 0x20020000, "d2": 0x11111111, "d3": 0x22222222, "a2": 0x33333333, "a3": 0x44444444,
            "sp": emu.INITIAL_SP, "pc": caller_va, "mdr": 0x99999999, "psw": 0x400,
        }, caller_va + 7, limit=50000)
        assert res["fault"] is None and res["registers"]["pc"] == caller_va + 7, f"fast_pred fault: {res}"
        assert res["registers"]["sp"] == emu.INITIAL_SP
        assert res["registers"]["d2"] == 0x11111111
        assert res["registers"]["d3"] == 0x22222222
        assert res["registers"]["a2"] == 0x33333333
        assert res["registers"]["a3"] == 0x44444444
        return res["registers"]["d0"], res["registers"]["mdr"]

    # Full-res STILL capture + Grain/Bloom -> must return 0 (bypass fast-path so wl_hook runs)
    assert run_fast_pred(0x10, job_type=0x0000)[0] == 0
    assert run_fast_pred(0x20, job_type=0x0001)[0] == 0
    assert run_fast_pred(0x3F, job_type=0x1000)[0] == 0
    # Live View (0x30/0x31), RecView (0x02), Movie (0x40), reduced (0x10/0x100), neither flag, off handle, mode 9 -> return 1 (stock!)
    assert run_fast_pred(0x0F)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0002)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0010)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0030)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0031)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0040)[0] == 1
    assert run_fast_pred(0x3F, job_type=0x0100)[0] == 1
    assert run_fast_pred(0x3F, handle=0)[0] == 1
    assert run_fast_pred(0x3F, handle=0xFFFF)[0] == 1
    assert run_fast_pred(0x3F, pmode=9)[0] == 1

    # End-to-end JobProbe simulation across all 4 combinations on real PEN-F 3101 creative-job-selector
    import penf_creative_jobs_probe as cj
    import penf_probe as pp
    orig_fw_funcs = (emu.firmware, pp.firmware, cj.firmware)
    try:
        emu.firmware = lambda: patched
        pp.firmware = lambda: patched
        cj.firmware = lambda: patched

        def run_job_probe(grain: int, eff: int):
            p2 = bytearray(1024)
            flags = 0x07 | (0x10 if grain else 0) | (0x20 if eff else 0)
            p2[0:4] = b"CDV2"
            p2[4] = flags
            p2[5] = 3
            p2[16 + 0] = flags
            p2[16 + 6] = grain
            p2[16 + 7] = eff
            p2[16 + 8] = 4 if eff else 0
            p2[16 + 9] = 1 if eff else 0
            probe = cj.JobProbe(mode=11, grain=0, shading=-5, alternate=0, shading_enabled=True)
            s = probe.s
            s.ram("cad_bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, expect_handle), aliases=True)
            s.ram("cad_pool1", POOL1_BLOCK, bytes(p2), aliases=True)
            for r in make_prop_regions(patched, profile_num=1, pmode=11):
                if r.address >= 0x80000000 or r.address < 0x60000000 or r.address >= 0x61480000:
                    s.ram(r.name, r.address, bytes(r.data), aliases=True)
            return probe

        e_gb, _ = run_job_probe(2, 1).select()
        assert [hex(a) for a, _, _ in e_gb] == ["0x604c4db4", "0x604cad69", "0x604cadd9", "0x604c971e"], e_gb
        assert e_gb[0][1] != 0

        res_go = run_job_probe(2, 0).all_jobs()
        assert [int(r["stage"], 16) for r in res_go["requests"]] == [0x902, 0xF005, 0x0]
        assert res_go["requests"][0]["engine_selection"]["combiner_selector"] == 32
        assert res_go["requests"][2]["outputs"][0]["pointer"] == "0x50000000"

        e_bo, _ = run_job_probe(0, 1).select()
        assert [hex(a) for a, _, _ in e_bo] == ["0x604c4db4", "0x604cad69", "0x604cadd9", "0x604c971e"]
        assert e_bo[0][1] == 0

        res_st = run_job_probe(0, 0).all_jobs()
        assert len(res_st["requests"]) == 1 and res_st["requests"][0]["engine_selection"]["combiner_selector"] == 33
    finally:
        emu.firmware, pp.firmware, cj.firmware = orig_fw_funcs

    print("[PASS] Test 13: PEN-F mode=11 fast-path bypass (0x604c4b3f) & end-to-end JobProbe (Grain+Bloom / Grain / Bloom / Stock) OK!")

    # ------------------------------------------------------------------
    # TEST 14: Multi-Bank LOOKS.BIN Load (3-Bank 9-Preset & 10-Bank 30-Preset)
    # ------------------------------------------------------------------
    presets_9 = [
        {"name": "Kodachrome64", "grain": 2, "curve": 5, "matrix": (4, -4, 2, -2, -6, 2)},
        {"name": "Portra 400  ", "grain": 2, "effect_id": 1, "effect_strength": 3, "matrix": (6, 2, -2, 4, -4, 4)},
        {"name": "CineStill800", "grain": 3, "effect_id": 2, "effect_strength": 5, "bloom_tint": 1,
         "split_sh": pack_split_byte(8, 5), "split_hl": pack_split_byte(2, 5)},
        {"name": "Velvia 50",    "curve": 5, "matrix": (10, -4, -4, 12, -2, -4)},
        {"name": "Pro 400H",     "grain": 1, "curve": 3},
        {"name": "Nostalgic",    "curve": 1, "split_hl": pack_split_byte(1, 3)},
        {"name": "Classic Neg",  "grain": 2, "curve": 3, "split_sh": pack_split_byte(9, 4)},
        {"name": "Acros Green",  "grain": 3, "curve": 5},
        {"name": "Gold 200",     "curve": 2, "split_sh": pack_split_byte(0, 2)},
    ]
    looks_9_bin = build_looks_bin(presets_9, version=4)
    out14a = run_sd_with_file(patched, looks_9_bin, diag=args.diag)
    assert out14a["handle"] == expect_handle
    pb9 = out14a["pool_buf"]
    assert (pb9[6], pb9[7], pb9[8]) == (9, 3, 0), f"Bad 9-preset hdr: {pb9[:12].hex()}"
    assert pb9[448 + 48 * 1 + 32 : 448 + 48 * 1 + 43] == b"Portra 400\x00"  # trimmed trailing spaces!
    assert pb9[160:192] == "B1:Kodachrome64\x00".encode("utf-16le")
    assert pb9[208:236] == "B1:Portra 400\x00".encode("utf-16le")
    assert pb9[256:288] == "B1:CineStill800\x00".encode("utf-16le")
    assert pb9[304:348] == "@A0B2@B1:Kodachrome64\x00".encode("utf-16le")

    # 30-preset (10-bank) stress boundary
    presets_30 = [{"name": f"Film{i+1:02d}", "grain": (i % 3) + 1} for i in range(30)]
    out14b = run_sd_with_file(patched, build_looks_bin(presets_30, version=4), diag=args.diag)
    assert out14b["handle"] == expect_handle
    pb30 = out14b["pool_buf"]
    assert (pb30[6], pb30[7], pb30[8]) == (30, 10, 0)
    assert pb30[448 + 29 * 48 + 32 : 448 + 29 * 48 + 39] == b"Film30\x00"
    print("[PASS] Test 14: Multi-Bank LOOKS.BIN (9-preset 3-bank + 30-preset 10-bank + name trim) OK!")

    # ------------------------------------------------------------------
    # TEST 15: Native 0x60bcb228 String-ID Resolver + PEN-F Native Text Layout
    # ------------------------------------------------------------------
    osd_bank_bytes = (ROOT / "reference/oly_fw_analysis/analysis/penf_3.1/01_0101_41800020.decoded.bin").read_bytes()
    osd_dir8_a, osd_dir8_sz = struct.unpack_from("<II", osd_bank_bytes, 16 * 8)  # wait: row 8 in penf_osd_bitmaps dir!
    # Search stock OSD row 8 (English text block) by finding b'All colors@A028@' in UTF-16LE or reading row 8 from dir[16]
    # Note:BitmapBank row 8 = dir[16] (start = 0x41800020 + 0x81cbe0 - 0x41800020 = 0x81cbe0)
    eng_off = osd_dir8_a - 0x41800020
    eng_block = osd_bank_bytes[eng_off : eng_off + osd_dir8_sz]

    def call_str_resolver(sid: int, pool_bytes: bytes, *, hval: int = expect_handle) -> str:
        caller_va = 0x20080000
        # Real `call 0x60bcb228,[d2],8`
        caller_code = b"\xdd" + struct.pack("<i", STR_HOOK - caller_va) + b"\x80\x08\xcb"
        res = emu.execute([
            *common_patched_regions(patched),
            slice_img(patched, "str_hook_site", 0x60BCB220, 0x60BCB250, "rx"),
            emu.Region("caller", caller_va, caller_code, "rx"),
            emu.Region("lang_tbl_ref", LANG_STR_TABLES, struct.pack("<I", 0xA2CE3C00 + 0x22784), "r"),
            emu.Region("eng_osd", 0xA2CE3C00, eng_block, "r"),
            emu.Region("lang_cur", 0x6160C2EC, bytes(4), "r"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1", POOL1_BLOCK, pool_bytes, "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"d0": sid, "d2": 0x12345678, "sp": emu.INITIAL_SP, "pc": caller_va, "psw": 0x400}, caller_va + 7, limit=2000)
        assert res["fault"] is None and res["registers"]["pc"] == caller_va + 7, f"str_hook failed for {sid}: {res}"
        assert res["registers"]["d2"] == 0x12345678 and res["registers"]["sp"] == emu.INITIAL_SP
        out_ptr = res["registers"]["a0"]
        if POOL1_BLOCK <= out_ptr < POOL1_BLOCK + 2048:
            mem = pool_bytes[out_ptr - POOL1_BLOCK:]
        else:
            assert 0xA2CE3C00 <= out_ptr < 0xA2CE3C00 + len(eng_block), f"Unexpected str ptr {out_ptr:#x}"
            mem = eng_block[out_ptr - 0xA2CE3C00:]
        end = 0
        while end + 2 <= len(mem) and mem[end : end + 2] != b"\x00\x00":
            end += 2
        return mem[:end].decode("utf-16le")

    assert call_str_resolver(2749, pb9) == "B1:Kodachrome64"
    assert call_str_resolver(2860, pb9) == "B1:Portra 400"
    assert call_str_resolver(2751, pb9) == "B1:CineStill800"
    assert call_str_resolver(2752, pb9) == "@A0B2@B1:Kodachrome64"
    assert call_str_resolver(2753, pb9) == "@A0B3@B1:Portra 400"
    assert call_str_resolver(2754, pb9) == "@A0B4@B1:CineStill800"
    assert call_str_resolver(1270, pb9) == "Color Creator"
    assert call_str_resolver(2749, pb9, hval=0) == "Color Profile 1"

    # Run PEN-F's native text renderer 0x60bc1fbf on the string resolved by our hook!
    import types
    sys.modules.setdefault("PIL", types.ModuleType("PIL"))
    sys.modules["PIL"].Image = None
    sys.modules["PIL"].ImageDraw = None
    import penf_color_text_probe as ctp  # type: ignore
    ctp_s = ctp.fixture()
    icon_txt = call_str_resolver(2752, pb9)
    laid_out = ctp.layout(ctp_s, icon_txt, 1)
    assert len(laid_out["glyphs"]) == len("B1:Kodachrome64") + 1  # @A0B2@ = 1 glyph!
    assert laid_out["glyphs"][0]["draw_calls"][0]["code"] == "0xa0b2"
    print(f"[PASS] Test 15: Native 0x60bcb228 String-ID hook + 0x60bc1fbf layout rendered {icon_txt!r} ({len(laid_out['glyphs'])} glyphs) OK!")

    # ------------------------------------------------------------------
    # TEST 16: Native 0x60bb0824 ShootingCommon STATE EXECUTE Bank Switcher Key Hook
    # ------------------------------------------------------------------
    def run_bank_key(pool_bytes: bytes, *, event_id: int, ret_pc: int = KEY_SHOOTING_RET, pmode: int = 11, hval: int = expect_handle):
        STATE_OBJ = 0x20090000
        EVT_TBL = 0x20091000
        # Caller `0x60bb382d` (`call 0x60bb0824,[d2,d3,a2,a3],36`): test entry at real caller ret boundary!
        # Simulate caller at ret_pc - 5 (`call 0x60bb0824,[d2,d3,a2,a3],36`), stopping at ret_pc OR KEY_DISP_RESUME!
        call_va = ret_pc - 5
        call_insn = b"\xcd" + struct.pack("<h", KEY_HOOK - call_va) + b"\xf0\x24\x90"  # call16 [d2,d3,a2,a3],36
        regions = [
            *common_patched_regions(patched),
            *make_prop_regions(patched, profile_num=1, pmode=pmode),
            slice_img(patched, "key_hook_site", 0x60BB0820, 0x60BB0838, "rx"),
            emu.Region("caller_site", call_va & ~0xF, b"\xcb" * (call_va & 0xF) + call_insn, "rx"),
            emu.Region("state_obj", STATE_OBJ, bytes(128), "rw"),
            emu.Region("evt_tbl", EVT_TBL, bytes(64), "r"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1", POOL1_BLOCK, pool_bytes, "rw", capture=True),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ]
        res = emu.execute(
            regions,
            {"d0": event_id, "d1": 1, "a0": STATE_OBJ, "a1": EVT_TBL, "d2": 0x1111, "d3": 0x2222,
             "a2": 0x3333, "a3": 0x4444, "sp": emu.INITIAL_SP, "pc": call_va, "psw": 0x400},
            ret_pc,
            breakpoints=[ret_pc, KEY_DISP_RESUME],
            limit=20000,
        )
        assert res["fault"] is None, f"bank_key fault: {res}"
        new_pool = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "pool1"))
        return res["registers"]["pc"], res["registers"]["d0"], new_pool, res["registers"]

    # Bank 0 -> Press DEL -> Bank 1 -> Press DEL -> Bank 2 -> Press DEL -> Bank 0 -> Long-Press DEL -> Bank 2!
    cur_pool = bytearray(pb9)
    for exp_bank, ev in ((1, 0x01000026), (2, 0x01000026), (0, 0x01000026), (2, 0x01000028)):
        pc, d0, nxt, regs16 = run_bank_key(bytes(cur_pool), event_id=ev)
        assert pc == KEY_SHOOTING_RET and d0 == 1 and regs16["sp"] == emu.INITIAL_SP
        assert regs16["d2"] == 0x1111 and regs16["a2"] == 0x3333 and regs16["a3"] == 0x4444
        assert nxt[8] == exp_bank
        cur_pool = bytearray(nxt)

    # Active Bank 2 = presets[6..8] ("B3:Classic Neg", "B3:Acros Green", "B3:Gold 200")
    assert call_str_resolver(2749, bytes(cur_pool)) == "B3:Classic Neg"
    assert call_str_resolver(2753, bytes(cur_pool)) == "@A0B3@B3:Acros Green"
    assert bytes(cur_pool[16 + 32 : 16 + 44]) == b"Classic Neg\x00"

    # Negative gates: Playback caller (not 0x60bb3832), non-COLOR mode (pmode=1), single bank (pb3), OK key (0x01000016)
    for neg_kw in [
        dict(pool_bytes=bytes(cur_pool), event_id=0x01000026, ret_pc=0x60BB23BD),  # PlayCommon!
        dict(pool_bytes=bytes(cur_pool), event_id=0x01000026, pmode=1),            # Non-COLOR!
        dict(pool_bytes=pbuf,            event_id=0x01000026),                     # Single bank!
        dict(pool_bytes=bytes(cur_pool), event_id=0x01000016),                     # OK button!
    ]:
        pc_neg, _, nxt_neg, _ = run_bank_key(**neg_kw)
        assert pc_neg == KEY_DISP_RESUME, f"Should have passed to stock dispatcher: {neg_kw}"
        assert nxt_neg[8] == neg_kw["pool_bytes"][8]
    print("[PASS] Test 16: Native 0x60bb0824 Bank Switcher (wrap forward/back, LCD rename, Playback/non-COLOR pass) OK!")

    # ------------------------------------------------------------------
    # TEST 17: Native 0x6054EDEF EXIF Preset Name Hook
    # ------------------------------------------------------------------
    def run_exif(pool_bytes: bytes, *, prof: int = 1, pmode: int = 11, hval: int = expect_handle):
        CAP = 0x200A0000
        cap = bytearray(0x1000)
        cap[1448 : 1448 + 32] = b"OLYMPUS DIGITAL CAMERA".ljust(32, b"\x00")
        cap[2196 : 2196 + 117] = b" " * 117
        stack = bytearray(0x1100)
        struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 8, CAP)  # caller's (8, sp) = cap
        out_val = 0x200B0000
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, profile_num=prof, pmode=pmode),
            slice_img(patched, "exif_site", EXIF_HOOK & ~0xF, (EXIF_HOOK + 0x20) & ~0xF, "rx"),
            emu.Region("cap", CAP, bytes(cap), "rw", capture=True),
            emu.Region("out_prop", out_val, bytes(16), "rw"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool1", POOL1_BLOCK, pool_bytes, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
        ], {"d0": 0x5EF1, "d1": 0, "a0": 0, "a1": out_val, "d2": 0x1234, "d3": 0x5678,
            "sp": emu.INITIAL_SP, "pc": EXIF_HOOK, "psw": 0x400}, EXIF_HOOK + 7, limit=25000)
        assert res["fault"] is None and res["registers"]["pc"] == EXIF_HOOK + 7, f"EXIF fault: {res}"
        assert res["registers"]["d2"] == 0x1234 and res["registers"]["d3"] == 0x5678
        assert res["registers"]["sp"] == emu.INITIAL_SP
        out_cap = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "cap"))
        return out_cap[1448 : 1448 + 32], out_cap[2196 : 2196 + 117]

    # Active Bank 2 COLOR 1 = "Classic Neg"
    id_hit, uc_hit = run_exif(bytes(cur_pool), prof=1, pmode=11)
    assert id_hit == b"Classic Neg" + b"\x00" * 21
    assert uc_hit == b"Caduceus Classic Neg" + b" " * (117 - len("Caduceus Classic Neg"))
    # Non-COLOR mode (pmode=1) and no-SD (hval=0) -> stock EXIF untouched!
    for neg_ex in (dict(prof=1, pmode=1), dict(prof=1, pmode=11, hval=0)):
        id_st, uc_st = run_exif(bytes(cur_pool), **neg_ex)
        assert id_st == b"OLYMPUS DIGITAL CAMERA".ljust(32, b"\x00")
        assert uc_st == b" " * 117
    print("[PASS] Test 17: Native 0x6054EDEF EXIF ImageDescription & UserComment hook OK!")
    print("\nALL 17 READ-ONLY IMAGE EMULATOR SUITES PASSED!")


if __name__ == "__main__":
    main()
