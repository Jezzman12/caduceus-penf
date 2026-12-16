#!/usr/bin/env python3
"""Caduceus user-side builder for Olympus PEN-F (firmware 3.1 / build 3101).

Zero external dependencies (Python 3.10+ standard library only).
No OM Digital Solutions / Olympus firmware binaries are distributed in this repo.
This script downloads the official PEN-F 3.1 firmware from OM's server (or uses
a local copy), verifies its SHA-256, applies the sparse XOR patch, verifies
every output checksum, and optionally copies the update files to your SD card.

Usage:
  python3 caduceus.py                           # interactive (used by double-click launchers)
  python3 caduceus.py build [--out DIR] [--stock FILE]
  python3 caduceus.py verify DIR
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import ssl
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_RELEASE = "v0.6.1-dof"
RELEASES_DIR = ROOT / "releases"
STOCK_DIR = ROOT / "stock_firmware"
STOCK_NAME = "OLY_E_122_3101_0000_0000.BIN"
STOCK_SIZE = 87031808
STOCK_SHA256 = "77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c"
CATALOG_URL = "https://fw01.om-digitalsolutions.net/ww_inform/fcache.do"
CARD_NAME = "E1229999.BIN"
XPATCH_MAGIC = b"CPFP01\x00\x00"

CA_BUNDLES = (
    "/etc/ssl/cert.pem",
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/tls/certs/ca-bundle.crt",
)


class Refuse(Exception):
    pass


def sha256_bytes(data: bytes | bytearray | memoryview) -> str:
    h = hashlib.sha256()
    h.update(data)
    return h.hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- OM official download
def _ssl_contexts():
    yield ssl.create_default_context()
    for f in CA_BUNDLES:
        if os.path.isfile(f):
            try:
                yield ssl.create_default_context(cafile=f)
            except (ssl.SSLError, OSError):
                pass
    try:
        import certifi  # type: ignore
        yield ssl.create_default_context(cafile=certifi.where())
    except Exception:
        pass


def _is_cert_error(e: BaseException) -> bool:
    r = getattr(e, "reason", e)
    return isinstance(r, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(e)


_WORKING_CTX = None


def _urlopen(req: urllib.request.Request, timeout: int):
    global _WORKING_CTX
    if _WORKING_CTX is not None:
        return urllib.request.urlopen(req, timeout=timeout, context=_WORKING_CTX)
    last = None
    for ctx in _ssl_contexts():
        try:
            resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
            _WORKING_CTX = ctx
            return resp
        except OSError as e:
            if not _is_cert_error(e):
                raise
            last = e
    raise last  # type: ignore


def _curl_exe() -> str | None:
    exe = shutil.which("curl")
    if exe is None and os.name == "nt":
        p = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
        exe = str(p) if p.is_file() else None
    return exe


def _curl_get(url: str, data: bytes | None = None, headers: tuple[tuple[str, str], ...] = (), out: Path | None = None):
    exe = _curl_exe()
    if not exe:
        raise Refuse("curl not found on this computer")
    cmd = [exe, "-sS", "-f", "-L", "--retry", "3", "--connect-timeout", "30"]
    if out is None:
        cmd += ["-m", "60"]
    for k, v in headers:
        cmd += ["-H", f"{k}: {v}"]
    if data is not None:
        cmd += ["--data-binary", "@-"]
    if out is not None:
        cmd += ["-o", str(out), "--progress-bar"]
    cmd.append(url)
    env = {k: v for k, v in os.environ.items() if k not in ("SSL_CERT_FILE", "SSL_CERT_DIR", "CURL_CA_BUNDLE")}
    r = subprocess.run(cmd, input=data, env=env, stdout=None if out is not None else subprocess.PIPE,
                       stderr=subprocess.PIPE if out is None else None)
    if r.returncode:
        err = r.stderr.decode(errors="replace").strip() if r.stderr else f"exit {r.returncode}"
        raise OSError(f"curl failed: {err}")
    return None if out is not None else r.stdout


def _catalog_xml() -> bytes:
    t = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    return (
        "<?xml version='1.0' encoding='utf-8'?><firmware_demand><revision>0001</revision>"
        "<mac_address>00-00-00-00-00-00</mac_address><time>" + t + "</time><language>ENU</language>"
        "<application>FWUT</application><type>0000</type><version>00005000</version><os>WIN</os>"
        "<country_code>0001</country_code><hardwares><firmup_mode>0</firmup_mode><hardware_info>"
        "<hard_code>OLYE122000000000</hard_code><firmware_version>00001000</firmware_version>"
        "<serial_no>000000000</serial_no></hardware_info></hardwares></firmware_demand>"
    ).encode("utf-8")


def _parse_catalog_url(xml_body: bytes) -> str:
    root = ET.fromstring(xml_body)
    info = root.find(".//firmware_info")
    if info is None or info.findtext("model_id") != "1220" or info.findtext("file_name") != STOCK_NAME:
        said = (root.findtext(".//error_message") or "").strip()
        raise Refuse(
            "OM server did not offer Olympus PEN-F firmware 3.1"
            + (f" ({said})" if said else "")
            + ". Try again in a moment, or pass --stock FILE."
        )
    url = info.findtext("url")
    if not url:
        raise Refuse("OM catalog response missing firmware URL")
    return url


def download_stock() -> bytes:
    print("Downloading official Olympus PEN-F 3.1 firmware from OM Digital Solutions ...")
    hdrs = {"User-Agent": "Olympus", "Content-Type": "text/xml; Charset=UTF-8"}
    try:
        try:
            with _urlopen(urllib.request.Request(CATALOG_URL, _catalog_xml(), hdrs), 60) as r:
                url = _parse_catalog_url(r.read())
            print(f"Fetching {STOCK_NAME} from {url.split('/')[2]} ...")
            buf = bytearray()
            with _urlopen(urllib.request.Request(url, headers={"User-Agent": "Olympus"}), 120) as r:
                while chunk := r.read(1 << 20):
                    buf += chunk
                    print(f"\r  {len(buf) >> 20} / {STOCK_SIZE >> 20} MiB", end="", flush=True)
            print()
            return bytes(buf)
        except OSError as e:
            if not _is_cert_error(e) or not _curl_exe():
                raise
            print("Python SSL certificates missing; using system curl ...")
            chdrs = (("User-Agent", "Olympus"), ("Content-Type", "text/xml; Charset=UTF-8"))
            url = _parse_catalog_url(_curl_get(CATALOG_URL, _catalog_xml(), chdrs))
            print(f"Fetching {STOCK_NAME} from {url.split('/')[2]} ...")
            with tempfile.TemporaryDirectory() as d:
                tmp = Path(d) / STOCK_NAME
                _curl_get(url, headers=(("User-Agent", "Olympus"),), out=tmp)
                return tmp.read_bytes()
    except Refuse:
        raise
    except Exception as e:
        hint = ""
        if _is_cert_error(e) and sys.platform == "darwin":
            hint = '\nTip: Run "Install Certificates.command" in Applications > Python 3.x and try again.'
        raise Refuse(f"Download failed: {e}{hint}\nOr place {STOCK_NAME} in stock_firmware/ and run again.")


def get_stock(stock_arg: Path | None) -> bytes:
    if stock_arg is not None:
        if not stock_arg.is_file():
            raise Refuse(f"Stock firmware file not found: {stock_arg}")
        data = stock_arg.read_bytes()
    else:
        cached = STOCK_DIR / STOCK_NAME
        if cached.is_file() and cached.stat().st_size == STOCK_SIZE and sha256_file(cached) == STOCK_SHA256:
            print(f"Using cached stock firmware: {cached}")
            data = cached.read_bytes()
        else:
            data = download_stock()
            if len(data) == STOCK_SIZE and sha256_bytes(data) == STOCK_SHA256:
                STOCK_DIR.mkdir(parents=True, exist_ok=True)
                cached.write_bytes(data)

    actual = sha256_bytes(data)
    if len(data) != STOCK_SIZE or actual != STOCK_SHA256:
        raise Refuse(
            "Stock firmware mismatch! Expected Olympus PEN-F 3.1 (build 3101):\n"
            f"  Expected size:   {STOCK_SIZE:,} bytes\n"
            f"  Actual size:     {len(data):,} bytes\n"
            f"  Expected SHA256: {STOCK_SHA256}\n"
            f"  Actual SHA256:   {actual}"
        )
    print(f"  [OK] Stock PEN-F 3.1 verified ({len(data):,} B, SHA-256 {actual[:16]}...)")
    return data


# ---------------------------------------------------------------- sparse XOR patch
def parse_xpatch(raw: bytes) -> tuple[dict, bytes]:
    if len(raw) < 12 or raw[:8] != XPATCH_MAGIC:
        raise Refuse("Invalid .xpatch file (bad magic)")
    meta_len = struct.unpack_from("<I", raw, 8)[0]
    if 12 + meta_len > len(raw):
        raise Refuse("Truncated .xpatch metadata")
    meta = json.loads(raw[12 : 12 + meta_len].decode("utf-8"))
    runs = zlib.decompress(raw[12 + meta_len :])
    return meta, runs


def apply_xor_runs(buf: bytearray, runs: bytes) -> None:
    pos, end, limit = 0, len(runs), len(buf)
    while pos < end:
        if pos + 8 > end:
            raise Refuse("Corrupt patch stream (truncated run header)")
        off, length = struct.unpack_from("<II", runs, pos)
        pos += 8
        if pos + length > end or off + length > limit:
            raise Refuse(f"Corrupt patch run at 0x{off:x} (len {length})")
        chunk = runs[pos : pos + length]
        pos += length
        for i in range(length):
            buf[off + i] ^= chunk[i]


def write_verified(path: Path, data: bytes | bytearray, expect_sha: str) -> None:
    actual = sha256_bytes(data)
    if actual != expect_sha:
        raise Refuse(f"SHA-256 check FAILED for {path.name}:\n  expected: {expect_sha}\n  actual:   {actual}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"  [OK] {path} ({len(data):,} B, SHA-256 {actual[:16]}...)")


def build_release(release: str, out_dir: Path, stock_arg: Path | None) -> Path:
    rel_dir = RELEASES_DIR / release
    patch_files = sorted(rel_dir.glob("*.xpatch"))
    if not patch_files:
        raise Refuse(f"No .xpatch found in {rel_dir}")
    patch_path = patch_files[0]
    meta, runs = parse_xpatch(patch_path.read_bytes())

    print(f"\nBuilding {meta['name']} ({meta['target']})")
    stock = get_stock(stock_arg)

    main_len = meta["main_only_size"]
    restore_buf = stock[:main_len]
    patched_buf = bytearray(restore_buf)
    apply_xor_runs(patched_buf, runs)

    out = out_dir.resolve()
    print(f"\nWriting verified update files to {out}:")
    write_verified(out / "DCOLYMP" / CARD_NAME, patched_buf, meta["patched_sha256"])
    write_verified(out / "restore" / CARD_NAME, restore_buf, meta["restore_sha256"])

    looks_src = rel_dir / "card" / "PENFMOD" / "LOOKS.BIN"
    if looks_src.is_file():
        looks_data = looks_src.read_bytes()
        write_verified(out / "PENFMOD" / "LOOKS.BIN", looks_data, meta["looks_sha256"])

    print("\nAll SHA-256 checksums matched!")
    return out


def verify_dir(target: Path, release: str) -> None:
    rel_dir = RELEASES_DIR / release
    patch_path = sorted(rel_dir.glob("*.xpatch"))[0]
    meta, _ = parse_xpatch(patch_path.read_bytes())
    checks = [
        (target / "DCOLYMP" / CARD_NAME, meta["patched_sha256"]),
        (target / "restore" / CARD_NAME, meta["restore_sha256"]),
        (target / "PENFMOD" / "LOOKS.BIN", meta["looks_sha256"]),
    ]
    for p, want in checks:
        if not p.is_file():
            raise Refuse(f"Missing file: {p}")
        got = sha256_file(p)
        if got != want:
            raise Refuse(f"Mismatch on {p}: {got} != {want}")
        print(f"  [OK] {p} (SHA-256 {got[:16]}...)")
    print("Verification passed!")


# ---------------------------------------------------------------- optional SD card copy
def find_sd_cards() -> list[Path]:
    found: list[Path] = []
    if sys.platform == "darwin":
        vols = Path("/Volumes")
        if vols.is_dir():
            for p in sorted(vols.iterdir()):
                if p.is_dir() and not p.is_symlink() and p.name not in ("Macintosh HD", "Recovery", "Preboot", "VM"):
                    if (p / "DCIM").is_dir() or (p / "PENFMOD").is_dir() or (p / "DCOLYMP").is_dir():
                        found.append(p)
    elif os.name == "nt":
        import ctypes
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if bitmask & (1 << i):
                drv = Path(f"{chr(65 + i)}:\\")
                if ctypes.windll.kernel32.GetDriveTypeW(str(drv)) == 2:  # DRIVE_REMOVABLE
                    found.append(drv)
    else:
        for base in (Path("/media"), Path("/run/media")):
            if base.is_dir():
                for sub in base.rglob("DCIM"):
                    if sub.is_dir():
                        found.append(sub.parent)
    return found


def offer_copy_to_sd(out_dir: Path) -> None:
    if not (sys.stdin and sys.stdin.isatty()):
        return
    cards = find_sd_cards()
    if not cards:
        print(
            "\nNext steps:\n"
            f"  1. Copy DCOLYMP/ and PENFMOD/ from:\n       {out_dir}\n"
            "     to the root of your camera SD card (next to DCIM/).\n"
            f"  2. Keep {out_dir / 'restore'} safe on your computer (to restore stock 3.1).\n"
            "  3. Safely eject the SD card, insert into PEN-F, hold OK + Power ON.\n"
            "  4. Wait until the steady LED starts blinking (~2 Hz), switch OFF, and delete DCOLYMP/E1229999.BIN."
        )
        return

    print("\nDetected camera SD card(s):")
    for idx, c in enumerate(cards, 1):
        print(f"  [{idx}] {c}")
    print("  [0] Skip (I will copy manually)")
    try:
        choice = input("Copy DCOLYMP/ and PENFMOD/ to SD card now? [0]: ").strip()
    except (EOFError, KeyboardInterrupt):
        return
    if not choice or choice == "0":
        return
    try:
        card = cards[int(choice) - 1]
    except (ValueError, IndexError):
        print("Invalid selection; skipping copy.")
        return

    dst_dc = card / "DCOLYMP"
    dst_pm = card / "PENFMOD"
    dst_dc.mkdir(parents=True, exist_ok=True)
    dst_pm.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out_dir / "DCOLYMP" / CARD_NAME, dst_dc / CARD_NAME)
    if (out_dir / "PENFMOD" / "LOOKS.BIN").is_file():
        shutil.copy2(out_dir / "PENFMOD" / "LOOKS.BIN", dst_pm / "LOOKS.BIN")
    if sys.platform == "darwin" and shutil.which("dot_clean"):
        subprocess.run(["dot_clean", "-m", str(card)], check=False)
    print(f"  [OK] Copied to {card}")
    print(
        "\nNow safely eject the SD card, insert into PEN-F (battery 100% charged),\n"
        "hold OK + Power ON, wait until the steady LED blinks (~2 Hz), Power OFF,\n"
        "and delete DCOLYMP/E1229999.BIN from the card."
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Caduceus PEN-F firmware builder (no compiler required).")
    sub = ap.add_subparsers(dest="cmd")

    b = sub.add_parser("build", help="Build verified SD card update files")
    b.add_argument("--release", default=DEFAULT_RELEASE, help=f"Release version (default: {DEFAULT_RELEASE})")
    b.add_argument("--out", type=Path, default=None, help="Output folder")
    b.add_argument("--stock", type=Path, default=None, help=f"Local path to {STOCK_NAME}")

    v = sub.add_parser("verify", help="Verify an output folder against release SHA-256")
    v.add_argument("dir", type=Path)
    v.add_argument("--release", default=DEFAULT_RELEASE)

    args = ap.parse_args()
    try:
        if args.cmd == "verify":
            verify_dir(args.dir, args.release)
        elif args.cmd == "build":
            out = args.out or (ROOT / f"caduceus_{args.release}")
            build_release(args.release, out, args.stock)
        else:
            out = ROOT / f"caduceus_{DEFAULT_RELEASE}"
            build_release(DEFAULT_RELEASE, out, None)
            offer_copy_to_sd(out)
    except Refuse as e:
        sys.exit(f"\nError: {e}")


if __name__ == "__main__":
    main()
