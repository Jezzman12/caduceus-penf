#!/usr/bin/env python3
"""Native MN103 emulator verification for Caduceus PEN-F v0.5.4-crt (build 3101).

ALL flash-loaded firmware image regions are mapped READ-ONLY ("rx" / "r") so any
accidental runtime write to image RAM causes an immediate emulator fault!
"""
from __future__ import annotations

import argparse
import struct
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "reference/oly_fw_analysis/tools"))
sys.path.insert(0, str(ROOT / "tools"))
sys.modules.setdefault("PIL", types.ModuleType("PIL"))
sys.modules["PIL"].Image = None
sys.modules["PIL"].ImageDraw = None

import penf_emulator as emu  # type: ignore
import make_penf_crt_looks as crt_looks  # type: ignore

STOCK_MAIN_PATH = ROOT / "analysis/penf_3101/00_0100_403a0020.decoded.bin"
PATCHED_MAIN_PATH = ROOT / "generated/caduceus_crt/patched_main.decoded.bin"
LOOKS_BIN_PATH = ROOT / "generated/caduceus_crt/card/PENFMOD/LOOKS.BIN"
HSL_PKG_PATH = ROOT / "generated/verify_penf_hsl/install/DCOLYMP/E1229999.BIN"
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
WL_FAST_JTBL_CRT = 0x60626B4C
WL_FAST_FN = 0x604C4B3F
WL_FAST_RET0 = 0x604C4C03
WL_FAST_RET1 = 0x604C4C06

CSEL_HOOK = 0x604FB880
CSEL_NEXT_CASE = 0x604FB887
CSEL_MONO_PATH = 0x604FB918
CSEL_RET_32 = 0x604FB930

C11_JTBL_CRT = 0x6062809C
C11_RET = 0x604EABE5

CRT_TINT_FN = 0x604F2489
CRT_TINT_JTBL = 0x6062EB40
HSL_CRT_HOOK = 0x604F7526

EXIF_HOOK = 0x6054EDEF
SDK_API_KILL = 0x6097FB20
STR_HOOK = 0x60BCB228
LANG_STR_TABLES = 0x6161886C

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

# Runtime globals in .bss & Class-2 uncached heap pool [0xa142c540, 0xa14d9000)
BSS_SEC_MASK = 0xA1C58404
EVENT_MGR_PTR = 0x61600C24
EVENT_MGR_OBJ = 0x62000000
MEDIA_STAT_BASE = 0x616022B0
POOL2_BASE = 0xA142C540
POOL2_BLOCK = POOL2_BASE + 0x4040 * 3  # sample Class-2 block (8192 B), sh6 handle = (3*0x4040)>>6 + 1 = 0x304
EXPECT_HANDLE = ((POOL2_BLOCK - POOL2_BASE) >> 6) + 1

ST_K = [
    (7, 7, -57), (26, -4, -47), (37, -12, -33), (43, -18, -18),
    (39, -26, 29), (17, -19, 53), (-11, -5, 56), (-33, 9, 39),
    (-43, 18, 18), (-45, 24, -5), (-36, 25, -36), (-13, 17, -55),
]
HUE_COEFFS = [7000, 6000, 5000, 4000, 3000, 2000, 1000, 0, -1000, -2000, -3000, -4000, -5000, -6000, -7000]
LIGHT_COEFFS = [-300, -250, -200, -150, -100, -50, -25, 0, 25, 50, 100, 150, 200, 250, 300]
OES_HSL_ORDER = [0, 2, 4, 6, 8, 10, 1, 3, 5, 7, 9, 11]


def slice_img(img: bytes, name: str, start: int, end: int, perm: str = "rx") -> emu.Region:
    assert BASE <= start < end <= BASE + len(img)
    assert "w" not in perm, "Firmware image regions must stay strictly READ-ONLY!"
    return emu.Region(name, start, img[start - BASE : end - BASE], perm)


def sec13_tramp_regions(img: bytes) -> list[emu.Region]:
    return [
        slice_img(img, "split_tramp",    0x601CAA00, 0x601CAA50, "rx"),
        slice_img(img, "curve_tramp",    0x601CAFB0, 0x601CB000, "rx"),
        slice_img(img, "wl_tramp",       0x60427C30, 0x60427C70, "rx"),
        slice_img(img, "c11_tint_tramp", 0x60427E70, 0x60427ED0, "rx"),
        slice_img(img, "sd_trampoline",  0x60427FA0, 0x60428000, "rx"),
        slice_img(img, "hsl_crt_tramp",  0x6067D5C8, 0x6067D608, "rx"),
        slice_img(img, "crt_wb_tramp",   0x6067DFB8, 0x6067E000, "rx"),
        slice_img(img, "csel_tramp",     0x6069B26C, 0x6069B2B0, "rx"),
        slice_img(img, "mix_tramp",      0x6069B7B8, 0x6069B800, "rx"),
    ]


def common_patched_regions(img: bytes) -> list[emu.Region]:
    return [
        *sec13_tramp_regions(img),
        slice_img(img, "sec4_crt_ui",  0x609870F0, 0x609877CC, "rx"),
        slice_img(img, "sec4_crt_sd",  0x609877D0, 0x60987C90, "rx"),
        slice_img(img, "sec6_tables",  0x610F1E50, 0x610F2000, "rx"),
        slice_img(img, "cad_code",     0x6115B000, 0x6115B800, "rx"),
    ]


def make_prop_regions(
    img: bytes,
    *,
    pmode: int = 9,
    crt_hue: int = 1,
    crt_vivid: int = 0,
    profile_num: int = 1,
    wb_cat: int = 1,
    wb_ab_stock: int = 2,
    wb_gm_stock: int = -1,
) -> list[emu.Region]:
    desc_table = bytearray(0x8000)
    entries = [
        (0xF6B1, 1, 0x61B96606),  # 912 ColorProfileSelect
        (0x9481, 1, 0x61B96620),  # 111 PictureMode
        (0x8121, 1, 0x61B96630),  # WB_CAT
        (0x84F9, 1, 0x61B96640),  # WB_AB
        (0x9679, 1, 0x61B96650),  # WB_GM
        (0x5EF1, 1, 0x61B96660),  # EXIF dummy
        (0xE8F1, 1, 0x61B96670),  # 617 ColorCreatorHue (0..29)
        (0xE909, 1, 0x61B96680),  # 618 ColorCreatorVivid (-4..+3, s8)
    ]
    for key, flags, ptr in entries:
        off = (key >> 4) * 8
        struct.pack_into("<HHI", desc_table, off, key, flags, ptr)

    prop_mem = bytearray(0x90)
    prop_mem[0x06] = profile_num & 0xFF
    prop_mem[0x20] = pmode & 0xFF
    prop_mem[0x30] = wb_cat & 0xFF
    prop_mem[0x40] = wb_ab_stock & 0xFF
    prop_mem[0x50] = wb_gm_stock & 0xFF
    prop_mem[0x60] = 0
    prop_mem[0x70] = crt_hue & 0xFF
    prop_mem[0x80] = crt_vivid & 0xFF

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
    pmode: int = 9,
    mgr_ptr: int = EVENT_MGR_OBJ,
    hls_tid: int = 42,
    cur_tid: int = 42,
    in_isr: bool = False,
    media_stats: tuple[int, int, int, int] = (0, 0xF000, 0, 0),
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
        emu.Region("pool2_block", POOL2_BLOCK, pool_bytes, "rw", capture=True),
        *make_get_tid_regions(cur_tid=cur_tid, in_isr=in_isr),
        *make_prop_regions(img, pmode=pmode),
    ]
    if include_sec8:
        regions.extend(r for r in common_patched_regions(img) if r.name != "sd_trampoline")
    return regions


def run_sd_with_file(
    patched: bytes,
    file_bytes: bytes | None,
    *,
    pmode: int = 9,
    bss_handle_init: int = 0,
    mgr_ptr: int = EVENT_MGR_OBJ,
    hls_tid: int = 42,
    cur_tid: int = 42,
    in_isr: bool = False,
    media_stats: tuple[int, int, int, int] = (0, 0xF000, 0, 0),
    malloc_return: int = POOL2_BLOCK,
    ev_code: int = 0x02000100,
) -> dict:
    stack = bytearray(0x1100)
    struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 52, ev_code)
    pool_buf = bytearray(8192)
    bss_handle = bss_handle_init

    regs = {
        "d0": ev_code, "d1": 0, "d2": 0x22334455, "d3": 0x66778899,
        "a0": 0, "a1": 0, "a2": 0xAABBCCDD, "a3": 0x11223344,
        "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400,
    }
    bps = [MALLOC, FREE, FOPEN, FCLOSE, FWRITE, FREAD, FSEEK]
    fh_val = 0x30000001
    fh_open = False
    file_pos = 0
    calls: list[tuple[str, tuple]] = []
    live_allocs: set[int] = set()

    def read_cstr(img: bytes, addr: int) -> str:
        assert BASE <= addr < BASE + len(img), f"Unexpected string addr {addr:#x}"
        off = addr - BASE
        end = img.find(b"\x00", off)
        return img[off:end].decode("ascii")

    for _step in range(80):
        regions = make_sd_regions(
            patched, loaded_mask=0xFF, bss_handle=bss_handle, include_sec8=True,
            stack_bytes=bytes(stack), pool_bytes=bytes(pool_buf),
            pmode=pmode, mgr_ptr=mgr_ptr, hls_tid=hls_tid, cur_tid=cur_tid,
            in_isr=in_isr, media_stats=media_stats,
        )
        res = emu.execute(regions, regs, SD_HOOK_RESUME, breakpoints=bps, limit=30000)
        assert res["fault"] is None, f"Unexpected fault: {res['fault']}"

        for m in res["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool2_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                bss_handle = struct.unpack_from("<H", bytes.fromhex(m["hex"]), 2)[0]

        regs = {k: res["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}
        if res["status"] == "returned":
            return {"regs": regs, "handle": bss_handle, "pool_buf": bytes(pool_buf), "calls": calls, "fh_open": fh_open, "live_allocs": live_allocs}
        assert res["status"] == "breakpoint"
        pc = regs["pc"]
        if pc == MALLOC:
            sz = regs["d0"]
            calls.append(("malloc", (sz,)))
            regs["a0"] = malloc_return if 2048 < sz <= 16384 else 0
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
            else:
                regs["a0"] = 0
        elif pc == FREAD:
            dst, sz, cnt, fh = regs["a0"], regs["d0"], regs["d1"], regs["a1"]
            nbytes = sz * cnt
            calls.append(("fread", (dst, sz, cnt, fh)))
            assert fh == fh_val and fh_open and file_bytes is not None
            chunk = file_bytes[file_pos : file_pos + nbytes]
            file_pos += len(chunk)
            assert POOL2_BLOCK <= dst and dst + len(chunk) <= POOL2_BLOCK + 8192
            pool_buf[dst - POOL2_BLOCK : dst - POOL2_BLOCK + len(chunk)] = chunk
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
                patched, loaded_mask=0xFF, bss_handle=bss_handle, include_sec8=True,
                stack_bytes=bytes(stack), pool_bytes=bytes(pool_buf),
                pmode=pmode, mgr_ptr=mgr_ptr, hls_tid=hls_tid, cur_tid=cur_tid,
                in_isr=in_isr, media_stats=media_stats,
            ),
            regs, SD_HOOK_RESUME, breakpoints=[], limit=1,
        )
        assert res_ret["fault"] is None
        for m in res_ret["memory"]:
            if m["name"] == "stack":
                stack[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "pool2_block":
                pool_buf[:] = bytes.fromhex(m["hex"])
            elif m["name"] == "bss_sec_and_handle":
                bss_handle = struct.unpack_from("<H", bytes.fromhex(m["hex"]), 2)[0]
        regs = {k: res_ret["registers"][k] for k in ("d0", "d1", "d2", "d3", "a0", "a1", "a2", "a3", "sp", "pc", "mdr", "psw")}

    raise AssertionError("Exceeded step limit")


def python_split_bend(packed_words: list[int], split_sh: int, split_hl: int) -> list[int]:
    def dec(b: int) -> tuple[int, int, int]:
        col = b & 0xF
        s = (b >> 4) & 0xF
        if s >= 8:
            s -= 16
        if col >= 12 or s == 0 or s < -5 or s > 5:
            return (0, 0, 0)
        kr, kg, kb = ST_K[col]
        return (kr * s, kg * s, kb * s)

    ks, kh = dec(split_sh), dec(split_hl)
    if all(v == 0 for v in ks + kh):
        return list(packed_words)
    rmax = [0, 0, 0]
    out = []
    for w in packed_words:
        t = (w >> 10) & 1023
        s = 1023 - t
        ts = (t * s) >> 10
        ws, wh = (ts * s) >> 10, (ts * t) >> 10
        chs = [w & 1023, (w >> 10) & 1023, (w >> 20) & 1023]
        nout = []
        for c in range(3):
            v = max(0, min(1023, chs[c] + ((ks[c] * ws + kh[c] * wh) >> 8)))
            if v < rmax[c]:
                v = rmax[c]
            rmax[c] = v
            nout.append(v)
        out.append(nout[0] | (nout[1] << 10) | (nout[2] << 20))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--patched", type=Path, default=PATCHED_MAIN_PATH)
    ap.add_argument("--looks", type=Path, default=LOOKS_BIN_PATH)
    args = ap.parse_args()

    stock = STOCK_MAIN_PATH.read_bytes()
    patched = args.patched.read_bytes()
    looks_bin = args.looks.read_bytes()
    crt_looks.check_pfcr(looks_bin)

    # ------------------------------------------------------------------
    # TEST 1: sd_trampoline miss path + early-boot guard
    # ------------------------------------------------------------------
    st1 = bytearray(0x1100)
    struct.pack_into("<I", st1, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000101)
    r1 = {"d0": 0x02000101, "d1": 0, "d2": 0x22334455, "d3": 0x66778899, "a2": 0xAABBCCDD, "a3": 0x11223344, "sp": emu.INITIAL_SP, "pc": SD_HOOK, "mdr": 0x12345678, "psw": 0x400}
    res1_p = emu.execute(make_sd_regions(patched, loaded_mask=0xFF, bss_handle=0, include_sec8=True, stack_bytes=bytes(st1), pool_bytes=bytes(8192)), r1, SD_HOOK_RESUME, limit=1000)
    res1_s = emu.execute(make_sd_regions(stock, loaded_mask=0xFF, bss_handle=0, include_sec8=False, stack_bytes=bytes(st1), pool_bytes=bytes(8192)), r1, SD_HOOK_RESUME, limit=1000)
    assert res1_p["fault"] is None and res1_p["registers"]["pc"] == SD_HOOK_RESUME
    for reg in ("d0", "d2", "d3", "a2", "a3", "sp"):
        assert res1_p["registers"][reg] == res1_s["registers"][reg]

    st2 = bytearray(0x1100)
    struct.pack_into("<I", st2, (emu.INITIAL_SP - emu.STACK) + 52, 0x02000100)
    r2 = dict(r1, d0=0x02000100)
    res2 = emu.execute(make_sd_regions(patched, loaded_mask=0x7F, bss_handle=0, include_sec8=False, stack_bytes=bytes(st2), pool_bytes=bytes(8192)), r2, SD_HOOK_RESUME, limit=1000)
    assert res2["fault"] is None and res2["registers"]["pc"] == SD_HOOK_RESUME
    print("[PASS] Test 1: sd_trampoline miss path & early-boot guard OK")

    # ------------------------------------------------------------------
    # TEST 2: SD load gates (ONLY loads when PictureMode == 9 CRT + HLS_EVENT + MOUNT)
    # ------------------------------------------------------------------
    for label, kw in [
        ("COLOR mode (pmode=11)", dict(pmode=11)),
        ("Natural mode (pmode=1)", dict(pmode=1)),
        ("null mgr", dict(mgr_ptr=0)),
        ("HLS tid=0", dict(hls_tid=0)),
        ("ISR context", dict(in_isr=True)),
        ("wrong tid", dict(cur_tid=17, hls_tid=42)),
        ("no mount", dict(media_stats=(0x1001, 0, 0, 0))),
    ]:
        out_g = run_sd_with_file(patched, looks_bin, **kw)
        assert out_g["calls"] == [] and out_g["handle"] == 0, f"Gate {label} failed: {out_g}"
    print("[PASS] Test 2: SD gates rejected COLOR (11), non-CRT, ISR, wrong tid, unmounted cleanly")

    # ------------------------------------------------------------------
    # TEST 3: Load 39-preset PFCR LOOKS.BIN into Class-2 heap on half-shutter in CRT
    # ------------------------------------------------------------------
    out3 = run_sd_with_file(patched, looks_bin, pmode=9)
    assert not out3["fh_open"] and out3["handle"] == EXPECT_HANDLE
    assert [c[0] for c in out3["calls"]] == ["malloc", "fopen", "fread", "fread", "fclose"]
    assert out3["calls"][0][1] == (8192,)
    pbuf = out3["pool_buf"]
    assert pbuf[: len(looks_bin)] == looks_bin, "Loaded PFCR table bytes mismatch"
    assert run_sd_with_file(patched, looks_bin, bss_handle_init=EXPECT_HANDLE)["calls"] == []
    print(f"[PASS] Test 3: Loaded 39-preset LOOKS.BIN (4432 B) into Class-2 heap (handle=0x{EXPECT_HANDLE:04x}) + latch OK")

    # ------------------------------------------------------------------
    # TEST 4: Negative / pool-edge / corrupt LOOKS.BIN tests
    # ------------------------------------------------------------------
    bad_magic = bytearray(looks_bin); bad_magic[0:4] = b"BAD!"
    for neg in (
        run_sd_with_file(patched, bytes(bad_magic)),
        run_sd_with_file(patched, looks_bin[:100]),
        run_sd_with_file(patched, None),
        run_sd_with_file(patched, looks_bin, malloc_return=0x20000000),
        run_sd_with_file(patched, looks_bin, malloc_return=POOL2_BLOCK + 8),
    ):
        assert neg["handle"] == 0xFFFF and not neg["fh_open"] and not neg["live_allocs"]
    print("[PASS] Test 4: Corrupt/missing/out-of-pool/unaligned PFCR tests freed cleanly, zero leaks")

    # ------------------------------------------------------------------
    # TEST 5: CRT Tint Neutralizer (0x6062EB40 in 0x604F2489)
    # ------------------------------------------------------------------
    def run_crt_tint(img: bytes, *, hue: int, vivid: int, hval: int = EXPECT_HANDLE) -> int:
        R_ADDR = 0x20001000
        R_buf = bytearray(0x500)
        R_buf[8] = 0; R_buf[9] = 0; struct.pack_into("<H", R_buf, 10, 9)  # big-endian mode 9 in R+8..11
        R_buf[1074] = hue & 0xFF
        R_buf[1075] = vivid & 0xFF
        cva = 0x20070000
        ccode = b"\xdd" + struct.pack("<i", CRT_TINT_FN - cva) + b"\xf0\x18\xcb\xcb"
        res = emu.execute([
            *(common_patched_regions(img) if img is patched else []),
            slice_img(img, "tint_code", 0x604F2460, 0x604F2665, "rx"),
            slice_img(img, "tint_tbls", 0x6062E700, 0x6062EC00, "r"),
            slice_img(img, "tint_jtbl", 0x605FA3D0, 0x605FA600, "r"),
            emu.Region("caller", cva, ccode, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2", POOL2_BASE + 0x4040 * 3, pbuf, "r"),
            emu.Region("R_obj", R_ADDR, bytes(R_buf), "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"a0": R_ADDR, "sp": emu.INITIAL_SP, "pc": cva, "mdr": 0x55667788, "psw": 0x400}, cva + 7, limit=20000)
        assert res["fault"] is None and res["status"] == "returned", f"CRT tint fault: {res}"
        assert res["registers"]["sp"] == emu.INITIAL_SP
        return res["registers"]["a0"]

    assert run_crt_tint(patched, hue=1, vivid=0) == 0        # Velvia -> NULL (neutral)
    assert run_crt_tint(patched, hue=14, vivid=2) == 0       # CineStill800 -> NULL
    assert run_crt_tint(patched, hue=2, vivid=-4) == 0       # Tri-X 400 B&W -> NULL
    assert run_crt_tint(patched, hue=0, vivid=0) != 0        # Hue 0 -> stock CRT tint
    assert run_crt_tint(patched, hue=11, vivid=-4) != 0      # Inactive B&W slot 11 -> stock CRT tint
    assert run_crt_tint(patched, hue=1, vivid=0, hval=0) != 0
    print("[PASS] Test 5: CRT Tint Neutralizer (active Color/BW -> NULL; Hue 0 / B&W 11 / no-SD -> stock)")

    # ------------------------------------------------------------------
    # TEST 6: 12-Sector HSL via FULL native 0x604F2973 / 0x604F747F + COLOR(11) fishcu purity
    # ------------------------------------------------------------------
    import penf_hsl_context_probe as hcp  # type: ignore

    def run_native_hsl(img: bytes, *, mode: int, hue: int = 1, vivid: int = 0, hval: int = EXPECT_HANDLE):
        from dataclasses import replace as dc_replace
        s = hcp.ProbeState(0x604F2973, 0x20, 8, bytes(16), dict(a0=hcp.CONTEXT))
        s.regions = [dc_replace(r, data=img) if r.name == "main" else r for r in s.regions]
        ctx = bytearray(192)
        struct.pack_into("<3I", ctx, 4, hcp.REQUEST, hcp.FLAGS, hcp.OUTPUT)
        struct.pack_into("<I", ctx, 56, 2 if mode == 11 else 0x64602E)
        req = bytearray(1132)
        struct.pack_into("<H", req, 10, mode)
        struct.pack_into("<H", req, 28, 0x200)
        req[1074] = hue & 0xFF
        req[1075] = vivid & 0xFF
        if mode == 11:
            struct.pack_into("<12b", req, 1076, 1, 2, 0, -1, 3, -2, 0, 1, -3, 2, 0, 4)
        s.ram("context", hcp.CONTEXT, ctx, aliases=False)
        s.ram("request", hcp.REQUEST, req, aliases=False)
        s.ram("output", hcp.OUTPUT, bytes(5212), aliases=False)
        s.ram("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), aliases=True)
        s.ram("pool2", POOL2_BLOCK, pbuf, aliases=True)
        for r in make_prop_regions(img, pmode=mode, crt_hue=hue, crt_vivid=vivid):
            if r.address < 0x60000000 or r.address >= 0x61480000:
                s.ram(r.name, r.address, bytes(r.data), aliases=True)
        hcp.helpers(s)
        res = s.run({hcp.CALLER + 7}, limit=300000)
        hcp.finished(s, res)
        out = s.read(hcp.OUTPUT, 5212)
        hl = [(struct.unpack_from("<h", out, 0x2A4 + i * 24 + 18)[0], struct.unpack_from("<h", out, 0x2A4 + i * 24 + 22)[0]) for i in range(12)]
        sat0 = struct.unpack_from("<h", out, 0x2B8)[0]
        return hl, sat0, out

    # 6a. COLOR (mode 11) MUST match HSL_PKG_PATH (fishcu base) byte-for-byte with identical instructions!
    hsl_base_main = (ROOT / "reference/oly_fw_analysis/analysis/penf_3.1/00_0100_403a0020.decoded.bin").read_bytes()
    import oly_container  # type: ignore
    hsl_base_main = oly_container.parse(HSL_PKG_PATH.read_bytes())[0].payload
    hl_c11_p, sat_c11_p, out_c11_p = run_native_hsl(patched, mode=11)
    hl_c11_b, sat_c11_b, out_c11_b = run_native_hsl(hsl_base_main, mode=11)
    assert out_c11_p == out_c11_b, "COLOR (11) output diverged from pure fishcu HSL!"

    # 6b. CRT (mode 9) Velvia (Hue 1, Vivid 0) -> 12-sector Hue & Lightness match PFCR record[0]!
    hl_vel, sat_vel, out_vel = run_native_hsl(patched, mode=9, hue=1, vivid=0)
    vel_rec = looks_bin[64 : 64 + 112]
    vel_h = struct.unpack_from("<12b", vel_rec, 38)
    vel_l = struct.unpack_from("<12b", vel_rec, 50)
    for rec_i, oes_i in enumerate(OES_HSL_ORDER):
        assert hl_vel[rec_i] == (HUE_COEFFS[vel_h[oes_i] + 7], LIGHT_COEFFS[vel_l[oes_i] + 7]), f"Sector {rec_i}: {hl_vel[rec_i]}"
    assert struct.unpack_from("<I", out_vel, 0x3C4)[0] != 0

    # 6c. CRT (mode 9) Tri-X 400 B&W (Hue 2, Vivid -4) -> sat = -7 across all 12 sectors!
    hl_bw, sat_bw, out_bw = run_native_hsl(patched, mode=9, hue=2, vivid=-4)
    assert hl_bw == [(0, 0)] * 12 and sat_bw < 0 < sat_vel
    # 6d. CRT (mode 9) Hue=0 -> stock pass-through (hsl disabled)
    _, _, out_h0 = run_native_hsl(patched, mode=9, hue=0, vivid=0)
    assert out_h0 == run_native_hsl(stock, mode=9, hue=0, vivid=0)[2]
    print("[PASS] Test 6: 12-Sector HSL on CRT (Velvia + Tri-X B&W + Hue=0 stock) & COLOR(11) 100% pure fishcu HSL OK")

    # ------------------------------------------------------------------
    # TEST 7: 3x3 Colour Mix (Color Velvia, B&W Tri-X yellow filter, Hue=0 stock, COLOR 11 stock)
    # ------------------------------------------------------------------
    def run_mix(img: bytes, *, d3_k: int, hue: int = 1, vivid: int = 0, hval: int = EXPECT_HANDLE):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        d2_dst = sp + 48
        cam_mat = struct.pack("<9h", 128, 0, 0, 0, 128, 0, 0, 0, 128) + b"\x00\x00"
        regs = {"d0": d2_dst, "d1": 0x10000000, "d2": d2_dst, "d3": d3_k, "a0": d2_dst, "a1": 0x10000000, "a2": 0x10000000, "a3": 0x10000000, "sp": sp, "pc": MIX_HOOK, "mdr": 0xDEADBEEF, "psw": 0x400}
        regions = [
            *make_prop_regions(img, pmode=9, crt_hue=hue, crt_vivid=vivid),
            slice_img(img, "matrix_code", 0x604F41B0, 0x604F4660, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
            emu.Region("stock_mat_in", 0x10000000, cam_mat, "r"),
            *(common_patched_regions(img) if img is patched else []),
        ]
        res = emu.execute(regions, regs, MIX_HOOK_RESUME, limit=50000)
        assert res["fault"] is None and res["status"] == "returned"
        out_stk = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "stack")
        return struct.unpack_from("<9h", out_stk, d2_dst - emu.STACK)

    m_trix = run_mix(patched, d3_k=9, hue=2, vivid=-4)  # Tri-X 400 yellow filter (56, 64, 8)
    assert m_trix == (56, 64, 8) * 3
    m_vel = run_mix(patched, d3_k=9, hue=1, vivid=0)
    assert m_vel != (128, 0, 0, 0, 128, 0, 0, 0, 128) and [sum(m_vel[0:3]), sum(m_vel[3:6]), sum(m_vel[6:9])] == [128, 128, 128]
    assert run_mix(patched, d3_k=11, hue=1, vivid=0) == (128, 0, 0, 0, 128, 0, 0, 0, 128)
    assert run_mix(patched, d3_k=9, hue=0, vivid=0) == (128, 0, 0, 0, 128, 0, 0, 0, 128)
    print(f"[PASS] Test 7: 3x3 Mix (CRT Tri-X BW={m_trix[0:3]}, Velvia sum=128, COLOR/Hue0 stock) OK")

    # ------------------------------------------------------------------
    # TEST 8: Base Curve (CRT Eterna=auto, Tri-X=pop, Hue0 & COLOR11 stock)
    # ------------------------------------------------------------------
    def run_curve(img: bytes, *, key: int, hue: int, vivid: int, hval: int = EXPECT_HANDLE):
        stack = bytearray(0x1100)
        sp = emu.INITIAL_SP
        R_buf = bytearray(0x500); struct.pack_into("<H", R_buf, 28, 0x0101)
        C_buf = bytearray(0x80); struct.pack_into("<I", C_buf, 48, key)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 52, 0x20001000)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 56, 0x20002000)
        regs = {"d0": 0x20001000, "d1": sp + 68, "a0": 0x20001000, "a1": sp + 64, "sp": sp, "pc": CURVE_HOOK, "mdr": 0xABCD1234, "psw": 0x400}
        res = emu.execute([
            *make_prop_regions(img, pmode=9, crt_hue=hue, crt_vivid=vivid),
            slice_img(img, "gamma_sel", 0x604F5AC0, 0x604F6100, "rx"),
            slice_img(img, "gamma_var", 0x604FBB60, 0x604FBBD0, "rx"),
            slice_img(img, "gamma_tbl", 0x6062F250, 0x60630900, "r"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw", capture=True),
            emu.Region("R_obj", 0x20001000, bytes(R_buf), "rw"),
            emu.Region("C_obj", 0x20002000, bytes(C_buf), "r"),
            *(common_patched_regions(img) if img is patched else []),
        ], regs, CURVE_HOOK_RESUME, limit=50000)
        assert res["fault"] is None and res["status"] == "returned"
        out_stk = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "stack")
        return struct.unpack_from("<3I", out_stk, (sp - emu.STACK) + 64)

    expect_auto = struct.unpack_from("<I", stock, 0x6062F2C8 - BASE)[0]
    expect_pop = struct.unpack_from("<I", stock, 0x6062F388 - BASE)[0]
    c_stk9 = run_curve(stock, key=9, hue=1, vivid=0)
    assert run_curve(patched, key=9, hue=7, vivid=0) == (expect_auto,) * 3    # Eterna
    assert run_curve(patched, key=9, hue=2, vivid=-4) == (expect_pop,) * 3    # Tri-X 400 B&W
    assert run_curve(patched, key=9, hue=0, vivid=0) == c_stk9
    assert run_curve(patched, key=11, hue=7, vivid=0) == run_curve(stock, key=11, hue=7, vivid=0)
    print("[PASS] Test 8: Base Curve (CRT Eterna=auto, Tri-X=pop, Hue0 & COLOR11 stock) OK")

    # ------------------------------------------------------------------
    # TEST 9: Split Toning (CineStill800 + Delta 3200 B&W, bit-exact)
    # ------------------------------------------------------------------
    def run_split(img: bytes, *, key: int, hue: int, vivid: int):
        stack = bytearray(0x1100); sp = emu.INITIAL_SP
        O_ADDR, C_ADDR, RAMP = 0x20004000, 0x20002000, 0x20006000
        ramp = b"".join(struct.pack("<H", i * 4) for i in range(256))
        C_buf = bytearray(0x80); struct.pack_into("<I", C_buf, 48, key)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 28, O_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 56, C_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 4, RAMP)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 8, RAMP)
        res = emu.execute([
            *make_prop_regions(img, pmode=9, crt_hue=hue, crt_vivid=vivid),
            slice_img(img, "gamma_write", 0x604F5F00, 0x604F6300, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, EXPECT_HANDLE), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
            emu.Region("O_obj", O_ADDR, bytes(0x1300), "rw", capture=True),
            emu.Region("C_obj", C_ADDR, bytes(C_buf), "r"),
            emu.Region("ramp", RAMP, ramp, "r"),
            *(common_patched_regions(img) if img is patched else []),
        ], {"d0": 0, "d1": RAMP, "a0": O_ADDR, "a1": RAMP, "a2": RAMP, "a3": RAMP, "sp": sp, "pc": SPLIT_HOOK, "psw": 0x400}, SPLIT_HOOK_RESUME, limit=600000)
        assert res["fault"] is None and res["status"] == "returned"
        out_o = next(bytes.fromhex(m["hex"]) for m in res["memory"] if m["name"] == "O_obj")
        return list(struct.unpack_from("<256I", out_o, 1060))

    w_s9 = run_split(stock, key=9, hue=14, vivid=0)
    w_cs800 = run_split(patched, key=9, hue=14, vivid=0)
    cs_rec = looks_bin[64 + 13 * 112 : 64 + 14 * 112]
    assert w_cs800 == python_split_bend(w_s9, cs_rec[2], cs_rec[3])
    assert run_split(patched, key=9, hue=0, vivid=0) == w_s9
    assert run_split(patched, key=11, hue=14, vivid=0) == run_split(stock, key=11, hue=14, vivid=0)
    print("[PASS] Test 9: Split Toning (CRT CineStill800 bit-exact, Hue0 & COLOR11 stock) OK")

    # ------------------------------------------------------------------
    # TEST 10: Hardware Grain + CRT Fast-Path Bypass (0x604C4B3F) + JobProbe (mode=9 vs mode=11)
    # ------------------------------------------------------------------
    def run_wl(job_type: int, key: int, hue: int, vivid: int):
        stack = bytearray(0x1100); sp = emu.INITIAL_SP
        JOB_ADDR, FLAGS_ADDR, WL_ADDR = 0x20010000, 0x20018000, 0x20020000
        job_buf = bytearray(0x3000); struct.pack_into("<H", job_buf, 20, job_type); struct.pack_into("<I", job_buf, 12192, key)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 4, FLAGS_ADDR)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 8, JOB_ADDR + 4)
        struct.pack_into("<I", stack, (sp - emu.STACK) + 12, JOB_ADDR)
        res = emu.execute([
            *make_prop_regions(patched, pmode=9, crt_hue=hue, crt_vivid=vivid),
            *common_patched_regions(patched),
            slice_img(patched, "wl_site", 0x604C5890, 0x604C58C0, "rx"),
            emu.Region("wl_def", WL_DEFAULT_PATH, b"\xcb" * 4, "rx"),
            emu.Region("wl_aft", WL_AFTER_GRAIN, b"\xcb" * 4, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, EXPECT_HANDLE), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
            emu.Region("job", JOB_ADDR, bytes(job_buf), "r"),
            emu.Region("flags", FLAGS_ADDR, bytes(4), "rw", capture=True),
            emu.Region("wl", WL_ADDR, bytes(64), "rw", capture=True),
        ], {"d0": key, "d1": key, "d2": 1, "a0": JOB_ADDR, "a3": WL_ADDR, "sp": sp, "pc": WL_HOOK, "psw": 0x400}, WL_AFTER_GRAIN, breakpoints=[WL_DEFAULT_PATH, WL_AFTER_GRAIN], limit=20000)
        assert res["fault"] is None
        fl = struct.unpack_from("<I", bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "flags")), 0)[0]
        wl = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "wl"))
        return res["registers"]["pc"], fl, struct.unpack_from("<II", wl, 12)

    pc_w, fl_w, (_, gm_addr) = run_wl(0, 9, 14, 0)  # CineStill800: grain=2 + bloom=4
    assert pc_w == WL_AFTER_GRAIN and fl_w == 0x80
    assert run_wl(0x30, 9, 14, 0)[0] == WL_DEFAULT_PATH  # Live View skipped!
    assert run_wl(0, 11, 14, 0)[0] == WL_DEFAULT_PATH    # COLOR 11 -> default/stock!

    R_ADDR = 0x20030000
    res_gm = emu.execute([
        *make_prop_regions(patched, pmode=9, crt_hue=14, crt_vivid=0),
        *common_patched_regions(patched),
        emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, EXPECT_HANDLE), "r"),
        emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        emu.Region("R", R_ADDR, bytes(0x500), "rw", capture=True),
    ], {"a1": R_ADDR, "sp": emu.INITIAL_SP, "pc": gm_addr, "mdr": 0x604C9999, "psw": 0x400}, 0x604C9999, limit=20000)
    out_R = bytes.fromhex(next(m["hex"] for m in res_gm["memory"] if m["name"] == "R"))
    assert struct.unpack_from("<H", out_R, 12)[0] == 2306 and out_R[1088] == 2

    res_cs = emu.execute([
        *common_patched_regions(patched),
        slice_img(patched, "csel_site", 0x604FB870, CSEL_NEXT_CASE, "rx"),
        emu.Region("csel_stubs", CSEL_NEXT_CASE, b"\xcb" * (CSEL_RET_32 - CSEL_NEXT_CASE + 4), "rx"),
        emu.Region("box", 0x20040000, struct.pack("<I", R_ADDR), "r"),
        emu.Region("R", R_ADDR, out_R, "r"),
        emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
    ], {"d0": 9, "a2": 0x20040000, "sp": emu.INITIAL_SP, "pc": CSEL_HOOK, "psw": 0x400}, CSEL_RET_32, breakpoints=[CSEL_RET_32, CSEL_NEXT_CASE], limit=100)
    assert res_cs["registers"]["pc"] == CSEL_RET_32

    def run_fast9(hue: int, vivid: int, jt: int = 0, pmode: int = 9) -> int:
        jb = bytearray(12240); struct.pack_into("<H", jb, 20, jt); struct.pack_into("<I", jb, 12192, pmode)
        cva = 0x20070000
        ccode = b"\xdd" + struct.pack("<i", WL_FAST_FN - cva) + b"\xf0\x14\xcb\xcb"
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(patched, "wf_code", 0x604C4B30, 0x604C4C20, "rx"),
            slice_img(patched, "wf_tbl",  0x60626B40, 0x60626D40, "r"),
            emu.Region("caller", cva, ccode, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, EXPECT_HANDLE), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("job", 0x20020000, bytes(jb), "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"a0": 0x20020000, "sp": emu.INITIAL_SP, "pc": cva, "psw": 0x400}, cva + 7, limit=50000)
        assert res["fault"] is None and res["registers"]["pc"] == cva + 7
        return res["registers"]["d0"]

    assert run_fast9(14, 0, jt=0x0000, pmode=9) == 0   # CineStill800 Still -> bypass fast-path!
    assert run_fast9(2, -4, jt=0x0001, pmode=9) == 0   # Tri-X 400 B&W Still -> bypass fast-path!
    assert run_fast9(2, 0, jt=0x0000, pmode=9) == 1    # Astia (no grain/c11) -> fast-path stays 1!
    assert run_fast9(0, 0, jt=0x0000, pmode=9) == 1    # Hue 0 -> fast-path stays 1!
    assert run_fast9(14, 0, jt=0x0030, pmode=9) == 1   # Live View -> fast-path stays 1!
    print("[PASS] Test 10: Hardware Grain + csel_hook (key 9 -> 32) + wl_fast CRT Still bypass OK")

    # ------------------------------------------------------------------
    # TEST 11: Combiner 11 Bloom / Red Halation / Clarity (mode=9 vs mode=11 stock)
    # ------------------------------------------------------------------
    def run_c11(key: int, hue: int, vivid: int):
        CTX_ADDR, BANK_BASE = 0x20050000, 0x20060000
        ctx = bytearray(0x80); struct.pack_into("<I", ctx, 8, BANK_BASE - 6056); struct.pack_into("<I", ctx, 48, key)
        res = emu.execute([
            *make_prop_regions(patched, pmode=9, crt_hue=hue, crt_vivid=vivid),
            *common_patched_regions(patched),
            slice_img(patched, "c11_s", 0x604E9FC0, 0x604EA040, "rx"),
            slice_img(patched, "c11_crt_h", 0x604EA550, 0x604EA630, "rx"),
            slice_img(patched, "c11_crt_b", 0x604EAA20, 0x604EAAD0, "rx"),
            slice_img(patched, "c11_t", 0x604EABA0, 0x604EABF0, "rx"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, EXPECT_HANDLE), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("ctx", CTX_ADDR, bytes(ctx), "r"),
            emu.Region("bank", BANK_BASE, bytes(256), "rw", capture=True),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"d0": key, "a0": CTX_ADDR, "a2": CTX_ADDR, "sp": emu.INITIAL_SP, "pc": struct.unpack_from("<I", patched, C11_JTBL_CRT - BASE)[0] if key == 9 else 0x604EA5A8, "psw": 0x400}, C11_RET, breakpoints=[C11_RET, 0x604EA5A2], limit=30000)
        assert res["fault"] is None and res["registers"]["pc"] in (C11_RET, 0x604EA5A2), f"C11 failed: {res}"
        bank = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "bank"))
        a_chr, a_y = struct.unpack_from("<II", bank, 68)
        b_chr, b_y = struct.unpack_from("<Ii", bank, 112)
        return a_y, a_chr & 0xFFFF, a_chr >> 16, b_y, b_chr & 0xFFFF, b_chr >> 16

    # CineStill800 (Hue 14 -> bloom str=4 tint=red)
    assert run_c11(9, 14, 0) == (748, 1024 - 138, 1024 - 966, 276, 138, 966)
    # Atrophy (Hue 29 -> clarity str=3)
    assert run_c11(9, 29, 0)[0:4] == (1260, 1260, 1260, -236)
    # Infrared BW (Hue 10, Vivid -4 -> bloom str=2)
    assert run_c11(9, 10, -4) == (881, 881, 881, 143, 143, 143)
    # Velvia (Hue 1, no bloom) -> stock_c11_crt (0x604ea56e -> 0)
    assert run_c11(9, 1, 0)[0] == 0
    # COLOR 11 -> untouched stock 0x604ea5a8 (600, 424)
    assert run_c11(11, 14, 0)[0] == 600 and run_c11(11, 14, 0)[3] == 424
    print("[PASS] Test 11: Combiner 11 (CineStill800 Halation, Atrophy Clarity, Infrared BW Bloom, COLOR11 stock) OK")

    # ------------------------------------------------------------------
    # TEST 12: Native 0x60BCB228 LCD Naming (1270 / 2323) & Text Layout
    # ------------------------------------------------------------------
    osd_bytes = (ROOT / "reference/oly_fw_analysis/analysis/penf_3.1/01_0101_41800020.decoded.bin").read_bytes()
    osd_dir8_a, osd_dir8_sz = struct.unpack_from("<II", osd_bytes, 16 * 8)
    eng_block = osd_bytes[osd_dir8_a - 0x41800020 : osd_dir8_a - 0x41800020 + osd_dir8_sz]

    def call_str(sid: int, *, pmode: int = 9, hue: int = 1, vivid: int = 0, hval: int = EXPECT_HANDLE) -> str:
        cva = 0x20080000
        ccode = b"\xdd" + struct.pack("<i", STR_HOOK - cva) + b"\x80\x08\xcb"
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(patched, "str_site", 0x60BCB220, 0x60BCB250, "rx"),
            emu.Region("caller", cva, ccode, "rx"),
            emu.Region("lang_tbl_ref", LANG_STR_TABLES, struct.pack("<I", 0xA2CE3C00 + 0x22784), "r"),
            emu.Region("eng_osd", 0xA2CE3C00, eng_block, "r"),
            emu.Region("lang_cur", 0x6160C2EC, bytes(4), "r"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
        ], {"d0": sid, "d2": 0x12345678, "sp": emu.INITIAL_SP, "pc": cva, "psw": 0x400}, cva + 7, limit=3000)
        assert res["fault"] is None and res["registers"]["pc"] == cva + 7 and res["registers"]["d2"] == 0x12345678
        ptr = res["registers"]["a0"]
        if POOL2_BLOCK <= ptr < POOL2_BLOCK + 8192:
            mem = pbuf[ptr - POOL2_BLOCK :]
        else:
            mem = eng_block[ptr - 0xA2CE3C00 :]
        end = 0
        while end + 2 <= len(mem) and mem[end : end + 2] != b"\x00\x00":
            end += 2
        return mem[:end].decode("utf-16le")

    assert call_str(1270, hue=1, vivid=0) == "01:Velvia"
    assert call_str(2323, hue=14, vivid=2) == "14:CineStill800"
    assert call_str(1270, hue=29, vivid=-3) == "29:Atrophy"
    assert call_str(1270, hue=1, vivid=-4) == "B1:Acros"
    assert call_str(2323, hue=2, vivid=-4) == "B2:Tri-X 400"
    assert call_str(1270, hue=10, vivid=-4) == "B0:Infrared BW"
    assert call_str(1270, hue=0, vivid=0) == "Color Creator"
    assert call_str(1270, hue=11, vivid=-4) == "Color Creator"
    assert call_str(1270, pmode=11, hue=1, vivid=0) == "Color Creator"
    assert call_str(2749, pmode=11, hue=1, vivid=0) == "Color Profile 1"

    import penf_color_text_probe as ctp  # type: ignore
    ctp_s = ctp.fixture()
    lbl_s = call_str(2323, hue=2, vivid=-4)
    assert len(ctp.layout(ctp_s, lbl_s, 1)["glyphs"]) == len(lbl_s)
    print(f"[PASS] Test 12: Native 0x60BCB228 LCD Naming (29 Color + 10 B&W + Hue0/COLOR11 stock + 0x60BC1FBF layout) OK")

    # ------------------------------------------------------------------
    # TEST 13: Native 0x6054EDEF EXIF Preset Tagging
    # ------------------------------------------------------------------
    def run_exif(*, pmode: int = 9, hue: int = 1, vivid: int = 0, hval: int = EXPECT_HANDLE):
        CAP = 0x200A0000
        cap = bytearray(0x5000)
        cap[1448 : 1448 + 32] = b"OLYMPUS DIGITAL CAMERA".ljust(32, b"\x00")
        cap[2196 : 2196 + 117] = b" " * 117
        cap[18598] = hue & 0xFF
        cap[18599] = vivid & 0xFF
        stack = bytearray(0x1100); struct.pack_into("<I", stack, (emu.INITIAL_SP - emu.STACK) + 8, CAP)
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(patched, "exif_site", EXIF_HOOK & ~0xF, (EXIF_HOOK + 0x20) & ~0xF, "rx"),
            emu.Region("cap", CAP, bytes(cap), "rw", capture=True),
            emu.Region("out_prop", 0x200B0000, bytes(16), "rw"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
        ], {"d0": 0x5EF1, "a1": 0x200B0000, "d2": 0x1234, "d3": 0x5678, "sp": emu.INITIAL_SP, "pc": EXIF_HOOK, "psw": 0x400}, EXIF_HOOK + 7, limit=25000)
        assert res["fault"] is None and res["registers"]["pc"] == EXIF_HOOK + 7
        out_cap = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "cap"))
        return out_cap[1448 : 1448 + 32], out_cap[2196 : 2196 + 117]

    id1, uc1 = run_exif(pmode=9, hue=14, vivid=0)
    assert id1 == b"CineStill800" + b"\x00" * 20 and uc1.startswith(b"Caduceus CineStill800 ")
    id2, uc2 = run_exif(pmode=9, hue=2, vivid=-4)
    assert id2 == b"Tri-X 400" + b"\x00" * 23 and uc2.startswith(b"Caduceus Tri-X 400 ")
    assert run_exif(pmode=11, hue=14, vivid=0)[0].startswith(b"OLYMPUS DIGITAL CAMERA")
    assert run_exif(pmode=9, hue=0, vivid=0)[0].startswith(b"OLYMPUS DIGITAL CAMERA")
    print("[PASS] Test 13: Native 0x6054EDEF EXIF ImageDescription & UserComment (Color + B&W + stock) OK")

    # ------------------------------------------------------------------
    # TEST 14: SDK API dead-table kill + Sec 4..8 early-boot UNMAPPED audit
    # ------------------------------------------------------------------
    stk_k = bytearray(0x1100)
    struct.pack_into("<I", stk_k, emu.INITIAL_SP - emu.STACK, 0x606FAAB0)
    res_k = emu.execute([
        *common_patched_regions(patched),
        emu.Region("stack", emu.STACK, bytes(stk_k), "rw"),
    ], {"d0": 0x777, "sp": emu.INITIAL_SP, "pc": struct.unpack_from("<I", patched, SDK_API_KILL - BASE)[0], "psw": 0x400}, 0x606FAAB0, limit=10)
    assert res_k["fault"] is None and res_k["registers"]["d0"] == 0, f"SDK_API_KILL failed: {res_k}"

    early_bss = struct.pack("<BBH", 0x07, 0, 0)
    for ep_name, pc, regs_ep, stop_pc, extra in [
        ("c11_crt", struct.unpack_from("<I", patched, C11_JTBL_CRT - BASE)[0], {"d0": 9, "a0": 0x20050000, "a2": 0x20050000}, 0x604EA5A2, [
            slice_img(patched, "c11s", 0x604E9FC0, 0x604EA040, "rx"),
            slice_img(patched, "c11c", 0x604EA550, 0x604EA630, "rx"),
            slice_img(patched, "c11t", 0x604EABA0, 0x604EABF0, "rx"),
            emu.Region("ctx", 0x20050000, struct.pack("<13I", 0, 0, 0x20060000 - 6056, 0, 0, 0, 0, 0, 0, 0, 0, 0, 9), "r"),
            emu.Region("bank", 0x20060000, bytes(256), "rw"),
        ]),
        ("crt_tint", 0x20070000, {"a3": 0x20001000}, 0x20070007, [
            emu.Region("caller", 0x20070000, b"\xdd" + struct.pack("<i", struct.unpack_from("<I", patched, CRT_TINT_JTBL - BASE)[0] - 0x20070000) + b"\xf0\x18\xcb\xcb", "rx"),
            slice_img(patched, "tt_c", 0x604F2560, 0x604F2665, "rx"),
            slice_img(patched, "tt_t", 0x6062E700, 0x6062EC00, "r"),
            slice_img(patched, "tt_j", 0x605FA3D0, 0x605FA600, "r"),
            emu.Region("R", 0x20001000, bytes(0x500), "r"),
        ]),
        ("wl_fast_crt", struct.unpack_from("<I", patched, WL_FAST_JTBL_CRT - BASE)[0], {"d1": 0}, WL_FAST_RET1, [
            slice_img(patched, "wfr", 0x604C4C00, 0x604C4C10, "rx"),
        ]),
    ]:
        rr = emu.execute([
            *sec13_tramp_regions(patched),
            emu.Region("bss", BSS_SEC_MASK, early_bss, "r"),
            emu.Region("stack", emu.STACK, bytes(0x1100), "rw"),
            *extra,
        ], {**regs_ep, "sp": emu.INITIAL_SP, "pc": pc, "mdr": stop_pc, "psw": 0x400}, stop_pc, limit=5000)
        assert rr["fault"] is None and rr["registers"]["pc"] == stop_pc, f"Early-boot {ep_name} fault: {rr}"

    print("[PASS] Test 14: SDK API kill & Sec 4..8 unmapped early-boot safety OK")

    # ------------------------------------------------------------------
    # TEST 15: CRT WB 30-step tint neutralizer (0x604fbcc8) & Curve LV bit-24 (0x604f60f1)
    # ------------------------------------------------------------------
    assert patched[0x604F60F1 - BASE] == 0x05, "Curve LV btst bit-24 fix missing at 0x604f60f1"

    def run_wb_crt(
        img: bytes,
        *,
        pmode: int = 9,
        hue: int = 5,
        vivid: int = 0,
        live_mode: bool = False,
        sec_mask: int = 0xFF,
        hval: int = EXPECT_HANDLE,
        map_sec48: bool = True,
    ) -> tuple[int, int, int, int]:
        cva = 0x200C0000
        IN_GAINS = 0x200C1000
        OUT_GAINS = 0x200C1100
        MODE_BUF = 0x200C1200
        mode_ptr = 0 if live_mode else MODE_BUF
        # caller executes `call 0x604fbcc8,[d2,d3,a2,a3],84; nop; break`
        ccode = b"\xdd" + struct.pack("<i", 0x604FBCC8 - cva) + b"\xf0\x54\xcb\xff"
        stack = bytearray(0x1200)
        sp_off = emu.INITIAL_SP - emu.STACK
        struct.pack_into("<IIIII", stack, sp_off + 4, mode_ptr, 0, 0, hue & 0xFF, vivid & 0xFF)
        regions = [
            *sec13_tramp_regions(img),
            *make_prop_regions(img, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(img, "wb_code", 0x604FBB00, 0x604FC2B0, "rx"),
            slice_img(img, "wb_tbl1", 0x60618F40, 0x60619400, "r"),
            slice_img(img, "wb_tbl2", 0x60631480, 0x60631500, "r"),
            emu.Region("caller", cva, ccode, "rx"),
            emu.Region("in_gains", IN_GAINS, struct.pack("<HHHH", 512, 448, 256, 256), "r"),
            emu.Region("out_gains", OUT_GAINS, bytes(8), "rw", capture=True),
            emu.Region("mode_buf", MODE_BUF, bytes([0, 0, pmode & 0xFF, 0]), "r"),
            emu.Region("bss", BSS_SEC_MASK, struct.pack("<BBH", sec_mask, 0, hval), "r"),
            emu.Region("stack", emu.STACK, bytes(stack), "rw"),
        ]
        if map_sec48:
            regions += [
                slice_img(img, "sec4_crt_ui", 0x609870F0, 0x609877CC, "rx"),
                slice_img(img, "sec6_tables", 0x610F1E50, 0x610F2000, "rx"),
                slice_img(img, "cad_code",    0x6115B000, 0x6115B800, "rx"),
                emu.Region("pool2", POOL2_BLOCK, pbuf, "r"),
            ]
        res = emu.execute(
            regions,
            {"d0": 0, "d1": 0, "a0": OUT_GAINS, "a1": IN_GAINS, "sp": emu.INITIAL_SP, "pc": cva, "psw": 0x400},
            cva + 7,
            limit=30000,
        )
        assert res["fault"] is None and res["registers"]["pc"] == cva + 7, f"WB CRT fault: {res}"
        out_raw = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "out_gains"))
        return struct.unpack_from("<HHHH", out_raw, 0)

    # 15a: Stock mode=9 Hue=5 Vivid=0 MUST shift R/B gains strongly away from neutral (512, 448, 256, 256)
    stock_h5 = run_wb_crt(stock, pmode=9, hue=5, vivid=0, map_sec48=False)
    assert stock_h5[:2] != (512, 448), f"Expected stock CRT WB shift on Hue=5, got {stock_h5}"
    # 15b: Still/CRT capture per-preset WB in LOOKS.BIN strictly on CRT:
    assert run_wb_crt(patched, pmode=9, hue=1, vivid=0) == (512, 448, 256, 256)
    provia = run_wb_crt(patched, pmode=9, hue=5, vivid=0)
    assert provia == (542, 474, 256, 256) and provia != stock_h5, f"Provia400 WB mismatch: {provia}"
    cs800 = run_wb_crt(patched, pmode=9, hue=14, vivid=0)
    assert cs800 == (492, 466, 256, 256) and cs800[0] < 512 and cs800[1] > 448, f"CS800 WB mismatch: {cs800}"
    cuban = run_wb_crt(patched, pmode=9, hue=20, vivid=0)
    assert cuban == (542, 422, 256, 256) and cuban[0] > 512 and cuban[1] < 448, f"Cuban WB mismatch: {cuban}"
    assert run_wb_crt(patched, pmode=9, hue=1, vivid=-4) == (512, 448, 256, 256)
    # 15c: Hue=0 in CRT matches stock byte-for-byte
    assert run_wb_crt(patched, pmode=9, hue=0, vivid=0) == run_wb_crt(stock, pmode=9, hue=0, vivid=0, map_sec48=False)
    # 15d: Early boot (sec_mask=0x07, Sec 4..8 unmapped) falls back cleanly to stock
    assert run_wb_crt(patched, pmode=9, hue=5, vivid=0, sec_mask=0x07, hval=0, map_sec48=False) == stock_h5
    # 15e: COLOR (mode=11) matches stock identically
    assert run_wb_crt(patched, pmode=11, hue=5, vivid=0) == run_wb_crt(stock, pmode=11, hue=5, vivid=0, map_sec48=False)
    # 15f: Live View (mode_ptr == 0, 0x604b7055 <- 0x60538d43) applies per-preset WB ONLY in CRT!
    assert run_wb_crt(patched, pmode=9, hue=20, vivid=0, live_mode=True) == (542, 422, 256, 256)
    assert run_wb_crt(patched, pmode=9, hue=14, vivid=0, live_mode=True) == (492, 466, 256, 256)
    assert run_wb_crt(patched, pmode=9, hue=0,  vivid=0, live_mode=True) == (512, 448, 256, 256)
    assert run_wb_crt(patched, pmode=11, hue=20, vivid=0, live_mode=True) == (512, 448, 256, 256)
    assert run_wb_crt(patched, pmode=9, hue=20, vivid=0, live_mode=True, sec_mask=0x07, hval=0, map_sec48=False) == (512, 448, 256, 256)
    print(f"[PASS] Test 15: Per-preset WB Still+LiveView in 0x604fbcc8 (Provia={provia}, CS800={cs800}, Cuban={cuban}) & Curve LV bit-24 OK")

    # ------------------------------------------------------------------
    # TEST 16: Native child[11] CRT Bottom-Bar Label (crt_upd_73/15 + 0x60e04828 untouched)
    # ------------------------------------------------------------------
    import subprocess, tempfile

    # 16a: Verify paint vtable 0x60E04828 stays 100% pure fishcu_paint_fn (0x60fdc52b)
    assert struct.unpack_from("<I", patched, 0x60E04828 - BASE)[0] == 0x60FDC52B, "0x60E04828 paint vtable modified!"

    AS_BIN = ROOT / "toolchains/mn10300/bin/mn10300-elf-as"
    OBJCOPY_BIN = ROOT / "toolchains/mn10300/bin/mn10300-elf-objcopy"

    def asm_bytes(src: str) -> bytes:
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "s.s"
            op = Path(td) / "s.o"
            bp = Path(td) / "s.bin"
            sp.write_text(".text\n" + src + "\n")
            subprocess.run([str(AS_BIN), "-o", str(op), str(sp)], check=True)
            subprocess.run([str(OBJCOPY_BIN), "-O", "binary", str(op), str(bp)], check=True)
            return bp.read_bytes()

    UI_LOG = 0x200D0000
    # Log layout (64 B):
    #   +0  u32 fishcu_upd_cnt
    #   +4  u32 settext_cnt    +8  u32 settext_a0    +12 u32 settext_a1
    #   +16 u32 setcolor_cnt   +20 u32 setcolor_a0   +24 u32 setcolor_d0
    #   +28 u32 setvis_cnt     +32 u32 setvis_a0     +36 u32 setvis_d0
    stub_fishcu_upd = asm_bytes(f"""
        mov {UI_LOG},a0
        mov (0,a0),d0
        inc d0
        mov d0,(0,a0)
        mov 0x42,d0
        ret [d2,d3,a2,a3],60
    """)
    stub_settext = asm_bytes(f"""
        mov {UI_LOG},a2
        mov (4,a2),d0
        inc d0
        mov d0,(4,a2)
        mov a0,(8,a2)
        mov a1,(12,a2)
        mov 1,d0
        ret [d2,d3,a2,a3],24
    """)
    stub_setcolor = asm_bytes(f"""
        mov {UI_LOG},a1
        mov (16,a1),d1
        inc d1
        mov d1,(16,a1)
        mov a0,(20,a1)
        mov d0,(24,a1)
        ret [d2,a2],12
    """)
    stub_setvis = asm_bytes(f"""
        mov {UI_LOG},a1
        mov (28,a1),d1
        inc d1
        mov d1,(28,a1)
        mov a0,(32,a1)
        mov d0,(36,a1)
        ret [d2,d3,a2],16
    """)

    def run_crt_upd(
        hook_addr: int,
        resume_addr: int,
        *,
        ed_key: int,
        hue: int,
        vivid: int,
        pmode: int = 9,
        prop179_msg: int = 0,
        child11_ptr: int = 0x200D8800,
        sec_mask: int = 0xFF,
        hval: int = EXPECT_HANDLE,
    ):
        WIDG = 0x200D1000
        widg = bytearray(0x400)
        struct.pack_into("<I", widg, 836, child11_ptr)
        struct.pack_into("<H", widg, 868, prop179_msg)
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(patched, "upd_site", hook_addr & ~0xF, (hook_addr + 0x20) & ~0xF, "rx"),
            emu.Region("ed_key",   0x6161B81C, struct.pack("<HI", ed_key, 0), "r"),
            emu.Region("bss",      BSS_SEC_MASK, struct.pack("<BBH", sec_mask, 0, hval), "r"),
            emu.Region("pool2",    POOL2_BLOCK, pbuf, "r"),
            emu.Region("widg",     WIDG, bytes(widg), "r"),
            emu.Region("st_upd",   0x60FDC4E3, stub_fishcu_upd, "rx"),
            emu.Region("st_stxt",  0x60C00C52, stub_settext, "rx"),
            emu.Region("st_scol",  0x60CFCB35, stub_setcolor, "rx"),
            emu.Region("st_svis",  0x60CFCB51, stub_setvis, "rx"),
            emu.Region("ui_log",   UI_LOG, bytes(64), "rw", capture=True),
            emu.Region("stack",    emu.STACK, bytes(0x1100), "rw"),
        ], {
            "a0": WIDG, "a2": 0x11223344, "d2": 0x1111, "d3": 0x2222, "a3": 0x3333,
            "sp": emu.INITIAL_SP, "pc": hook_addr, "psw": 0x400,
        }, resume_addr, limit=10000)
        assert res["fault"] is None and res["registers"]["pc"] == resume_addr, f"upd fail: {res}"
        assert res["registers"]["d0"] == 0x42
        assert (res["registers"]["d2"], res["registers"]["d3"], res["registers"]["a2"], res["registers"]["a3"]) == (
            0x1111, 0x2222, 0x11223344, 0x3333
        ), f"callee-saved clobber: {res['registers']}"
        lg = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "ui_log"))
        return struct.unpack_from("<10I", lg, 0)

    # 16b: Both crt_upd_73 (open) and crt_upd_15 (update) drive child[11] cleanly
    for h_addr, r_addr in [(0x60C17373, 0x60C17378), (0x60C17415, 0x60C1741A)]:
        # Active Color preset (Hue 14 -> "14:CineStill800")
        u, tc, ta0, ta1, cc, ca0, cd0, vc, va0, vd0 = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=14, vivid=0)
        assert (u, tc, ta0, cc, ca0, cd0, vc, va0, vd0) == (1, 1, 0x200D8800, 1, 0x200D8800, 4, 1, 0x200D8800, 1)
        lbl_c = pbuf[ta1 - POOL2_BLOCK : ta1 - POOL2_BLOCK + 32].decode("utf-16le").split("\x00", 1)[0]
        assert lbl_c == "14:CineStill800", f"Unexpected CRT color label: {lbl_c!r}"

        # Active B&W preset (Hue 2, Vivid -4 -> "B2:Tri-X 400")
        u, tc, ta0, ta1, cc, ca0, cd0, vc, va0, vd0 = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=2, vivid=-4)
        assert (u, tc, cc, cd0, vc, vd0) == (1, 1, 1, 4, 1, 1)
        lbl_bw = pbuf[ta1 - POOL2_BLOCK : ta1 - POOL2_BLOCK + 32].decode("utf-16le").split("\x00", 1)[0]
        assert lbl_bw == "B2:Tri-X 400", f"Unexpected CRT B&W label: {lbl_bw!r}"

        # Hue 0 -> hide child[11] cleanly (vis=0, no settext/setcolor)
        u, tc, _, _, cc, _, _, vc, va0, vd0 = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=0, vivid=0)
        assert (u, tc, cc, vc, va0, vd0) == (1, 0, 0, 1, 0x200D8800, 0)

        # Stock alert message active (prop179+4 in 1..11) -> leave child[11] untouched
        u, tc, _, _, cc, _, _, vc, _, _ = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=14, vivid=0, prop179_msg=4)
        assert (u, tc, cc, vc) == (1, 0, 0, 0)

        # COLOR (0x13B2) -> leave child[11] 100% untouched
        u, tc, _, _, cc, _, _, vc, _, _ = run_crt_upd(h_addr, r_addr, ed_key=0x13B2, hue=14, vivid=0)
        assert (u, tc, cc, vc) == (1, 0, 0, 0)

        # Before LOOKS.BIN loaded (hval=0) or null child[11] -> skip safely
        u, tc, _, _, cc, _, _, vc, _, _ = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=14, vivid=0, hval=0)
        assert (u, tc, cc, vc) == (1, 0, 0, 0)
        u, tc, _, _, cc, _, _, vc, _, _ = run_crt_upd(h_addr, r_addr, ed_key=0x13A8, hue=14, vivid=0, child11_ptr=0)
        assert (u, tc, cc, vc) == (1, 0, 0, 0)

    print("[PASS] Test 16: Native child[11] CRT Bottom-Bar Label ('14:CineStill800'/'B2:Tri-X 400', Hue0 hide, stock-msg/COLOR/boot safe, 0x60E04828 untouched) OK")

    # =========================================================================
    # TEST 17: Per-Photo Playback INFO EXIF Look Naming (0x60BE61AE -> 0x7CC0)
    # =========================================================================
    # 17a: Verify patched immediate at 0x60BE61AE (mov 0x7cc0, d3 = 2f c0 7c)
    assert patched[0x60BE61AE - BASE : 0x60BE61B1 - BASE] == bytes.fromhex("2fc07c"), (
        f"Unexpected bytes at 0x60BE61AE: {patched[0x60BE61AE - BASE : 0x60BE61B1 - BASE].hex()}"
    )

    # 17b: Run real [GUI App picmode] 0x60be5ef3 for Playback detail (d1 == 0):
    #      case 22 (Color Creator) -> 0x7cc0; case 21 (e-Portrait) -> 114 unchanged.
    STUB_RET_LOG = asm_bytes("clr d0\nret [a2,a3],8\n")
    STUB_OBJ_GET = asm_bytes("mov 0x200E1000,a0\nret [],4\n")
    STUB_VTBL_FN = asm_bytes("clr d0\nrets\n")
    def run_picmode_detail(color_tone: int) -> int:
        # Obj at 0x200E1000 -> vtable at 0x200E1010 -> slot +8 points to STUB_VTBL_FN
        obj_mem = struct.pack("<I", 0x200E1010) + bytes(12) + struct.pack("<III", 0, 0, 0x200E1040)
        cva = 0x200E0000
        # 32-bit call 0x60be5ef3,[d2,d3,a2],12 (mask=0xe0, frame=12)
        call_stub = b"\xdd" + struct.pack("<i", 0x60BE5EF3 - cva) + b"\xe0\x0c\xcb"
        res = emu.execute([
            slice_img(patched, "picmode_fn", 0x60BE5EF0, 0x60BE6350, "rx"),
            slice_img(patched, "picmode_jtbl", 0x60DDBB90, 0x60DDBD00, "r"),
            emu.Region("pm_call",  cva, call_stub, "rx"),
            emu.Region("st_log1",  0x60D1075C, STUB_RET_LOG, "rx"),
            emu.Region("st_log2",  0x60D107FE, STUB_RET_LOG, "rx"),
            emu.Region("st_geto",  0x6072F396, STUB_OBJ_GET, "rx"),
            emu.Region("obj_mem",  0x200E1000, obj_mem, "r"),
            emu.Region("vtbl_fn",  0x200E1040, STUB_VTBL_FN, "rx"),
            emu.Region("stack",    emu.STACK - 0x1000, bytes(0x2100), "rw"),
        ], {
            "d0": color_tone, "d1": 0, "a0": 0,
            "sp": emu.INITIAL_SP, "pc": cva, "psw": 0x400,
        }, cva + 7, limit=10000)
        assert res["fault"] is None and res["registers"]["pc"] == cva + 7, f"picmode_detail({color_tone}) fault: {res}"
        return res["registers"]["d0"]

    assert run_picmode_detail(22) == 0x7CC0, f"Expected 0x7cc0 for case 22, got 0x{run_picmode_detail(22):x}"
    assert run_picmode_detail(21) == 114, f"Expected 114 for case 21, got {run_picmode_detail(21)}"

    # 17c: Test 0x60BCB228 (str_name_hook) with 0x7CC0 reading per-photo EXIF via 0x602FD0E4
    EXIF_LOG = 0x200E2000
    EXIF_STR_BUF = 0x200E2100
    def call_pb_str(sid: int, exif_ascii: bytes | None, *, hue: int = 9, vivid: int = 0, pmode: int = 9, hval: int = EXPECT_HANDLE) -> tuple[str, int, bytes]:
        # Stub 0x602fd0e4 (api_play_Get_ExifTag_ASCII): logs (count, d0=ifd, d1=tag) and returns EXIF_STR_BUF or 0
        ret_ptr = EXIF_STR_BUF if exif_ascii is not None else 0
        stub_exif = asm_bytes(f"""
            mov {EXIF_LOG},a2
            mov (a2),d2
            add 1,d2
            mov d2,(a2)
            mov d0,(4,a2)
            mov d1,(8,a2)
            mov {ret_ptr},a0
            ret [d2,d3,a2,a3],64
        """)
        cva = 0x200E0200
        caller = b"\xdd" + struct.pack("<i", STR_HOOK - cva) + b"\x80\x08\xcb"
        res = emu.execute([
            *common_patched_regions(patched),
            *make_prop_regions(patched, pmode=pmode, crt_hue=hue, crt_vivid=vivid),
            slice_img(patched, "str_site", 0x60BCB220, 0x60BCB250, "rx"),
            emu.Region("st_exif",  0x602FD0E4, stub_exif, "rx"),
            emu.Region("lang_tbl_ref", LANG_STR_TABLES, struct.pack("<I", 0xA2CE3C00 + 0x22784), "r"),
            emu.Region("eng_osd",  0xA2CE3C00, eng_block, "r"),
            emu.Region("lang_cur", 0x6160C2EC, bytes(4), "r"),
            emu.Region("exif_s",   EXIF_STR_BUF, (exif_ascii or b"") + b"\x00", "r"),
            emu.Region("exif_lg",  EXIF_LOG, bytes(32), "rw", capture=True),
            emu.Region("bss",      BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2",    POOL2_BLOCK, pbuf, "rw", capture=True),
            emu.Region("caller",   cva, caller, "rx"),
            emu.Region("stack",    emu.STACK, bytes(0x1100), "rw"),
        ], {
            "d0": sid, "d2": 0x12345678, "d3": 0x33334444, "a2": 0x55556666, "a3": 0x77778888,
            "sp": emu.INITIAL_SP, "pc": cva, "psw": 0x400,
        }, cva + 7, limit=10000)
        assert res["fault"] is None and res["registers"]["pc"] == cva + 7, f"call_pb_str({sid:#x}, {exif_ascii!r}) fault: {res}"
        # Callee-saved regs (d2, d3, a2, a3) & sp must be untouched!
        assert (res["registers"]["d2"], res["registers"]["d3"], res["registers"]["a2"], res["registers"]["a3"], res["registers"]["sp"]) == (
            0x12345678, 0x33334444, 0x55556666, 0x77778888, emu.INITIAL_SP
        ), f"callee-saved/sp clobber: {res['registers']}"
        lg = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "exif_lg"))
        cnt, ifd, tag = struct.unpack_from("<III", lg, 0)
        if cnt > 0:
            assert (ifd, tag) == (1, 0x010E), f"Bad EXIF query: ifd={ifd}, tag=0x{tag:x}"
        p_after = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "pool2"))
        # Verify ONLY P+7040..7065 may ever change
        assert p_after[:7040] == pbuf[:7040], "Modified P before +7040!"
        assert p_after[7066:] == pbuf[7066:], "Modified P after +7065!"
        ptr = res["registers"]["a0"]
        if POOL2_BLOCK <= ptr < POOL2_BLOCK + len(p_after):
            off = ptr - POOL2_BLOCK
            s_out = p_after[off : off + 32].decode("utf-16le").split("\x00", 1)[0]
        else:
            mem = eng_block[ptr - 0xA2CE3C00 :]
            end = 0
            while end + 2 <= len(mem) and mem[end : end + 2] != b"\x00\x00":
                end += 2
            s_out = mem[:end].decode("utf-16le")
        return s_out, cnt, p_after

    # Live dial is Hue 9 ("09:Kodachrome64"), yet Playback of Portra 400 photo shows "Portra 400"!
    s, cnt, _ = call_pb_str(0x7CC0, b"Portra 400", hue=9)
    assert s == "Portra 400" and cnt == 1
    # Exact 12-char name & trailing-space trim
    s, cnt, _ = call_pb_str(0x7CC0, b"CineStill800", hue=1)
    assert s == "CineStill800" and cnt == 1
    s, cnt, _ = call_pb_str(0x7CC0, b"Velvia    ", hue=9)
    assert s == "Velvia" and cnt == 1
    # Stock "OLYMPUS DIGITAL CAMERA" (22 chars), >12 chars, empty, spaces, control char, non-ASCII, NULL -> "Color Creator"
    for bad in [b"OLYMPUS DIGITAL CAMERA", b"1234567890123", b"", b"   ", b"Bad\x01Name", b"Caf\xc3\xa9", None]:
        s, cnt, _ = call_pb_str(0x7CC0, bad, hue=9)
        assert s == "Color Creator" and cnt == 1, f"Bad EXIF {bad!r} -> {s!r}"
    # Before LOOKS.BIN loaded (hval=0) -> safe fallback "Color Creator" WITHOUT calling EXIF reader
    s, cnt, _ = call_pb_str(0x7CC0, b"Portra 400", hue=9, hval=0)
    assert s == "Color Creator" and cnt == 0
    # Normal SCP / Live View ID 1270 still shows live dial look ("09:Kodachrome64") without calling EXIF reader
    s, cnt, _ = call_pb_str(1270, b"Portra 400", hue=9)
    assert s == "09:Kodachrome64" and cnt == 0

    print("[PASS] Test 17: Per-Photo Playback INFO EXIF Look Naming (0x60BE61AE->0x7CC0, 'Portra 400'/'CineStill800', stock/boot/register safe) OK")

    # =========================================================================
    # TEST 18: Live-View Focus Distance Bar + Depth of Field (v0.6.0-dof)
    # =========================================================================
    # Reference Python math & RLE 0x03 pixel decoder matching hud_dof_penf.inc
    LOG_FRAC = [0,1,3,4,5,7,8,9,10,11,13,14,15,16,17,18,19,20,21,22,22,23,24,25,26,27,27,28,29,30,31,31]
    def ref_pos_of(mm: int) -> int:
        if mm == 0xFFFFFFFF:
            return 334
        if mm == 0:
            return 0
        m = mm.bit_length() - 1
        norm = (mm << (31 - m)) & 0xFFFFFFFF
        frac = (norm >> 26) & 31
        L = 32 * m + LOG_FRAC[frac]
        if L < 255:
            return 0
        x = ((L - 255) * 310) // 220
        return min(x, 310)

    def ref_bar_pixels(xf: int, xn: int, xr: int) -> list[list[int]]:
        grid = []
        for row in range(12):
            r = []
            for x in range(340):
                dx = (x - (xf - 2)) & 0xFFFFFFFF
                if dx < 6 and 3 <= row <= 8:
                    r.append(16 if dx in (0, 5) else 4)
                elif row in (2, 9):
                    r.append(16)
                elif 3 <= row <= 8:
                    r.append(51 if xn <= x <= xr else 17)
                else:
                    r.append(0)
            grid.append(r)
        return grid

    def decode_rle03(buf: bytes, size: int) -> tuple[int, int, list[list[int]]]:
        hdr = struct.unpack_from("<I", buf, 0)[0]
        assert (hdr >> 24) == 3, f"Bad fmt: {hdr >> 24}"
        h = (hdr & 0xFFF) + 1
        w = ((hdr >> 12) & 0xFFF) + 1
        pixels: list[int] = []
        off = 4
        while off + 8 <= size and len(pixels) < w * h:
            lo, hi = struct.unpack_from("<II", buf, off)
            v = lo | (hi << 32)
            for k in range(6):
                code = (v >> (k * 10)) & 0x3FF
                col = code >> 2
                run = (code & 3) + 1
                pixels.extend([col] * run)
                if len(pixels) >= w * h:
                    break
            off += 8
        assert len(pixels) == w * h, f"Decoded {len(pixels)} != {w*h}"
        return w, h, [pixels[y*w : (y+1)*w] for y in range(h)]

    # Verify static inf_bits (17x21) & dot_bits (5x5) & clear_bits (1x1) decode cleanly!
    # Also simulate full hud_hook -> hud_update -> widget creation -> optical math -> RLE render!
    HUD_LOG = 0x200F0000      # counts & args log (512 B)
    HUD_B_BUF = 0xA1440000    # simulated 8192 B uncached Class-2 buffer B from stock_malloc
    HUD_GSCR  = 0x200F1000    # GScreen object (+412 = panel_ptr)
    HUD_PAN1  = 0x200F2000    # Panel 10 instance #1 (+0=0x60ea892c, +1124=child83 shutter)
    HUD_PAN2  = 0x200F3000    # Panel 10 instance #2 (for rebuild test)
    HUD_SH_W  = 0x200F4000    # Shutter speed child[83]
    HUD_LENS  = 0x200F4100    # LensInfo record (+12 = u32 focus_mm)
    HUD_EVT   = 0x200F4200    # Event record (+0 = event code)
    HUD_WBASE = 0x200F5000    # Created widgets table (12 x 64 B)

    # HUD_LOG layout:
    # +0  filter_cnt    +4  malloc_cnt    +8  create_cnt    +12 addchild_cnt
    # +16 oncreate_cnt  +20 sethandle_cnt +24 settext_cnt   +28 setvis_cnt
    # +32 last_sh_w     +36 last_sh_hdl   +40 last_vis_val  +44 bar_first_hdl
    # +48 next_w_idx    +52 getchild_ret  +56 isvis_ret     +60 lens_ret
    # +64 fl2_ret       +68 av_ret        +72 created_ids[12] (+72..+119)
    stub_evf = asm_bytes(f"""
        mov {HUD_LOG},a2
        mov (0,a2),d0
        inc d0
        mov d0,(0,a2)
        clr d0
        mov d0,(a0)
        mov 0x55,d0
        ret [d2,a2,a3],176
    """)
    stub_gscr = asm_bytes(f"mov {HUD_GSCR},a0\nretf [],0\n")
    stub_malloc = asm_bytes(f"""
        mov {HUD_LOG},a0
        mov (4,a0),d1
        inc d1
        mov d1,(4,a0)
        mov {HUD_B_BUF},a0
        ret [],4
    """)
    stub_create = asm_bytes(f"""
        mov {HUD_LOG},a2
        mov (8,a2),d2
        inc d2
        mov d2,(8,a2)
        mov (48,a2),d2
        mov d2,d0
        asl2 d0
        mov d0,a3
        add a2,a3
        movhu (2,a1),d0
        mov d0,(72,a3)
        mov d2,d0
        add 1,d0
        mov d0,(48,a2)
        asl 6,d2
        mov {HUD_WBASE},a0
        add d2,a0
        ret [d2,a2,a3],24
    """)
    stub_addchild = asm_bytes(f"""
        mov {HUD_LOG},a2
        mov (12,a2),d0
        inc d0
        mov d0,(12,a2)
        mov 1,d0
        ret [a2],8
    """)
    stub_getchild = asm_bytes(f"""
        mov {HUD_LOG},a0
        mov (52,a0),a0
        ret [d2,d3,a2,a3],24
    """)
    stub_oncreate = asm_bytes(f"""
        movm [a2],(sp)
        mov {HUD_LOG},a2
        mov (16,a2),d0
        inc d0
        mov d0,(16,a2)
        mov 1,d0
        ret [a2],4
    """)
    stub_sethandle = asm_bytes(f"""
        movm [d2,a2,a3],(sp)
        mov {HUD_LOG},a2
        mov (20,a2),d2
        mov d2,d0
        asl2 d0
        mov d0,a3
        add a2,a3
        mov a1,(128,a3)
        inc d2
        mov d2,(20,a2)
        mov a0,(32,a2)
        mov a1,(36,a2)
        mov 0,a0
        ret [d2,a2,a3],12
    """)
    stub_settext8013 = asm_bytes(f"""
        movm [a2],(sp)
        mov {HUD_LOG},a2
        mov (24,a2),d0
        inc d0
        mov d0,(24,a2)
        ret [a2],4
    """)
    stub_setvis_hud = asm_bytes(f"""
        mov {HUD_LOG},a2
        mov (28,a2),d2
        inc d2
        mov d2,(28,a2)
        mov d0,(40,a2)
        ret [d2,d3,a2],16
    """)
    stub_isvis_hud = asm_bytes(f"""
        mov {HUD_LOG},a0
        mov (56,a0),d0
        retf [],0
    """)
    stub_lens_get = asm_bytes(f"""
        mov {HUD_LOG},a0
        mov (60,a0),a0
        ret [],4
    """)
    stub_fl2_get = asm_bytes(f"""
        mov {HUD_LOG},a2
        mov (64,a2),d0
        ret [a2],8
    """)
    stub_prop_av = asm_bytes(f"""
        mov {HUD_LOG},a0
        mov (68,a0),d0
        ret [d2,d3],12
    """)

    # Persistent P (seeded with garbage in HUD_OFF..HUD_OFF+123!) and B across ticks
    p_hud = bytearray(pbuf)
    p_hud[7360:7484] = b"\x5A" * 124
    b_hud = bytearray(8192)
    gscr_mem = bytearray(512)
    pan1_mem = bytearray(0x500)
    struct.pack_into("<I", pan1_mem, 0, 0x60EA892C)
    struct.pack_into("<I", pan1_mem, 1124, HUD_SH_W)
    pan2_mem = bytearray(0x500)
    struct.pack_into("<I", pan2_mem, 0, 0x60EA892C)
    struct.pack_into("<I", pan2_mem, 1124, HUD_SH_W)

    def run_hud_tick(
        *,
        evt_code: int = 0xF001,
        hval: int = EXPECT_HANDLE,
        panel_ptr: int = HUD_PAN1,
        getchild_ret: int = HUD_WBASE,
        isvis_ret: int = 1,
        lens_ok: bool = True,
        focus_mm: int = 2500,
        fl2: int = 40,
        av_q88: int = 1024,
    ):
        nonlocal p_hud, b_hud
        struct.pack_into("<I", gscr_mem, 412, panel_ptr)
        lens_mem = bytearray(32)
        struct.pack_into("<I", lens_mem, 12, focus_mm)
        log_in = bytearray(256)
        struct.pack_into("<I", log_in, 52, getchild_ret)
        struct.pack_into("<I", log_in, 56, isvis_ret)
        struct.pack_into("<I", log_in, 60, HUD_LENS if lens_ok else 0)
        struct.pack_into("<I", log_in, 64, fl2)
        struct.pack_into("<I", log_in, 68, av_q88)
        res = emu.execute([
            *common_patched_regions(patched),
            slice_img(patched, "hud_site",   0x60BB9370, 0x60BB9390, "rx"),
            slice_img(patched, "hud_rodata", 0x61158E40, 0x611591A0, "r"),
            slice_img(patched, "av_fn",      0x605D7360, 0x605D7600, "rx"),
            slice_img(patched, "av_tbl",     0x6065D540, 0x6065D700, "r"),
            emu.Region("st_evf",    0x60D12112, stub_evf, "rx"),
            emu.Region("st_gscr",   0x60BE8D1A, stub_gscr, "rx"),
            emu.Region("st_mal",    0x60023459, stub_malloc, "rx"),
            emu.Region("st_crt",    0x60BE8D31, stub_create, "rx"),
            emu.Region("st_add",    0x60BBE712, stub_addchild, "rx"),
            emu.Region("st_gch",    0x60BBE7EE, stub_getchild, "rx"),
            emu.Region("st_onc",    0x60BC0074, stub_oncreate, "rx"),
            emu.Region("st_shd",    0x60BFD408, stub_sethandle, "rx"),
            emu.Region("st_stx",    0x60BFC1B1, stub_settext8013, "rx"),
            emu.Region("st_vis",    0x60CFCB51, stub_setvis_hud, "rx"),
            emu.Region("st_ivis",   0x60BB9BFB, stub_isvis_hud, "rx"),
            emu.Region("st_lens",   0x6015C8FD, stub_lens_get, "rx"),
            emu.Region("st_fl2",    0x601871C7, stub_fl2_get, "rx"),
            emu.Region("st_prop",   0x600750EE, stub_prop_av, "rx"),
            emu.Region("gscr",      HUD_GSCR, bytes(gscr_mem), "r"),
            emu.Region("pan1",      HUD_PAN1, bytes(pan1_mem), "r"),
            emu.Region("pan2",      HUD_PAN2, bytes(pan2_mem), "r"),
            emu.Region("lens",      HUD_LENS, bytes(lens_mem), "r"),
            emu.Region("evt",       HUD_EVT, struct.pack("<I", evt_code), "rw"),
            emu.Region("hud_log",   HUD_LOG, bytes(log_in), "rw", capture=True),
            emu.Region("bss",       BSS_SEC_MASK, struct.pack("<BBH", 0xFF, 0, hval), "r"),
            emu.Region("pool2",     POOL2_BLOCK, bytes(p_hud), "rw", capture=True),
            emu.Region("hud_b",     HUD_B_BUF, bytes(b_hud), "rw", capture=True),
            emu.Region("stack",     emu.STACK - 0x400, bytes(0x1500), "rw"),
        ], {
            "a0": HUD_EVT, "a3": HUD_EVT, "d2": 0x13572468, "d3": 0x24681357, "a2": 0x369CF012,
            "sp": emu.INITIAL_SP, "pc": 0x60BB9377, "psw": 0x400,
        }, 0x60BB937E, limit=200000)
        assert res["fault"] is None and res["registers"]["pc"] == 0x60BB937E, f"hud_hook fault: {res}"
        assert res["registers"]["d0"] == 0x55, f"filter d0 not preserved: {res['registers']['d0']:#x}"
        assert (res["registers"]["d2"], res["registers"]["d3"], res["registers"]["a2"], res["registers"]["a3"], res["registers"]["sp"]) == (
            0x13572468, 0x24681357, 0x369CF012, HUD_EVT, emu.INITIAL_SP
        ), f"hud_hook reg/sp clobber: {res['registers']}"
        p_new = bytearray.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "pool2"))
        b_new = bytearray.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "hud_b"))
        # Strict P isolation: NEVER touch outside P+7360..7483!
        assert p_new[:7360] == pbuf[:7360], "HUD corrupted P before +7360!"
        assert p_new[7484:] == pbuf[7484:], "HUD corrupted P after +7483!"
        p_hud, b_hud = p_new, b_new
        lg = bytes.fromhex(next(m["hex"] for m in res["memory"] if m["name"] == "hud_log"))
        return struct.unpack_from("<12I", lg, 0), struct.unpack_from("<12I", lg, 72), struct.unpack_from("<8I", lg, 128)

    # 18a: Before LOOKS.BIN loads (hval=0) -> stock filter only, zero HUD work
    lg, _, _ = run_hud_tick(hval=0)
    assert lg[0] == 1 and lg[1] == 0 and lg[2] == 0 and lg[5] == 0 and lg[7] == 0
    # 18b: Non-0xf001 event -> stock filter only
    lg, _, _ = run_hud_tick(evt_code=0x9004)
    assert lg[0] == 1 and lg[1] == 0 and lg[2] == 0
    # 18c: First 0xf001 tick on Panel 10: 20 mm (fl2=40), f/5.0 (av=1194 -> N256=1280), focus=2500 mm (2.5 m)
    lg, ids, hdls = run_hud_tick(focus_mm=2500, fl2=40, av_q88=1194)
    assert lg[0] == 1 and lg[1] == 1 and lg[2] == 12 and lg[3] == 12 and lg[4] == 12
    assert lg[5] == 5 and lg[6] == 8 and lg[7] == 12 and lg[10] == 1
    assert list(ids) == [496, 497, 498, 499, 500, 501, 502, 503, 504, 505, 506, 507]
    # Verify bar's first handle was clear_handle (transparent 1x1) and final handle is in B+40/44
    assert lg[9] in (HUD_B_BUF + 40, HUD_B_BUF + 44)
    assert hdls[0] != lg[9] and 0x6115B020 <= hdls[0] < 0x6115B800 and hdls[4] == lg[9]
    # Decode rendered bar bitmap and compare ALL 340 x 12 = 4,080 pixels!
    rec_ptr = struct.unpack_from("<I", b_hud, lg[9] - HUD_B_BUF)[0]
    rec_off = rec_ptr - HUD_B_BUF
    _, bw, bh, _, _, rsize, bits_ptr = struct.unpack_from("<4H3I", b_hud, rec_off)
    assert (bw, bh) == (340, 12)
    w, h, grid = decode_rle03(bytes(b_hud[bits_ptr - HUD_B_BUF : bits_ptr - HUD_B_BUF + rsize]), rsize)
    # Reference DoF for fl2=40 (f=20 mm), N256=1280 (f/5.0), s=2500 mm
    hf = (40 * 40 * 4267) // 1280
    H = hf + 20
    near_mm = (2500 * hf) // (H + 2500 - 40)
    far_mm = (2500 * hf) // (H - 2500)
    exp_grid = ref_bar_pixels(ref_pos_of(2500), ref_pos_of(near_mm), ref_pos_of(far_mm))
    assert grid == exp_grid, "Rendered 340x12 RLE bitmap mismatch on 2.5m f/5.0!"

    # 18d: Unchanged tick -> zero render, zero SetHandle, zero SetVisible
    lg, _, _ = run_hud_tick(focus_mm=2500, fl2=40, av_q88=1194)
    assert lg[1] == 0 and lg[2] == 0 and lg[5] == 0 and lg[7] == 0

    # 18e: Infinity focus (0xFFFFFFFF, 17mm fl2=34, f/8.0 av=1536 -> N256=2048): near=H, far=INF_X=334
    lg, _, _ = run_hud_tick(focus_mm=0xFFFFFFFF, fl2=34, av_q88=1536)
    assert lg[2] == 0 and lg[5] == 1 and lg[7] == 0
    rec_ptr = struct.unpack_from("<I", b_hud, lg[9] - HUD_B_BUF)[0]
    _, _, _, _, _, rsize, bits_ptr = struct.unpack_from("<4H3I", b_hud, rec_ptr - HUD_B_BUF)
    _, _, grid_inf = decode_rle03(bytes(b_hud[bits_ptr - HUD_B_BUF : bits_ptr - HUD_B_BUF + rsize]), rsize)
    H_inf = (34 * 34 * 4267) // 2048 + 17
    assert grid_inf == ref_bar_pixels(334, ref_pos_of(H_inf), 334), "Infinity DoF bitmap mismatch!"

    # 18f: Manual lens (LensInfoGet == 0) -> hides all 12 widgets; reattach shows them again
    lg, _, _ = run_hud_tick(lens_ok=False)
    assert lg[7] == 12 and lg[10] == 0
    lg, _, _ = run_hud_tick(lens_ok=False)
    assert lg[7] == 0  # already hidden -> no redundant SetVisible
    lg, _, _ = run_hud_tick(lens_ok=True, focus_mm=1000, fl2=40, av_q88=1194)
    assert lg[5] == 1 and lg[7] == 12 and lg[10] == 1

    # 18g: INFO clean screen (IsVisible(child[83]) == 0) -> hides cleanly; back on -> restores cleanly
    lg, _, _ = run_hud_tick(isvis_ret=0, focus_mm=1000, fl2=40, av_q88=1194)
    assert lg[7] == 12 and lg[10] == 0
    lg, _, _ = run_hud_tick(isvis_ret=1, focus_mm=1000, fl2=40, av_q88=1194)
    assert lg[5] == 1 and lg[7] == 12 and lg[10] == 1

    # 18h: Panel 10 rebuild (new panel instance HUD_PAN2) -> recreates 12 widgets, ZERO extra malloc!
    lg, _, _ = run_hud_tick(panel_ptr=HUD_PAN2, getchild_ret=0, focus_mm=1000, fl2=40, av_q88=1194)
    assert lg[1] == 0 and lg[2] == 12 and lg[5] == 5 and lg[7] == 12 and lg[10] == 1

    print("[PASS] Test 18: Live-View Focus Distance Bar + DoF (340x12 RLE pixel-exact, x=96..445 clear of Highlight/Shadow, inf/manual-lens/INFO-hide/rebuild/boot safe) OK")

    print("\nALL 18 CADUCEUS PEN-F v0.6.1-dof VERIFICATION SUITES PASSED!")


if __name__ == "__main__":
    main()
