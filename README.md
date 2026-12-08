# Caduceus for Olympus PEN-F

**Based on [Caduceus for the Olympus PEN E-P7](https://github.com/cakelesscoder/caduceus-ep7) by cakelesscoder**, and built on PEN-F 3.1 (build 3101) firmware research and the HSL base layer from [fishcu/oly_fw_analysis](https://github.com/fishcu/oly_fw_analysis).

> [!WARNING]
> **Experimental, use at your own risk.** This repository contains unofficial, experimental firmware patches for the **Olympus PEN-F (firmware 3.1, build 3101)** only. Never flash this on any other camera body or firmware version.
>
> **Current verification status: MN103 emulator-verified only — NOT yet tested on physical PEN-F hardware.** Flashing modified firmware can crash, freeze, or brick your camera, corrupt photos, or damage SD card data. The authors accept no responsibility for any damage or data loss (see [LICENSE](LICENSE), sections 7–8).
>
> **No OM / Olympus firmware binaries are distributed in this repository.** You build the update file locally from OM Digital Solutions' official 3.1 firmware download.

---

## What's Implemented (`caduceus_v01`)

`caduceus_v01` layers cleanly on top of the camera-tested PEN-F 3.1 HSL mod (`oly_fw_analysis` `alpha-20261017`), keeping 12-sector Hue/Saturation/Lightness editing for **COLOR 1–3** intact while adding:

| Feature | How it works | Verification |
|---|---|---|
| **HSL 12-Sector Editor (Base)** | 12-sector Hue/Saturation/Lightness (-7..+7) for **COLOR 1–3** (`oly_fw_analysis` `alpha-20261017` base layer). | Camera-verified (`fishcu`) + MN103 |
| **SD `LOOKS.BIN` v3/v4 Loader** | Post-boot only: on the **first shutter half-press** after power-on once all 8 firmware sections are loaded, caller is verified as `HLS_EVENT` (`get_tid`), and an SD medium reports `MOUNT OK` (`0xF000`), parses `C:\PENFMOD\LOOKS.BIN` (v3/v4) into a 1024 B Class-1 uncached heap block (`.bss` handle `0xa1c58406`, **zero writes to firmware image RAM**). All Sec 2/3 trampolines reside strictly in Sec 1–3 FF gaps and guard `0xa1c58404 == 0xFF` before entering Sec 6/8. | Static + section-order audit + 12 read-only MN103 suites |
| **Per-Profile 3×3 Colour Mix** | Hooks the hardware 3×3 matrix builder (`0x604f4649`) in COLOR mode (`key == 11`) for **COLOR 1–3** via `0x604f41b9` matmul and `0x604f4418` packer (preserving row sums = `128`). | Static audit + MN103 emulator |
| **Base Curve** | Hooks gamma selection (`0x604f609d`) for **COLOR 1–3** across 7 hardware gamma rows (`standard`, `auto`, `pale`, `light`, `pop`, `flat`, `log`). | MN103 emulator (`Test 6`) |
| **Split Toning** | Hooks gamma write (`0x604f62d7`) for **COLOR 1–3** with 12-colour Shadows & Highlights applied via monotonic 10-bit RGB curve bend matching OM-3 math bit-for-bit. | MN103 emulator (`Test 7`) |
| **Per-Profile WB Fine-Tune** | Hooks all 14 `stock_prop_get` WB (`0x84F9` A-B, `0x9679` G-M) call sites via `wb_get` in `.wb_stub`; applies per-profile `-7..+7` offsets in COLOR non-CWB and falls back to stock in CWB / other modes. | MN103 emulator (`Test 8`) |
| **Film Grain + Bloom / Clarity / Halation** | Hooks worklist dispatch (`0x604c58a0`), combiner selector (`0x604fb880` → combiner 32), and Combiner 11 (`0x606280ac`) for single-pass hardware Film Grain (`1..3`) plus Soft Focus `0x80` + Bloom, Clarity, and Tinted Halation (`Red`/`Amber`/`Warm`/`Cool`), automatically skipped on reduced jobs. | MN103 emulator (`Tests 9–10`) |

Aspect Ratio XPan (`65:24` & `21:9`) is planned for Phase 4 (`v0.4-alpha`). See [PORTING_ROADMAP.md](PORTING_ROADMAP.md) for verified PEN-F 3101 landmarks.

---

## Repository Layout

- `patches/caduceus_v01/` — MN103/AM33 assembly (`caduceus_v01.s`), linker script (`layout.ld`), static-auditing builder (`build.py`), and native emulator test suite (`verify.py`)
- `tools/make_penf_looks.py` — Generates `PENFMOD/LOOKS.BIN` (v4) from Caduceus's `standard-1.3.json` pack and validates it with both `ep7_looks_bin.py --check` and the MN103 emulator
- `tools/build_safety_probe.py` — Builds Stage 2 stock restore and Stage 3 harmless OSD `"Firmware"` → `"FIRMWARE"` probe packages
- `tools/apply_patch.py`, `tools/make_patch_release.py` — Zero-dependency Python 3 sparse XOR patcher (builds verified `.pkg.bin` packages locally from official stock 3.1 without a compiler toolchain)
- `tools/dis.sh`, `tools/penf_sections.py`, `tools/penf_xref.py` — PEN-F 3101 disassembly, section tail audit, and xref helpers
- `PORTING_ROADMAP.md` — Verified PEN-F 3101 addresses, feature matrix, and hardware safety test sequence

Ignored local-only directories (never committed): `stock_firmware/`, `analysis/`, `generated/`, `reference/`, `toolchains/`.

---

## Quick Local Build via Release Patcher (No Toolchain Required)

If you don't want to compile the MN103 assembly from scratch, download **`caduceus-penf-v0.3.1-alpha-patcher.zip`** from the [Releases](https://github.com/Jezzman12/caduceus-penf/releases) page, unzip it, and apply the sparse XOR patch to your own copy of official PEN-F 3.1 firmware (`OLY_E_122_3101_0000_0000.BIN`):

```bash
python3 apply_patch.py /path/to/OLY_E_122_3101_0000_0000.BIN
```

This verifies the stock firmware SHA-256 and outputs SHA-256-verified SD card folders under `./caduceus_penf_output/` (`sd_card_install/`, `sd_card_main_only/`, and `sd_card_restore_stock/`).

---

## Building & Verifying from Source

### Prerequisites
- Python 3.10+
- GNU Binutils 2.45 for `mn10300-elf` installed at `toolchains/mn10300/bin/`
- Local clones in `reference/caduceus-ep7` and `reference/oly_fw_analysis` (plus `penf-mn103` built for emulator tests)
- Official PEN-F 3.1 (`OLY_E_122_3101_0000_0000.BIN`, SHA-256 `77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c`) placed in `stock_firmware/`

### Build & Emulate
```bash
# 1. Build the PEN-F HSL base (from reference/oly_fw_analysis)
PATH="$PWD/toolchains/mn10300/bin:$PATH" \
  python3 reference/oly_fw_analysis/patches/hsl/pen-f/build.py \
  --stock stock_firmware/OLY_E_122_3101_0000_0000.BIN \
  --out generated/verify_penf_hsl

# 2. Build Caduceus PEN-F v0.3.1-alpha layered on top of HSL
python3 patches/caduceus_v01/build.py

# 3. Run all 12 native MN103 emulator verification tests (read-only image)
python3 patches/caduceus_v01/verify.py

# 4. Generate a sample PENFMOD/LOOKS.BIN (v4)
python3 tools/make_penf_looks.py
```

Outputs in `generated/caduceus_v01/`:
- `caduceus_penf_v01_main_only.pkg.bin` — Main-only update (for bodies already running `oly_fw_analysis` HSL OSD)
- `caduceus_penf_v01_main_osd.pkg.bin` — Full Main + HSL OSD update
- `restore_stock_main_osd.pkg.bin` — Exact stock 3.1 restore (SHA-256 `e13f9813d01d15441082ed907966aec54356d70ba0f75ae9b6c2b259ff01f26a`)
- `card/PENFMOD/LOOKS.BIN` — Sample Caduceus v4 look pack (`Kodachrome64`, `Portra 400`, `CineStill800`)

---

## Flashing & Restoring (At Your Own Risk)

1. Format an SD card in the PEN-F, ensure a **fully charged battery**, and keep `restore_stock_main_osd.pkg.bin` on your computer.
2. Copy the chosen `.pkg.bin` to the SD card as `DCOLYMP/E1229999.BIN` (the only file inside `DCOLYMP/`), and copy `card/PENFMOD/LOOKS.BIN` to `PENFMOD/LOOKS.BIN` on the SD card root. **Safely eject** the card before removing it.
3. With the camera OFF, insert the card, **hold `OK` + switch Power ON** until the LED lights, then release `OK`.
4. Wait until the steady LED changes to a **~2 Hz blink** (do not power off or remove battery/card while steady). Switch Power OFF and delete `DCOLYMP/E1229999.BIN` from the card on your computer.
5. Power ON normally, wait 2–3 seconds, select **COLOR 1 / 2 / 3**, and **half-press the shutter once** to load `PENFMOD/LOOKS.BIN`.

To restore official stock 3.1 firmware, copy `restore_stock_main_osd.pkg.bin` as `DCOLYMP/E1229999.BIN` and repeat steps 3–4.

---

## License & Disclaimer

Original contributions in this repository are licensed under the **Apache License 2.0** ([LICENSE](LICENSE); see [NOTICE](NOTICE)).
`oly_fw_analysis` (`reference/oly_fw_analysis`) is GPL-3.0 and used strictly as an external reference and verification harness.
Not affiliated with OM Digital Solutions. "Olympus", "PEN", and "OM SYSTEM" are trademarks of their respective owners.
