# Installation & Usage Guide — Caduceus for Olympus PEN-F (`v0.6.1-dof`)

Complete step-by-step guide to building, flashing, using, customizing, and restoring **Caduceus PEN-F `v0.6.1-dof`** on the **Olympus PEN-F (firmware 3.1 / build 3101)**.

> [!IMPORTANT]
> - **For Olympus PEN-F ONLY** (based on official firmware **3.1 / build 3101**). Never flash this on any other Olympus / OM SYSTEM camera.
> - **Always prepare a separate Stock 3.1 Rescue SD Card** before flashing.
> - **Never power off the camera or remove the battery/SD card** while the firmware update LED is steady (solid). Wait until it starts blinking continuously (~2 Hz).

---

## 1. What You Need

1. **Olympus PEN-F** camera (check current firmware in `Menu → Setup (Wrench) → Firmware` — recommended to be on official **3.1** first).
2. **Fully charged battery** (100%).
3. **An SD card** formatted inside the PEN-F (`Menu → Setup → Card Setup → Format`).
4. **Official Olympus PEN-F 3.1 firmware** (`OLY_E_122_3101_0000_0000.BIN`, SHA-256 `77398610b379f80238117f31a6d5bbf65d608b49ec563666c64d84367e969f2c`) — not included in this repository for copyright reasons.
5. **Computer (macOS / Linux / Windows)** with **Python 3.10+** and **`mn10300-elf` GNU Binutils** (only needed once to build `E1229999.BIN`).

---

## 2. Build the Firmware Update File (`E1229999.BIN`)

Clone this repository and place your official `OLY_E_122_3101_0000_0000.BIN` inside `stock_firmware/`:

```bash
git clone https://github.com/Jezzman12/caduceus-penf.git
cd caduceus-penf
mkdir -p stock_firmware
# Copy your official OLY_E_122_3101_0000_0000.BIN into stock_firmware/
```

Build the default 39-look `LOOKS.BIN`, assemble & patch the firmware, and run the 18-point verification suite:

```bash
# 1. Generate default 39-look PENFMOD/LOOKS.BIN (PFCR v1)
python3 tools/make_penf_crt_looks.py

# 2. Build Caduceus PEN-F v0.6.1-dof firmware package
python3 patches/caduceus_crt/build.py

# 3. Verify all 18 safety & emulator checks (must print 18/18 PASS)
python3 patches/caduceus_crt/verify.py
```

After a successful build, you will have:
- `generated/caduceus_crt/caduceus_penf_v061_dof_main_only.pkg.bin` — Firmware update file (rename to `E1229999.BIN` on SD card)
- `generated/caduceus_crt/card/PENFMOD/LOOKS.BIN` — Default 39-look film simulation pack (29 Colour + 10 B&W)

*(Alternatively, you can download the ready-made `LOOKS.BIN` directly from [Releases](https://github.com/Jezzman12/caduceus-penf/releases/tag/v0.6.1-dof) or create your own in [LookPenF](https://jezzman12.github.io/caduceus-penf/).)*

---

## 3. Prepare the SD Card

On your computer, create the following exact folder structure at the **root** of the SD card:

```text
SD_CARD_ROOT/
├── DCOLYMP/
│   └── E1229999.BIN      <-- renamed from caduceus_penf_v061_dof_main_only.pkg.bin
└── PENFMOD/
    └── LOOKS.BIN         <-- from generated/caduceus_crt/card/PENFMOD/LOOKS.BIN (or LookPenF)
```

Checklist before ejecting:
- `DCOLYMP/` must contain **only** `E1229999.BIN` (no other `.BIN` files inside `DCOLYMP/`).
- `PENFMOD/LOOKS.BIN` must be at the root of the SD card (never inside `DCOLYMP/`).
- On macOS, run `dot_clean /Volumes/<SD_CARD>` (optional, removes hidden `._*` AppleDouble files) and **Safely Eject** the card.

---

## 4. Flash Firmware to the Olympus PEN-F

1. Make sure the camera is **powered OFF** with a **fully charged battery**.
2. Insert the prepared SD card into the PEN-F.
3. **Press and hold the `OK` button**, then **turn the Power lever ON**.
4. Keep holding `OK` for ~1–2 seconds until the **back LED lights up solid (steady)**, then release `OK`.
5. **Wait patiently (approx. 1–2 minutes):**
   - While the LED is **steady (not blinking)**, the camera is writing firmware. **DO NOT turn off the camera or touch the battery/SD card.**
   - When the update finishes, the LED changes to a **continuous ~2 Hz blink**.
6. Once the LED is blinking steadily (~2 Hz), **turn the Power lever OFF**.
7. Remove the SD card, put it back in your computer, and **delete `DCOLYMP/E1229999.BIN`** (keep `PENFMOD/LOOKS.BIN` on the card!).
8. Safely eject the card, put it back in the PEN-F, and power ON normally.

---

## 5. How to Use on the Camera

### Switching Between 39 Film Simulations (Color Creator / `CRT`)
1. Turn the front **Creative Dial** to **`CRT`** (Color Creator).
2. Press the **front lever / OK** to open the Color Creator wheel:
   - **`Hue 0`:** Stock Color Creator pass-through (normal camera behaviour).
   - **Colour Film Simulations (`01`–`29`):** Set **Vivid** to anything **other than `−4`** (e.g. `0`), then rotate the **Hue** dial from **`1` to `29`**. The bottom of the LCD shows the active film name (`01:Velvia`, `02:Portra 400`, etc.).
   - **Monochrome (B&W) Film Simulations (`B1`–`B0`):** Set **Vivid = `−4`**, then rotate the **Hue** dial from **`1` to `10`**. The LCD displays `B1:Acros`, `B2:Tri-X 400`, …, `B0:Infrared BW`.
3. Shoot normally!
   - **White Balance:** Full manual WB (Daylight, Cloudy, Shade, Kelvin, A–B / G–M) remains unlocked in `CRT` mode.
   - **EXIF Playback:** Press **Playback (`▶`) → `INFO`** to see the exact film simulation name saved with each photo.
   - **Grain / Bloom / Halation / Clarity:** Applied in hardware during JPEG development (visible in captured JPEGs and Playback).

### Focus Distance Bar & Depth of Field (DoF) HUD
- When focusing with supported lenses, the live **Focus Distance Bar** and **Depth of Field (DoF) range** appear automatically on the PEN-F HUD.

---

## 6. Creating & Swapping Custom Film Simulations (No Re-Flash Needed!)

Once `v0.6.1-dof` is installed, you **never need to flash firmware again** to change or add film recipes:

1. Open the **[LookPenF Web Editor](https://jezzman12.github.io/caduceus-penf/)** on your Mac, PC, tablet, or phone.
2. Customize any of the **29 Colour** or **10 B&W** slots:
   - Adjust **Base Curve**, **White Balance (`A–B / G–M ±7`)**, **3×3 Colour Mix**, **12-sector HSL (`±7`)**, **B&W RGB Channel Mixer**, **Split Toning**, **Film Grain (`Off / Fine / Film / Heavy`)**, and **Glow / Halo (Halation) / Clarity**.
   - Click **Use your own photo…** to live-preview before/after directly on your own JPEG (everything stays locally in your browser).
   - You can also click **Open…** to load and edit your existing `PENFMOD/LOOKS.BIN`.
3. Click **Export → LOOKS.BIN (PFCR v1) → Download**.
4. Copy the downloaded `LOOKS.BIN` to **`PENFMOD/LOOKS.BIN`** on your SD card (replacing the old file), safely eject, and shoot!

---

## 7. Restoring Official Stock 3.1 Firmware

To return your PEN-F completely to stock Olympus 3.1 firmware:

1. Take your stock 3.1 firmware package (`OLY_E_122_3101_0000_0000.BIN` or your rescue SD card's `DCOLYMP/E1229999.BIN`).
2. Place it as the only file in `DCOLYMP/E1229999.BIN` on the SD card.
3. Repeat **Section 4 (Flash Firmware)**: hold `OK` + Power ON, wait until the steady LED starts blinking (~2 Hz), Power OFF, and delete `DCOLYMP/E1229999.BIN`.
