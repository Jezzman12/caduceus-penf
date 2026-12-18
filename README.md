# Caduceus for Olympus PEN-F (`v0.6.1-dof`)

**Hardware-verified custom film-simulation & Focus Distance / DoF HUD firmware mod for the Olympus PEN-F (firmware 3.1, build 3101).**

**Latest release: [`v0.6.1-dof`](https://github.com/Jezzman12/caduceus-penf/releases/tag/v0.6.1-dof)** · **[Install guide](docs/INSTALL.md)** · **[LookPenF Web Editor](https://jezzman12.github.io/caduceus-penf/)** (make, preview & export looks in your browser)

Based on [Caduceus for the Olympus PEN E-P7](https://github.com/cakelesscoder/caduceus-ep7) by cakelesscoder, [Caduceus for OM-3](https://github.com/androidfanman/caduceus-om3) by androidfanman, and PEN-F 3.1 (build 3101) research from [fishcu/oly_fw_analysis](https://github.com/fishcu/oly_fw_analysis).

> [!NOTE]
> **Hardware-verified on physical Olympus PEN-F (firmware 3.1, build 3101).** All features in `v0.6.1-dof` — 39-look CRT dial switching, colour & B&W rendering, LCD naming, Playback INFO EXIF, Focus Distance & DoF HUD, and custom `LOOKS.BIN` exports from LookPenF — have been tested and confirmed working on real camera hardware (`verify.py` **18/18 PASS**).
>
> This is an **unofficial community firmware mod** for the **Olympus PEN-F (3.1 / build 3101)** only. Never flash it on another camera body or firmware version. **No OM Digital Solutions / Olympus firmware binaries are distributed in this repository** — the one-click builder downloads OM's official 3.1 firmware directly to your computer and builds the update locally.

---

## Features (`v0.6.1-dof`)

| Feature | What you get | Status |
|---|---|---|
| **39 Film Simulations in Color Creator (`CRT`)** | Maps the PEN-F front Creative Dial (`CRT`) natively to `PENFMOD/LOOKS.BIN` (`PFCR` v1): **29 Colour stocks** on `Hue 1–29` (`Vivid ≠ −4`), **10 Monochrome stocks** on `Vivid = −4, Hue 1–10`, and stock Color Creator pass-through on `Hue 0`. | **Camera-tested** |
| **Full In-Camera Colour & B&W Pipeline** | Per-look 12-sector HSL (`±7`), White Balance shift (`A–B / G–M ±7`), Base Tone Curve (7 hardware curves), 3×3 Linear RGB Colour Matrix & B&W RGB Channel Mixer (with `sat = −7` chroma lock on B&W), Split Toning (Shadows & Highlights), Per-look Film Grain (`Off / Fine / Film / Heavy`), and Combiner 11 Glow / Halation / Clarity + Tint (`Red / Amber / Warm / Cool`). | **Camera-tested** |
| **Clean LCD Naming & EXIF Playback** | Displays crisp bottom-aligned film names (`01:Velvia` … `29:…`, `B1:Acros` … `B0:Infrared BW`) in CRT mode and saves each shot's exact film profile name in Playback INFO EXIF. | **Camera-tested** |
| **Focus Distance Bar & DoF HUD** | Live focus distance bar and Depth of Field (DoF) range overlay on the PEN-F display. | **Camera-tested** |
| **LookPenF Web Editor** | Browser-based editor at **[jezzman12.github.io/caduceus-penf](https://jezzman12.github.io/caduceus-penf/)** for creating custom Colour & B&W recipes, live-previewing on your own photos, and exporting byte-exact `PENFMOD/LOOKS.BIN` files — swap looks on the SD card any time without re-flashing. | **Camera-tested** |

---

## Install

You need: an **Olympus PEN-F** on firmware **3.1** (check *Setup › Firmware*), a **fully charged battery**, an SD card formatted in the camera, and a computer with [Python 3.10+](https://www.python.org/downloads/) (Windows, macOS or Linux). No compiler required.

### 1. Get Caduceus
On this page click **Code › Download ZIP** and unzip it (or `git clone` the repo).

### 2. Build the update file on your computer (one double-click)
OM's licence doesn't allow anyone to redistribute their firmware, so the update file is made on your own computer. The builder automatically downloads OM's official PEN-F 3.1 firmware from OM's server, verifies its SHA-256, and applies the Caduceus `v0.6.1-dof` patch.

- **Easiest:** in the unzipped folder, double-click the launcher for your system:
  - **Windows:** `Build Caduceus (Windows).bat`
  - **macOS:** `Build Caduceus (Mac).command` *(first time: right-click › **Open**)*
  - **Linux:** `build-caduceus-linux.sh`
- **Or from a terminal** in that folder: `python3 caduceus.py` (Windows: `py caduceus.py`).

It creates a folder (`caduceus_v0.6.1-dof/`) with:

```text
DCOLYMP/E1229999.BIN   the patched firmware update (v0.6.1-dof)  → goes on the SD card
PENFMOD/LOOKS.BIN      the 39 default film simulations           → goes on the SD card
restore/E1229999.BIN   the original stock 3.1 firmware           → keep on your computer (to undo Caduceus)
```

### 3. Copy to the SD card
Put the camera's SD card in your computer and copy the **`DCOLYMP`** and **`PENFMOD`** folders to the top level of the card (next to the `DCIM` folder). The launcher offers to do this for you automatically. **Safely eject** the card.

### 4. Flash the camera
1. Put the card in the camera. **Battery fully charged**, camera **off**.
2. **Hold the `OK` button** and switch the camera **on**. Keep holding `OK` until the status light comes on **steady**.
3. Wait while the update is written (approx. 1–2 minutes). **Do not switch off, open the battery door, or remove the card while the light is steady.**
4. When the light starts **blinking (about twice a second / ~2 Hz)**, it's finished. Switch the camera **off**.
5. Put the SD card back in your computer and **delete `DCOLYMP/E1229999.BIN`** (keep `PENFMOD/LOOKS.BIN` on the card). Safely eject.

### 5. Shoot & Customize Your Own Films
- Power ON normally and turn the front Creative Dial to **`CRT`** (Color Creator):
  - **`Hue 0`:** Stock Color Creator pass-through.
  - **`Hue 1–29` (`Vivid ≠ −4`):** 29 Colour film simulations (`01:Velvia` … `29:…`).
  - **`Vivid = −4`, `Hue 1–10`:** 10 Monochrome (B&W) film simulations (`B1:Acros` … `B0:Infrared BW`).
- **Make your own film simulations (no re-flash needed):** Open **[LookPenF](https://jezzman12.github.io/caduceus-penf/)**, edit or create looks, click **Export → LOOKS.BIN**, and replace `PENFMOD/LOOKS.BIN` on your SD card.

See **[docs/INSTALL.md](docs/INSTALL.md)** for troubleshooting and how to restore official stock 3.1 firmware.

---

## Repository Layout

- `caduceus.py` + `Build Caduceus (Mac).command` / `Build Caduceus (Windows).bat` / `build-caduceus-linux.sh` — Zero-dependency one-click firmware builder (no compiler required)
- `releases/v0.6.1-dof/` — Verified sparse XOR patch (`caduceus_penf_v061_dof.xpatch`) & default 39-look `card/PENFMOD/LOOKS.BIN`
- `patches/caduceus_crt/` — MN103/AM33 assembly source (`caduceus_crt.s`, `hud_dof_penf.inc`), linker script (`layout.ld`), builder (`build.py`), and 18-test verification suite (`verify.py`)
- `tools/make_penf_crt_looks.py` — Generates & validates `PENFMOD/LOOKS.BIN` (`PFCR` v1)
- `webapp/` — **LookPenF** web editor (Vite + TypeScript + Vitest, deployed to `gh-pages`)

---

## Credits & License

**Caduceus for Olympus PEN-F** is a community port to the Olympus PEN-F (firmware 3.1 / build 3101), inspired by and built upon the work of these open-source projects:

- **[cakelesscoder/caduceus-ep7](https://github.com/cakelesscoder/caduceus-ep7)** *(Apache-2.0)* — Upstream Caduceus architecture, 29 colour film recipes, one-click builder workflow, and the web Control Panel adapted into **LookPenF**.
- **[androidfanman/caduceus-om3](https://github.com/androidfanman/caduceus-om3)** *(Apache-2.0)* — Split-toning math, hardware film grain model, and Look Lab before/after preview divider.
- **[yogihybo/Olympus-EM5ii-Firmware](https://github.com/yogihybo/Olympus-EM5ii-Firmware)** — Inspiration and reference for porting the **Focus Distance Bar & Depth of Field (DoF) HUD**, bottom CRT film label layout, and 10 B&W film lineup to the PEN-F.
- **[fishcu/oly_fw_analysis](https://github.com/fishcu/oly_fw_analysis)** — Olympus PEN-F 3.1 (build 3101) firmware research, container format tools, and MN103 emulator harness.
- **[u/fischgurke](https://www.reddit.com/user/fischgurke/)** — Original inspiration for Olympus PEN-F HSL firmware modification.
- **Altsoph & mx3** ([CHDK forum thread 2471](https://chdk.setepontos.com/d/2471-olympus-emjustylus-series-fw-analysis)) — Public documentation of the Olympus firmware container format.

Original contributions in this repository are licensed under the **Apache License 2.0** ([LICENSE](LICENSE); see [NOTICE](NOTICE) and [webapp/NOTICE](webapp/NOTICE)).
Not affiliated with OM Digital Solutions. "Olympus", "PEN", and "OM SYSTEM" are trademarks of their respective owners.
