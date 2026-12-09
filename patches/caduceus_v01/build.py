#!/usr/bin/env python3
"""Build Caduceus PEN-F v0.3.1-alpha (build 3101) layered on top of PEN-F HSL (alpha-20261017).

Assembles patches/caduceus_v01/caduceus_v01.s, redirects all 14 WB getter call sites
in Sec 3 to wb_trampoline (Sec 2), verifies strict safety invariants (exact displaced bytes,
free FF tails, strict Sec 1..3 trampoline load-order, no forbidden opcodes/0xfb, zero runtime
writes to firmware image RAM), and emits .pkg.bin packages under generated/caduceus_v01/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "reference/oly_fw_analysis/tools"))
import oly_container  # type: ignore

BASE = 0x60021020

STOCK_PATH = ROOT / "stock_firmware/OLY_E_122_3101_0000_0000.BIN"
EXPECT_STOCK_SHA256 = "77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c"
EXPECT_RESTORE_SHA256 = "e13f9813d01d15441082ed907966aec54356d70ba0f75ae9b6c2b259ff01f26a"

HSL_PKG_PATH = ROOT / "generated/verify_penf_hsl/install/DCOLYMP/E1229999.BIN"
EXPECT_HSL_PKG_SHA256 = "4f9a36e6742728ded3d9b443915355f1d1eea0371e1da673f322de970994f717"

TOOLCHAIN_BIN = ROOT / "toolchains/mn10300/bin"
AS = TOOLCHAIN_BIN / "mn10300-elf-as"
LD = TOOLCHAIN_BIN / "mn10300-elf-ld"
OBJCOPY = TOOLCHAIN_BIN / "mn10300-elf-objcopy"
OBJDUMP = TOOLCHAIN_BIN / "mn10300-elf-objdump"
NM = TOOLCHAIN_BIN / "mn10300-elf-nm"

DEFAULT_OUT_DIR = ROOT / "generated/caduceus_v01"
NOWB_OUT_DIR = ROOT / "generated/caduceus_v01_nowb"
DIAG_OUT_DIR = ROOT / "generated/caduceus_v01_diag"

SECTION_RULES = [
    # (section_name, vma, max_end_exclusive, mode, expect_hex_or_None)
    (".sd_hook",        0x602ED5FB, 0x602ED600, "hook",      "cd09060004"),
    (".mix_hook",       0x604F4649, 0x604F464E, "hook",      "cdcffdb00c"),
    (".curve_hook",     0x604F609D, 0x604F60A2, "hook",      "cd7afaf01c"),
    (".split_hook",     0x604F62D7, 0x604F62DC, "hook",      "cda4fc7018"),
    (".wl_hook",        0x604C58A0, 0x604C58A7, "hook",      "a50cc605cc8f04"),
    (".csel_hook",      0x604FB880, 0x604FB887, "hook",      "a00cc905cc9400"),
    (".c11_jtbl",       0x606280AC, 0x606280B0, "hook_data", "a8a54e60"),
    (".wl_fast_jtbl",   0x60626B5C, 0x60626B60, "hook_data", "014c4c60"),
    (".exif_hook",      0x6054EDEF, 0x6054EDF6, "hook",      "ddff62b2ffc00c"),
    (".sdk_api_kill",   0x6097FB20, 0x6097FB24, "hook_data", "f6aa6f60"),
    (".key_hook",       0x60BB0824, 0x60BB082B, "hook",      "43049f009e0cad"),
    (".str_hook",       0x60BCB228, 0x60BCB23E, "hook",      "82cd160000001454fcdc6c886161f3801e56f388df80"),
    (".split_tramp",    0x601CAA08, 0x601CAA50, "ff_code",   None),
    (".curve_tramp",    0x601CAFB8, 0x601CB000, "ff_code",   None),
    (".wl_tramp",       0x60427C34, 0x60427C70, "ff_code",   None),
    (".wb_c11_tramp",   0x60427E78, 0x60427ED0, "ff_code",   None),
    (".sd_trampoline",  0x60427FB0, 0x60427FE4, "ff_code",   None),
    (".exif_tramp",     0x60427FE4, 0x60428000, "ff_code",   None),
    (".csel_tramp",     0x6069B26C, 0x6069B2B0, "ff_code",   None),
    (".mix_trampoline", 0x6069B7BC, 0x6069B800, "ff_code",   None),
    (".sec4_v04",       0x60987100, 0x609877BC, "dead_code", None),
    (".sec4_v04b",      0x609877E0, 0x60987C80, "dead_code", None),
    (".wb_stub",        0x610F1E58, 0x610F2000, "ff_code",   None),
    (".cad_code",       0x6115B020, 0x6115B800, "ff_code",   None),
]

# Exact upper loaded bounds from PEN-F 3101 section loader (0x600420c0)
LOADED_SEC_ENDS = {
    1: 0x601CB000,
    2: 0x60428000,
    3: 0x6069B800,
    4: 0x60A50000,
    5: 0x60FDC800,
    6: 0x610F2000,
    7: 0x61100000,
    8: 0x6115B800,
}

WB_TRAMP_VMA = 0x60427E78
STOCK_PROP_GET_VMA = 0x600750EE
SEC_BOUNDS = [
    (0, 0x60021020, 0x60142800),
    (1, 0x60142800, 0x6022A800),
    (2, 0x6022A800, 0x60432800),
    (3, 0x60432800, 0x606B4800),
    (4, 0x606B4800, 0x60A76000),
    (5, 0x60A76000, 0x61010000),
    (6, 0x61010000, 0x61100000),
    (7, 0x61100000, 0x61104000),
    (8, 0x61104000, 0x61481000),
]


def section_of(addr: int) -> int:
    for idx, lo, hi in SEC_BOUNDS:
        if lo <= addr < hi:
            return idx
    raise AssertionError(f"Address 0x{addr:08x} outside known sections!")
WB_SITES = [
    0x6054F1E6, 0x6054F200,
    0x6054F343, 0x6054F358,
    0x6054F3D5, 0x6054F3EB,
    0x6054F4C3, 0x6054F4DB,
    0x6054F52F, 0x6054F548,
    0x60557425, 0x6055743A,
    0x60567DD4, 0x60567DEC,
]

FORBIDDEN_MNEMONICS = re.compile(r"\b(mul|mulu|div|divu|setlb|udf\w*|udfu\w*|break)\b", re.IGNORECASE)
ABS_STORE_ADDR = re.compile(r"\(0x([0-9a-fA-F]+)\)\s*$")
ALLOWED_ABS_STORES = {0xA1C58406}  # boot-zeroed uncached .bss state handle (u16)


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def audit_code_section(name: str, vma: int, raw: bytes, asm_dir: Path) -> None:
    bin_path = asm_dir / f"{name.lstrip('.')}.bytes"
    res = subprocess.run(
        [
            str(OBJDUMP),
            "-D",
            "-b",
            "binary",
            "-m",
            "am33-2",
            f"--adjust-vma=0x{vma:08x}",
            str(bin_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    # Trim data tables at the tail of .wb_stub (which includes .cad_tables)
    code_end_off = len(raw)
    if name == ".wb_stub":
        marker = bytes.fromhex("88f26260")  # 0x6062f288 (first word of curve_rows)
        idx = raw.find(marker)
        assert idx != -1, "Missing curve_rows marker in .wb_stub"
        code_end_off = idx
    str_vma_limit = vma + code_end_off

    for line in res.stdout.splitlines():
        m = re.match(r"^\s*([0-9a-fA-F]+):\s+((?:[0-9a-fA-F]{2}\s)+)\s*(.*)$", line)
        if not m:
            continue
        addr = int(m.group(1), 16)
        if addr >= str_vma_limit:
            continue
        hex_bytes = m.group(2).split()
        insn = m.group(3).strip()
        assert hex_bytes[0].lower() != "fb", f"Forbidden 0xfb prefix in {name} @ 0x{addr:08x}: {line}"
        assert not FORBIDDEN_MNEMONICS.search(insn), f"Forbidden mnemonic in {name} @ 0x{addr:08x}: {insn}"
        if insn.startswith("mov") and "," in insn:
            rhs = insn.split(",")[-1].strip()
            sm = ABS_STORE_ADDR.search(rhs)
            if sm:
                target_addr = int(sm.group(1), 16)
                assert target_addr in ALLOWED_ABS_STORES, (
                    f"Forbidden abs store to 0x{target_addr:08x} in {name} @ 0x{addr:08x}: {insn}"
                )


def audit_elf_alignment(elf_path: Path) -> None:
    """Enforce natural alignment on data/table symbols (real MN103 faults on misaligned word reads)."""
    res = subprocess.run([str(NM), "-n", str(elf_path)], capture_output=True, text=True, check=True)
    syms: dict[str, int] = {}
    for line in res.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            syms[parts[2]] = int(parts[0], 16)
    for name, align in [("curve_rows", 4), ("bloom_w", 2), ("clarity_w", 2), ("bss_state_handle", 2)]:
        assert name in syms, f"Missing symbol {name} in ELF"
        assert syms[name] % align == 0, f"Misaligned symbol {name} @ 0x{syms[name]:08x} (need align {align})"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-wb", action="store_true", help="Leave all 14 WB_SITES untouched stock for conservative first boot")
    ap.add_argument("--diag", action="store_true", help="Assemble DIAG_MODE hardware probe writing C:\\PENFMOD\\DIAG.BIN")
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()

    if args.out_dir is not None:
        out_dir = args.out_dir
    elif args.diag:
        out_dir = DIAG_OUT_DIR
    elif args.no_wb:
        out_dir = NOWB_OUT_DIR
    else:
        out_dir = DEFAULT_OUT_DIR

    if not STOCK_PATH.exists():
        raise SystemExit(f"Missing stock firmware: {STOCK_PATH}")
    if not HSL_PKG_PATH.exists():
        raise SystemExit(f"Missing verified HSL package: {HSL_PKG_PATH}")

    stock_bytes = STOCK_PATH.read_bytes()
    assert sha256(stock_bytes) == EXPECT_STOCK_SHA256, "Stock SHA-256 mismatch"
    stock_blocks = oly_container.parse(stock_bytes)
    restore_pkg = oly_container.reconstruct(stock_blocks[:2])
    assert sha256(restore_pkg) == EXPECT_RESTORE_SHA256, "Stock restore SHA-256 mismatch"

    hsl_bytes = HSL_PKG_PATH.read_bytes()
    assert sha256(hsl_bytes) == EXPECT_HSL_PKG_SHA256, "HSL package SHA-256 mismatch"
    hsl_blocks = oly_container.parse(hsl_bytes)
    assert len(hsl_blocks) == 2 and hsl_blocks[0].kind == 0x100 and hsl_blocks[1].kind == 0x101

    out_dir.mkdir(parents=True, exist_ok=True)
    asm_dir = out_dir / "assembly"
    asm_dir.mkdir(parents=True, exist_ok=True)

    obj_path = asm_dir / "caduceus_v01.o"
    elf_path = asm_dir / "caduceus_v01.elf"
    as_cmd = [str(AS)]
    if args.diag:
        as_cmd.extend(["--defsym", "DIAG_MODE=1"])
    as_cmd.extend(["-o", str(obj_path), str(HERE / "caduceus_v01.s")])
    subprocess.run(as_cmd, check=True)
    subprocess.run([str(LD), "--no-relax", "-T", str(HERE / "layout.ld"), "-o", str(elf_path), str(obj_path)], check=True)
    audit_elf_alignment(elf_path)

    main_buf = bytearray(hsl_blocks[0].payload)
    orig_hsl_main = bytes(main_buf)
    stock_main = stock_blocks[0].payload

    sections_meta = {}
    total_section_bytes = 0

    diag_max_overrides = {
        ".wb_stub": 0x610F2040,
        ".cad_code": 0x6115C000,
    }
    for name, vma, max_end, mode, expect_hex in SECTION_RULES:
        if args.diag and name in diag_max_overrides:
            max_end = diag_max_overrides[name]
        out_bin = asm_dir / f"{name.lstrip('.')}.bytes"
        subprocess.run([str(OBJCOPY), "-O", "binary", f"--only-section={name}", str(elf_path), str(out_bin)], check=True)
        sec_bytes = out_bin.read_bytes()
        size = len(sec_bytes)
        assert size > 0, f"Empty section {name}"
        end_vma = vma + size
        assert end_vma <= max_end, f"Section {name} overflows bound: 0x{end_vma:08x} > 0x{max_end:08x}"
        if not args.diag:
            sec_idx = section_of(vma)
            assert end_vma <= LOADED_SEC_ENDS[sec_idx], (
                f"Section {name} (Sec {sec_idx}) overflows hardware loaded end: "
                f"0x{end_vma:08x} > 0x{LOADED_SEC_ENDS[sec_idx]:08x}"
            )

        off = vma - BASE
        assert 0 <= off and off + size <= len(main_buf)
        cur_hsl = bytes(main_buf[off : off + size])
        cur_stock = stock_main[off : off + size]

        if mode in ("hook", "hook_data"):
            assert expect_hex is not None
            exp = bytes.fromhex(expect_hex)
            assert size == len(exp), f"Hook {name} size {size} != expected {len(exp)}"
            assert cur_hsl == exp, f"HSL main bytes mismatch at {name} (0x{vma:08x}): got {cur_hsl.hex()}, expect {exp.hex()}"
            assert cur_stock == exp, f"Stock main bytes mismatch at {name} (0x{vma:08x})"
        elif mode == "dead_code":
            # Dead Sec-4 sdk-api table region: verify intact 16-B stock guards before/after
            assert orig_hsl_main[off - 16 : off] == stock_main[off - 16 : off], f"Pre-guard modified before {name}"
            assert orig_hsl_main[off + size : off + size + 16] == stock_main[off + size : off + size + 16], f"Post-guard modified after {name}"
        else:
            assert all(b == 0xFF for b in cur_hsl), f"Target region {name} (0x{vma:08x}..0x{end_vma:08x}) is NOT free 0xFF in HSL main!"
            assert all(b == 0xFF for b in cur_stock), f"Target region {name} is NOT free 0xFF in stock main!"

        if mode in ("hook", "ff_code", "dead_code"):
            audit_code_section(name, vma, sec_bytes, asm_dir)

        main_buf[off : off + size] = sec_bytes
        total_section_bytes += size
        sections_meta[name] = {
            "vma": f"0x{vma:08x}",
            "end": f"0x{end_vma:08x}",
            "max_end": f"0x{max_end:08x}",
            "bytes": size,
            "sha256": sha256(sec_bytes),
        }

    # Verify (or patch) all 14 WB getter call sites
    wb_sites_patched = 0
    for site in WB_SITES:
        off = site - BASE
        cur = bytes(main_buf[off : off + 7])
        exp_rel = (STOCK_PROP_GET_VMA - site) & 0xFFFFFFFF
        exp_bytes = b"\xdd" + struct.pack("<I", exp_rel) + b"\xc0\x0c"
        assert cur == exp_bytes, f"WB site 0x{site:08x} mismatch: {cur.hex()} != {exp_bytes.hex()}"
        assert stock_main[off : off + 7] == exp_bytes, f"Stock WB site 0x{site:08x} mismatch"
        if not args.no_wb:
            new_rel = (WB_TRAMP_VMA - site) & 0xFFFFFFFF
            assert section_of(WB_TRAMP_VMA) <= section_of(site), f"WB trampoline section order violated at 0x{site:08x}"
            main_buf[off + 1 : off + 5] = struct.pack("<I", new_rel)
            wb_sites_patched += 1

    patched_main = bytes(main_buf)
    if args.no_wb:
        for site in WB_SITES:
            off = site - BASE
            assert patched_main[off : off + 7] == stock_main[off : off + 7], f"--no-wb modified WB site 0x{site:08x}"
    # Exhaustive Sec 4/5 containment + section-order + branch-target audit
    allowed_ranges = [(vma, vma + sections_meta[name]["bytes"]) for name, vma, _, _, _ in SECTION_RULES]
    for off in range(0x606B4800 - BASE, 0x61010000 - BASE):
        if patched_main[off] != orig_hsl_main[off]:
            addr = BASE + off
            assert any(lo <= addr < hi for lo, hi in allowed_ranges), (
                f"Unexpected modification inside Sec 4/5 at 0x{addr:08x}"
            )
    hook_target_pairs = [
        (".sd_hook",     0x602ED5FB, 0x60427FB0),
        (".mix_hook",    0x604F4649, 0x6069B7BC),
        (".curve_hook",  0x604F609D, 0x601CAFB8),
        (".split_hook",  0x604F62D7, 0x601CAA08),
        (".wl_hook",     0x604C58A0, 0x60427C34),
        (".wl_fast_jtbl",0x60626B5C, struct.unpack_from("<I", patched_main, 0x60626B5C - BASE)[0]),
        (".csel_hook",   0x604FB880, 0x6069B26C),
        (".c11_jtbl",    0x606280AC, struct.unpack_from("<I", patched_main, 0x606280AC - BASE)[0]),
        (".exif_hook",   0x6054EDEF, 0x60427FE4),
        (".key_hook",    0x60BB0824, 0x60987100),
        (".str_hook",    0x60BCB228, 0x60987100),
    ]
    for hname, haddr, taddr in hook_target_pairs:
        assert section_of(taddr) <= section_of(haddr), (
            f"Section-order violation: {hname} (Sec {section_of(haddr)}) -> 0x{taddr:08x} (Sec {section_of(taddr)})"
        )
    # Verify zero rel16/rel32 branches from outside land inside Sec-4 caves or mid-hook bodies
    for bad_lo, bad_hi, label in [
        (0x609870F0, 0x609877CC, "sec4_v04+guards"),
        (0x609877D0, 0x60987C90, "sec4_v04b+guards"),
        (0x60BB0825, 0x60BB082B, "key_hook body"),
        (0x60BCB229, 0x60BCB23E, "str_hook body"),
    ]:
        for i in range(0, len(orig_hsl_main) - 6):
            op = orig_hsl_main[i]
            pc = BASE + i
            if op in (0xCC, 0xCD):
                t = pc + struct.unpack_from("<h", orig_hsl_main, i + 1)[0]
                assert not (bad_lo <= t < bad_hi), f"Stock branch at 0x{pc:08x} lands in {label} (0x{t:08x})"
            elif op in (0xDC, 0xDD):
                t = pc + struct.unpack_from("<i", orig_hsl_main, i + 1)[0]
                assert not (bad_lo <= t < bad_hi), f"Stock branch at 0x{pc:08x} lands in {label} (0x{t:08x})"
    changed_vs_hsl = sum(1 for a, b in zip(orig_hsl_main, patched_main) if a != b)
    changed_vs_stock = sum(1 for a, b in zip(stock_main, patched_main) if a != b)

    decoded_main_path = out_dir / "patched_main.decoded.bin"
    decoded_main_path.write_bytes(patched_main)

    patched_main_blk = oly_container.replace_payload(hsl_blocks[0], patched_main)
    pkg_main_osd = oly_container.reconstruct([patched_main_blk, hsl_blocks[1]])
    pkg_main_only = oly_container.reconstruct([patched_main_blk])

    for label, pkg, expect_blocks in [
        ("main_osd", pkg_main_osd, [patched_main, hsl_blocks[1].payload]),
        ("main_only", pkg_main_only, [patched_main]),
    ]:
        parsed = oly_container.parse(pkg)
        assert len(parsed) == len(expect_blocks)
        for blk, exp_payload, stock_blk in zip(parsed, expect_blocks, stock_blocks):
            assert blk.payload == exp_payload, f"{label} round-trip payload mismatch"
            assert blk.header == stock_blk.header, f"{label} header changed"
            assert blk.trailer[:28] == stock_blk.trailer[:28], f"{label} trailer metadata changed"
            csum = (oly_container.sum32(blk.header) + oly_container.sum32(blk.payload) + oly_container.sum32(blk.trailer)) & 0xFFFFFFFF
            assert csum == 0, f"{label} checksum invalid"

    if args.diag:
        prefix = "caduceus_penf_v01_nowb_diag" if args.no_wb else "caduceus_penf_v01_diag"
        ver_str = "v0.4-diag-nowb" if args.no_wb else "v0.4-diag"
    else:
        prefix = "caduceus_penf_v01_nowb" if args.no_wb else "caduceus_penf_v01"
        ver_str = "v0.4-safe-nowb" if args.no_wb else "v0.4-alpha"
    p_main_osd = out_dir / f"{prefix}_main_osd.pkg.bin"
    p_main_only = out_dir / f"{prefix}_main_only.pkg.bin"
    p_restore = out_dir / "restore_stock_main_osd.pkg.bin"
    p_main_osd.write_bytes(pkg_main_osd)
    p_main_only.write_bytes(pkg_main_only)
    p_restore.write_bytes(restore_pkg)

    summary = {
        "target": "Olympus PEN-F 3.1 build 3101",
        "base": "oly_fw_analysis alpha-20261017 (HSL)",
        "version": ver_str,
        "stock_sha256": EXPECT_STOCK_SHA256,
        "hsl_pkg_sha256": EXPECT_HSL_PKG_SHA256,
        "patched_main_sha256": sha256(patched_main),
        "changed_bytes_vs_hsl": changed_vs_hsl,
        "changed_bytes_vs_stock": changed_vs_stock,
        "total_section_bytes": total_section_bytes,
        "wb_sites_patched": wb_sites_patched,
        "sections": sections_meta,
        "packages": {
            p_main_osd.name: {"bytes": len(pkg_main_osd), "sha256": sha256(pkg_main_osd)},
            p_main_only.name: {"bytes": len(pkg_main_only), "sha256": sha256(pkg_main_only)},
            p_restore.name: {"bytes": len(restore_pkg), "sha256": sha256(restore_pkg)},
        },
    }
    (out_dir / "build.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
