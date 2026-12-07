# Caduceus Porting Roadmap — Olympus PEN-F (Firmware 3.1, Build 3101)

Based on **Caduceus for the Olympus PEN E-P7** by cakelesscoder (`github.com/cakelesscoder/caduceus-ep7`) and PEN-F 3101 firmware research from `fishcu/oly_fw_analysis`.

## Target Firmware Identity (Verified)

| Property | Value |
|---|---|
| Model | Olympus PEN-F (`0x1220`, SD update pattern `DCOLYMP/E122????BIN`, e.g. `E1229999.BIN`) |
| Official File | `OLY_E_122_3101_0000_0000.BIN` (87,031,808 bytes) |
| Stock SHA-256 | `77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c` |
| CPU | Panasonic MN103 / AM33 (`mn10300-elf`, `am33-2`) |
| Main (`0x100`) | 21,364,672 B, container `0x403a0020`, CPU base `0x60021020`, SHA-256 `a2eb1d1f...0913f4` |
| OSD (`0x101`) | 23,068,608 B, container `0x41800020`, English table `osd[8]` (`0x81cbe0`), `"Firmware"` @ `0x81d624` |
| Sections | 8 loaded sections (`0x60026d7c` table, end getter `0x600420c1`): sec 1 `0x60142800..0x601cb000`, sec 2 `0x6022a800..0x60428000` (976 B tail), sec 3 `0x60432800..0x6069b800` (1,428 B tail), sec 4 `0x606b4800..0x60a50000` (404 B tail), sec 5 `0x60a76000..0x60fdc800` (1,380 B tail), sec 6 `0x61010000..0x610f2000` (428 B tail), sec 7 empty, sec 8 `0x61104000..0x6115b800`; loaded mask `0xa1c58404` |
| SD File API (Sec 3) | `fopen` `0x60599595` (`[],4`), `fclose` `0x6059959e` (`[d2,a2,a3],16`), `fwrite` `0x60599615` (`[d2,d3,a2,a3],24`), `fread` `0x60599715` (`[d2,d3,a2,a3],24`) |

## Feature-by-Feature Porting Matrix

| # | Target Feature | Status on PEN-F 3101 | Verified Landmarks | Next Engineering Steps |
|---|---|---|---|---|
| 1 | **HSL (12-sector H/S/L)** | **Proven on hardware** (`oly_fw_analysis` alpha-20261017) | Builder `0x604f747f` (+`0x2a4`), COLOR1–3 profiles, `-7..+7` editor, RAW dev, ORF metadata | Preserved intact as base layer under `caduceus_v01` |
| 2 | **Colour Mix 3×3 & Base Curve** | **3×3 Colour Mix built & MN103 emulator-verified (`caduceus_v01`)** | 3×3 matrix `0x604f45a6`, matmul `0x604f41b9`, pack hook `0x604f4649` → `.mix_trampoline` `0x6069b7bc` → `mix_apply` (`0x6115b020+`); Base Curve `0x604f6083` / `0x604f7c76` next | Camera-test `caduceus_v01` 3×3 Colour Mix, then wire Base Curve in Phase 2 |
| 3 | **Film Sims via SD (`LOOKS.BIN` v4)** | **Loader built & MN103 emulator-verified (`caduceus_v01`)** | `HLS_EVENT` → `appevent_get` hook `0x602ed5fb` → `.sd_trampoline` `0x60427fb0` → `sd_load_looks` (`0x6115b020+`), reads `C:\PENFMOD\LOOKS.BIN` v4 via `fopen`/`fseek`/`fread`/`fclose` | Camera-test `PENFMOD/LOOKS.BIN` v4 loading (`Kodachrome64`, `Portra 400`, `CineStill800`), then add UI Film picker + Control Panel target |
| 4 | **Grain / Halation / Bloom** | **Grain hardware mapped; Soft Focus present** | Grain combiners 31/32 (`0x604fb7b8 → 0x604ea2ba`), gain table `0x605fc452`, mask LUT `0x60610742`; `SoftFocus` strings (`0x61142372..`); shading combiner 33 (`0x604c9168`) | Map combiner 11/12 (Bloom/Clarity) + Soft Focus pass flags on COLOR key 11; locate CPU image-buffer window mapper & lock/flush for tinted Halation/CPU grain |
| 5 | **XPan (65:24) / 21:9** | **Aspect tables found** | Stock aspect sequence `1,3,2,4,9`: `u8` at `0x603df220`, `0x603df616`; `u16` at `0x60fb36a0` | Map all aspect descriptor/SCP/info lists + crop dimensions + in-place OSD icons |
| 6 | **Video Log** | **Effect ID `2000` (Flat) present; no OM-Log400** | `0x604f45e5` checks `cmp 2000, d3` inside matrix builder `0x604f45a6`; RGB gamma `0x604f6083` & tone LUT `0x604f7c76` mapped | Inspect effect ID `2000` gamma/tone path + build custom Log-like movie tone/gamma curve on movie path |

## Phase 1 Build & Emulator Verification (`caduceus_v01`)

- **Sources:** `patches/caduceus_v01/caduceus_v01.s`, `patches/caduceus_v01/layout.ld`, `patches/caduceus_v01/build.py`, `patches/caduceus_v01/verify.py`, `tools/make_penf_looks.py`
- **Footprint:** 760 bytes total (`740` changed bytes vs HSL base; zero `0xfb`, zero `mul`/`div`/`setlb`, zero cached stores, zero collisions)
- **Emulator (`penf-mn103`):** All 6 native tests passed (`fault: null`), including real `stock_live_get(912)` (`0x602f024a`), `stock_matrix_mul` (`0x604f41b9`), and `stock_matrix_pack` (`0x604f4418`), plus upstream `ep7_looks_bin.py --check` (`LOOKS.BIN v4 OK`)
- **Verified Packages (`generated/caduceus_v01/`):**
  - `caduceus_penf_v01_main_only.pkg.bin`: 21,364,736 B, SHA-256 `055181073f5adaec6488dffc0c4440b4dae36efe7c2587d6b829be73c4c25ce5`
  - `caduceus_penf_v01_main_osd.pkg.bin`: 44,433,408 B, SHA-256 `ff5079995bdf72748076899b69e8b4f70f1d08e387be7d12303ae721f700c4a0`
  - `restore_stock_main_osd.pkg.bin`: 44,433,408 B, SHA-256 `e13f9813d01d15441082ed907966aec54356d70ba0f75ae9b6c2b259ff01f26a`
  - `card/PENFMOD/LOOKS.BIN`: 304 B (v4 sample: `Kodachrome64` → COLOR 1, `Portra 400` → COLOR 2, `CineStill800` → COLOR 3)

## Mandatory Hardware Safety Sequence

Never skip stages on a physical PEN-F:
1. **Stage 1:** Flash official stock `OLY_E_122_3101_0000_0000.BIN` via SD updater (`DCOLYMP/E1229999.BIN`).
2. **Stage 2:** Flash `restore_stock.pkg.bin` (renamed to `E1229999.BIN`) and confirm stock round-trip.
3. **Stage 3:** Flash `stage3_osd_probe.pkg.bin` (OSD-only, changes `"Firmware"` → `"FIRMWARE"` on Setup › Firmware screen), verify LED behavior and text change, then flash `stage3_osd_restore.pkg.bin` back to stock.
4. **Stage 4:** Single small data edit in `main` + restore.
5. **Stage 5:** Do-nothing (`nop` / pass-through) hook in qualified section tail + restore.
6. **Stage 6+:** Add one feature group per flash, each verified in the MN103 emulator first.
