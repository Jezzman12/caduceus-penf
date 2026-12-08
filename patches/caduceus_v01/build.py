#!/usr/bin/env python3
"""Build Caduceus PEN-F v0.1 (build 3101) layered on top of PEN-F HSL (alpha-20261017).

Assembles patches/caduceus_v01/caduceus_v01.s, verifies strict safety invariants
(expect bytes, free FF space, no forbidden opcodes/0xfb, no cached stores),
and emits .pkg.bin packages + restore_stock_main_osd.pkg.bin under generated/caduceus_v01/.
"""
from __future__ import annotations

import hashlib
import json
import re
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

OUT_DIR = ROOT / "generated/caduceus_v01"

SECTION_RULES = [
    # (section_name, vma, max_end_exclusive, mode, expect_hex_or_None)
    (".sd_hook",        0x602ED5FB, 0x602ED600, "hook", "cd09060004"),
    (".mix_hook",       0x604F4649, 0x604F464E, "hook", "cdcffdb00c"),
    (".sd_trampoline",  0x60427FB0, 0x60428000, "ff_code", None),
    (".mix_trampoline", 0x6069B7BC, 0x6069B800, "ff_code", None),
    (".cad_code",       0x6115B020, 0x6115B800, "ff_code", None),
]

FORBIDDEN_MNEMONICS = re.compile(r"\b(mul|mulu|div|divu|setlb|udf\w*|udfu\w*|break)\b", re.IGNORECASE)
ABS_STORE_ADDR = re.compile(r"\(0x([0-9a-fA-F]+)\)\s*$")
ALLOWED_ABS_STORES = {0xA1C58406}  # boot-zeroed uncached .bss state handle (u16)


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def audit_code_section(name: str, vma: int, raw: bytes, asm_dir: Path) -> None:
    # Disassemble raw bytes at exact VMA and inspect every instruction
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
    # Note: .cad_code ends with ASCII strings ("C:\PENFMOD\LOOKS.BIN", "r")
    # Locate str_looks_path / str_mode_r tail inside .cad_code so we only check instructions up to strings
    code_end_off = len(raw)
    if name == ".cad_code":
        idx = raw.find(b"C:\\PENFMOD\\LOOKS.BIN\x00")
        assert idx != -1, "Missing str_looks_path in .cad_code"
        # Trim back past any .balign 4 zero padding right before the string
        code_end_off = idx
        while code_end_off > 0 and raw[code_end_off - 1] == 0:
            # Check if previous instruction ended cleanly; keep simple by inspecting disasm lines below str_vma
            break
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
        assert "fb" not in [hb.lower() for hb in hex_bytes], f"Forbidden 0xfb prefix in {name} @ 0x{addr:08x}: {line}"
        assert not FORBIDDEN_MNEMONICS.search(insn), f"Forbidden mnemonic in {name} @ 0x{addr:08x}: {insn}"
        # Strict store audit: forbid ANY absolute store except allowlisted .bss handle (0xa1c58406)
        if insn.startswith("mov") and "," in insn:
            rhs = insn.split(",")[-1].strip()
            sm = ABS_STORE_ADDR.search(rhs)
            if sm:
                target_addr = int(sm.group(1), 16)
                assert target_addr in ALLOWED_ABS_STORES, (
                    f"Forbidden abs store to 0x{target_addr:08x} in {name} @ 0x{addr:08x}: {insn}"
                )


def main() -> None:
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

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    asm_dir = OUT_DIR / "assembly"
    asm_dir.mkdir(parents=True, exist_ok=True)

    obj_path = asm_dir / "caduceus_v01.o"
    elf_path = asm_dir / "caduceus_v01.elf"
    subprocess.run([str(AS), "-o", str(obj_path), str(HERE / "caduceus_v01.s")], check=True)
    subprocess.run([str(LD), "--no-relax", "-T", str(HERE / "layout.ld"), "-o", str(elf_path), str(obj_path)], check=True)

    main_buf = bytearray(hsl_blocks[0].payload)
    orig_hsl_main = bytes(main_buf)
    stock_main = stock_blocks[0].payload

    sections_meta = {}
    total_section_bytes = 0

    for name, vma, max_end, mode, expect_hex in SECTION_RULES:
        out_bin = asm_dir / f"{name.lstrip('.')}.bytes"
        subprocess.run([str(OBJCOPY), "-O", "binary", f"--only-section={name}", str(elf_path), str(out_bin)], check=True)
        sec_bytes = out_bin.read_bytes()
        size = len(sec_bytes)
        assert size > 0, f"Empty section {name}"
        end_vma = vma + size
        assert end_vma <= max_end, f"Section {name} overflows bound: 0x{end_vma:08x} > 0x{max_end:08x}"

        off = vma - BASE
        assert 0 <= off and off + size <= len(main_buf)
        cur_hsl = bytes(main_buf[off : off + size])
        cur_stock = stock_main[off : off + size]

        if mode == "hook":
            assert expect_hex is not None
            exp = bytes.fromhex(expect_hex)
            assert size == len(exp), f"Hook {name} size {size} != expected {len(exp)}"
            assert cur_hsl == exp, f"HSL main bytes mismatch at {name} (0x{vma:08x}): got {cur_hsl.hex()}, expect {exp.hex()}"
            assert cur_stock == exp, f"Stock main bytes mismatch at {name} (0x{vma:08x})"
        else:
            assert all(b == 0xFF for b in cur_hsl), f"Target region {name} (0x{vma:08x}..0x{end_vma:08x}) is NOT free 0xFF in HSL main!"
            assert all(b == 0xFF for b in cur_stock), f"Target region {name} is NOT free 0xFF in stock main!"

        if mode in ("hook", "ff_code"):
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

    patched_main = bytes(main_buf)
    changed_vs_hsl = sum(1 for a, b in zip(orig_hsl_main, patched_main) if a != b)
    changed_vs_stock = sum(1 for a, b in zip(stock_main, patched_main) if a != b)

    # Write decoded patched main for MN103 emulator
    decoded_main_path = OUT_DIR / "patched_main.decoded.bin"
    decoded_main_path.write_bytes(patched_main)

    # Seal packages
    patched_main_blk = oly_container.replace_payload(hsl_blocks[0], patched_main)
    pkg_main_osd = oly_container.reconstruct([patched_main_blk, hsl_blocks[1]])
    pkg_main_only = oly_container.reconstruct([patched_main_blk])

    # Strict container round-trip checks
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

    p_main_osd = OUT_DIR / "caduceus_penf_v01_main_osd.pkg.bin"
    p_main_only = OUT_DIR / "caduceus_penf_v01_main_only.pkg.bin"
    p_restore = OUT_DIR / "restore_stock_main_osd.pkg.bin"
    p_main_osd.write_bytes(pkg_main_osd)
    p_main_only.write_bytes(pkg_main_only)
    p_restore.write_bytes(restore_pkg)

    summary = {
        "target": "Olympus PEN-F 3.1 build 3101",
        "base": "oly_fw_analysis alpha-20261017 (HSL)",
        "stock_sha256": EXPECT_STOCK_SHA256,
        "hsl_pkg_sha256": EXPECT_HSL_PKG_SHA256,
        "patched_main_sha256": sha256(patched_main),
        "changed_bytes_vs_hsl": changed_vs_hsl,
        "changed_bytes_vs_stock": changed_vs_stock,
        "total_section_bytes": total_section_bytes,
        "sections": sections_meta,
        "packages": {
            p_main_osd.name: {"bytes": len(pkg_main_osd), "sha256": sha256(pkg_main_osd)},
            p_main_only.name: {"bytes": len(pkg_main_only), "sha256": sha256(pkg_main_only)},
            p_restore.name: {"bytes": len(restore_pkg), "sha256": sha256(restore_pkg)},
        },
    }
    (OUT_DIR / "build.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
