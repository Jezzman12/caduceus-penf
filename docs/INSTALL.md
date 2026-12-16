# Install Guide — Caduceus for Olympus PEN-F (`v0.6.1-dof`)

Step-by-step guide to installing, using, customizing, and uninstalling **Caduceus PEN-F `v0.6.1-dof`** on the **Olympus PEN-F (firmware 3.1)**.

> [!IMPORTANT]
> - **Olympus PEN-F (firmware 3.1) ONLY.** Never flash this on another camera body or firmware version.
> - **Keep `restore/E1229999.BIN`** on your computer (or a separate rescue SD card) so you can return to official stock 3.1 any time.
> - **Never power off or remove the battery/card** while the status LED is steady (solid). Wait until it blinks (~2 Hz).

---

## 1. Check your camera & get Python (once)

- **Camera:** Olympus **PEN-F** on official firmware **3.1** (*Menu › Setup (Wrench) › Firmware*), a **fully charged battery**, and an SD card formatted in the camera.
- **Python 3.10+:**
  - **Windows / macOS:** download from [python.org/downloads](https://www.python.org/downloads/).
    - Windows: tick **Add python.exe to PATH** during install.
    - macOS: afterwards run **`Install Certificates.command`** inside `Applications › Python 3.x`.
  - **Linux:** `python3` is usually already installed (`sudo apt install python3` if needed).

---

## 2. Download Caduceus PEN-F

Go to [github.com/Jezzman12/caduceus-penf](https://github.com/Jezzman12/caduceus-penf), click **Code › Download ZIP**, and unzip it.

*(There is no pre-built firmware `.BIN` to download — OM's licence requires building it locally on your computer in the next step.)*

---

## 3. Build (one double-click)

In the unzipped folder, double-click the launcher for your system:

- **Windows:** `Build Caduceus (Windows).bat`
- **macOS:** `Build Caduceus (Mac).command` *(first time: right-click › **Open**, then **Open**)*
- **Linux:** `build-caduceus-linux.sh`

Or from a terminal:
```bash
python3 caduceus.py
```

The builder automatically:
1. Downloads official Olympus PEN-F 3.1 firmware (`OLY_E_122_3101_0000_0000.BIN`) from OM Digital Solutions' server and verifies its SHA-256.
2. Applies the `v0.6.1-dof` patch and checks every output SHA-256.
3. Creates `caduceus_v0.6.1-dof/` containing:
   - `DCOLYMP/E1229999.BIN` — patched firmware (goes on SD card)
   - `PENFMOD/LOOKS.BIN` — 39 built-in film looks (goes on SD card)
   - `restore/E1229999.BIN` — original stock 3.1 firmware (keep on your computer)
4. Offers to copy `DCOLYMP/` and `PENFMOD/` directly to your camera SD card.

*(If you copy manually: place both `DCOLYMP/` and `PENFMOD/` at the root of the SD card next to `DCIM/`. Make sure `E1229999.BIN` is the only file inside `DCOLYMP/`, then safely eject.)*

---

## 4. Flash the camera

1. Camera **OFF**, **fully charged battery**, insert the SD card.
2. **Hold `OK`** and switch the camera **ON**. Keep holding `OK` until the rear LED lights up **solid (steady)**, then release `OK`.
3. Wait **1–2 minutes** without touching the camera while the LED is steady.
4. When the LED starts **blinking continuously (~2 Hz)**, switch the camera **OFF**.
5. Put the SD card back in your computer and **delete `DCOLYMP/E1229999.BIN`** (keep `PENFMOD/LOOKS.BIN` on the card). Safely eject.

---

## 5. Shoot in Color Creator (`CRT`)

Power on normally and turn the front Creative Dial to **`CRT`**:
- **`Hue 0`:** Stock Color Creator pass-through.
- **Colour Films (`01`–`29`):** Keep `Vivid ≠ −4` and turn `Hue` from `1` to `29` (`01:Velvia`, `02:Portra 400`, …).
- **B&W Films (`B1`–`B0`):** Set `Vivid = −4` and turn `Hue` from `1` to `10` (`B1:Acros`, `B2:Tri-X 400`, …, `B0:Infrared BW`).
- **EXIF Playback:** Press Playback (`▶`) › `INFO` to see the film simulation name saved with each shot.
- **Focus Distance & DoF HUD:** Appears automatically on the PEN-F display while focusing.

---

## 6. Customize Your Own Film Simulations (LookPenF)

No re-flash needed — swap `PENFMOD/LOOKS.BIN` any time:

1. Open **[LookPenF](https://jezzman12.github.io/caduceus-penf/)** in your browser.
2. Edit any of the 39 looks (or click **Open…** to edit your current `PENFMOD/LOOKS.BIN`), and preview on your own photo.
3. Click **Export › LOOKS.BIN (PFCR v1) › Download**.
4. Copy `LOOKS.BIN` into `PENFMOD/` on your SD card (replacing the old file), safely eject, and shoot!

---

## 7. Restore Official Stock 3.1 Firmware

To uninstall Caduceus and return completely to stock 3.1:
1. Copy `caduceus_v0.6.1-dof/restore/E1229999.BIN` to `DCOLYMP/E1229999.BIN` on your SD card (only file inside `DCOLYMP/`).
2. Repeat **Step 4** (`OK` + Power ON → wait until LED blinks ~2 Hz → Power OFF → delete `DCOLYMP/E1229999.BIN`).

---

## For Developers: Building from Assembly Source

If you want to modify the MN103 assembly (`patches/caduceus_crt/`):
```bash
python3 tools/make_penf_crt_looks.py
python3 patches/caduceus_crt/build.py
python3 patches/caduceus_crt/verify.py   # must pass 18/18
```
Requires GNU Binutils for `mn10300-elf` in `toolchains/mn10300/bin/` and official `OLY_E_122_3101_0000_0000.BIN` in `stock_firmware/`.
