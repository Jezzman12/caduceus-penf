# Caduceus for Olympus PEN-F (`v0.6.1-dof`)

**Hardware-verified custom film-simulation & Focus Distance / DoF HUD firmware mod for the Olympus PEN-F (firmware 3.1, build 3101).**

- **Web Editor (LookPenF):** **https://jezzman12.github.io/caduceus-penf/** — Create, live-preview on your own photos, import, and export `PENFMOD/LOOKS.BIN` directly in your browser.
- **Latest Release:** **[`v0.6.1-dof`](https://github.com/Jezzman12/caduceus-penf/releases/tag/v0.6.1-dof)**
- **Full Install & Usage Tutorial:** **[`docs/INSTALL.md`](docs/INSTALL.md)**

Based on [Caduceus for the Olympus PEN E-P7](https://github.com/cakelesscoder/caduceus-ep7) by cakelesscoder, [Caduceus for OM-3](https://github.com/androidfanman/caduceus-om3) by androidfanman, and PEN-F 3.1 (build 3101) research from [fishcu/oly_fw_analysis](https://github.com/fishcu/oly_fw_analysis).

> [!NOTE]
> **Hardware-verified on physical Olympus PEN-F (firmware 3.1, build 3101).** All features in `v0.6.1-dof` — 39-look CRT dial switching, colour & B&W rendering, LCD naming, Playback INFO EXIF, Focus Distance & DoF HUD, and custom `LOOKS.BIN` exports from LookPenF — have been tested and confirmed working on real camera hardware (`verify.py` **18/18 PASS**).
>
> This is an **unofficial community firmware mod** for the **Olympus PEN-F (3.1 / build 3101)** only — never flash it on another camera body or firmware version, and always keep a stock 3.1 rescue SD card. **No OM Digital Solutions / Olympus firmware binaries are distributed in this repository**; you build the update file locally from official 3.1 firmware.

---

## Features (`v0.6.1-dof`)

| Feature | How it works | Verification |
|---|---|---|
| **39 Film Simulations in Color Creator (`CRT`)** | Maps the PEN-F front Creative Dial (`CRT`) natively to `C:\PENFMOD\LOOKS.BIN` (`PFCR` v1): **29 Colour stocks** on `Hue 1–29` (`Vivid ≠ −4`), **10 Monochrome stocks** on `Vivid = −4, Hue 1–10`, and stock Color Creator pass-through on `Hue 0`. | **Hardware-verified on PEN-F** + 18/18 emulator |
| **Full In-Camera Colour & B&W Pipeline** | Per-look 12-sector HSL (`±7`), White Balance shift (`A–B / G–M ±7`), Base Tone Curve (7 hardware curves), 3×3 Linear RGB Colour Matrix & B&W RGB Channel Mixer (with `sat = −7` chroma lock on B&W), Split Toning (Shadows & Highlights), Per-look Film Grain (`Off / Fine / Film / Heavy`), and Combiner 11 Glow / Halation / Clarity + Tint (`Red / Amber / Warm / Cool`). | **Hardware-verified on PEN-F** + 18/18 emulator |
| **Clean LCD Naming & EXIF Playback** | Displays crisp bottom-aligned film names (`01:Velvia` … `29:…`, `B1:Acros` … `B0:Infrared BW`) in CRT mode and preserves each shot's exact film profile name in Playback INFO EXIF. | **Hardware-verified on PEN-F** |
| **Focus Distance Bar & DoF HUD** | Live focus distance bar and Depth of Field (DoF) range overlay on the PEN-F display. | **Hardware-verified on PEN-F** |
| **LookPenF Web Editor (`webapp/`)** | Browser-based editor (live at [jezzman12.github.io/caduceus-penf](https://jezzman12.github.io/caduceus-penf/)) for creating custom Colour & B&W recipes, previewing on your own photos, and exporting byte-exact `PENFMOD/LOOKS.BIN` files — swap looks on the SD card any time without re-flashing. | **Hardware-verified on PEN-F** + 192 Vitest tests |

---

## Updating Film Simulations (No Re-Flash Needed)

1. Open **[LookPenF](https://jezzman12.github.io/caduceus-penf/)** in your browser.
2. Edit any of the 39 default film stocks (or open your existing `PENFMOD/LOOKS.BIN` via **Open…**).
3. Click **Export → LOOKS.BIN (PFCR v1) → Download**.
4. Copy `LOOKS.BIN` to **`PENFMOD/LOOKS.BIN`** at the root of your SD card (never inside `DCOLYMP/`).
5. Safely eject, power on the PEN-F in **CRT** mode, and turn the dial.

---

## Repository Layout

- `patches/caduceus_crt/` — Current hardware-verified `v0.6.1-dof` PEN-F CRT + DoF HUD assembly (`caduceus_crt.s`, `hud_dof_penf.inc`), linker script (`layout.ld`), builder (`build.py`), and 18-test verification suite (`verify.py`)
- `tools/make_penf_crt_looks.py` — Generates & validates the default 39-look `PENFMOD/LOOKS.BIN` (`PFCR` v1)
- `webapp/` — **LookPenF** web editor (Vite + TypeScript + Vitest, deployed to `gh-pages`)
- `patches/caduceus_v01/` — Earlier `v0.1–v0.4` COLOR1–3 prototype patches (kept for reference)
- `PORTING_ROADMAP.md` — Verified PEN-F 3101 addresses and technical notes

Ignored local-only directories (never committed): `stock_firmware/`, `analysis/`, `generated/`, `reference/`, `toolchains/`, `webapp/node_modules/`, `webapp/dist/`.

---

## Building from Source

### Prerequisites
- Python 3.10+
- GNU Binutils for `mn10300-elf` at `toolchains/mn10300/bin/`
- Official Olympus PEN-F 3.1 firmware (`OLY_E_122_3101_0000_0000.BIN`, SHA-256 `77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c`) placed in `stock_firmware/`
- Node.js 20+ (only if building `webapp/` locally)

### Build & Verify (`v0.6.1-dof`)
```bash
# 1. Build the default 39-look PENFMOD/LOOKS.BIN (PFCR v1)
python3 tools/make_penf_crt_looks.py

# 2. Build Caduceus PEN-F v0.6.1-dof firmware package
python3 patches/caduceus_crt/build.py

# 3. Run all 18 verification checks
python3 patches/caduceus_crt/verify.py
```

Outputs in `generated/caduceus_crt/`:
- `caduceus_penf_v061_dof_main_only.pkg.bin` — Copy to SD card as `DCOLYMP/E1229999.BIN`
- `card/PENFMOD/LOOKS.BIN` — Copy to SD card as `PENFMOD/LOOKS.BIN`

### Build Web Editor Locally
```bash
cd webapp
npm ci
npm test
npm run build
```

---

## Flashing, Usage & Restoring

See the complete step-by-step tutorial in **[`docs/INSTALL.md`](docs/INSTALL.md)**. Quick summary:

### 1. Prepare the SD Card
Format the SD card in the PEN-F, then copy the files to the **root** of the SD card:
```text
SD_CARD_ROOT/
├── DCOLYMP/
│   └── E1229999.BIN      (renamed from caduceus_penf_v061_dof_main_only.pkg.bin)
└── PENFMOD/
    └── LOOKS.BIN         (default 39 looks or exported from LookPenF)
```
> Keep `DCOLYMP/E1229999.BIN` as the **only** file inside `DCOLYMP/`. Never put `LOOKS.BIN` inside `DCOLYMP/`. Always keep a separate Stock 3.1 rescue SD card.

### 2. Flash to the Olympus PEN-F
1. Ensure a **fully charged battery** and camera **OFF**, then insert the SD card.
2. **Hold `OK` + switch Power ON** until the back LED lights up **solid (steady)**, then release `OK`.
3. **Wait 1–2 minutes** without touching the camera until the steady LED changes to a **continuous ~2 Hz blink**.
4. Switch Power **OFF**, put the SD card back in your computer, and **delete `DCOLYMP/E1229999.BIN`** (leave `PENFMOD/LOOKS.BIN` on the card).
5. Safely eject, reinsert the SD card, and power ON normally.

### 3. How to Use on the Camera
- Turn the front Creative Dial to **`CRT`** (Color Creator) and open the Color Creator wheel:
  - **`Hue 0`:** Stock Color Creator pass-through.
  - **`Hue 1–29` (`Vivid ≠ −4`):** 29 Colour film simulations (`01:Velvia` … `29:…`).
  - **`Vivid = −4`, `Hue 1–10`:** 10 Monochrome (B&W) film simulations (`B1:Acros` … `B0:Infrared BW`).
- **EXIF Playback:** Press `▶` (Playback) → `INFO` to view the saved film name for each photo.
- **Focus Distance & DoF HUD:** Displays automatically on the PEN-F HUD while focusing.
- **Swap Looks Any Time (No Re-Flash):** Edit looks in **[LookPenF](https://jezzman12.github.io/caduceus-penf/)**, download `LOOKS.BIN`, and replace `PENFMOD/LOOKS.BIN` on your SD card.

### 4. Restore Stock 3.1 Firmware
Place official Olympus PEN-F 3.1 firmware as `DCOLYMP/E1229999.BIN` on the SD card and repeat Step 2 above.

---

## License & Credits

Original contributions in this repository are licensed under the **Apache License 2.0** ([LICENSE](LICENSE); see [NOTICE](NOTICE) and [webapp/NOTICE](webapp/NOTICE)).
Not affiliated with OM Digital Solutions. "Olympus", "PEN", and "OM SYSTEM" are trademarks of their respective owners.
