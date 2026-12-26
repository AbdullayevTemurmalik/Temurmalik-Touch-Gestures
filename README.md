<div align="center">

<img src="docs/banner.png" alt="Temurmalik Touch Gestures Banner" width="100%" />

# Temurmalik Touch Gestures

**macOS-style trackpad edge gestures for Linux (KDE Plasma / Wayland)**
Control **volume**, **screen brightness**, and **video seeking** effortlessly by sliding along the edges of your touchpad — no Ctrl/Shift/Alt keys, no root daemon, and **0% idle CPU**.

[![License: MIT](https://img.shields.io/badge/License-MIT-4f8cff.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/Platform-Linux%20%7C%20Wayland%20%7C%20KDE%20Plasma%206-22c58b.svg)]()
[![Python](https://img.shields.io/badge/Python-3.11%2B-f5a623.svg)]()
[![RAM](https://img.shields.io/badge/Idle%20RAM-~20%20MB-8b7cf6.svg)]()

</div>

---

## What It Does

| Edge Zone | Gesture | Action | Step | Backend |
| :--- | :---: | :--- | :---: | :--- |
| **Right Edge** | Slide `↑` / `↓` | **Volume** Up / Down | `5%` | PipeWire `wpctl` (`pactl` fallback) + KDE OSD |
| **Left Edge** | Slide `↑` / `↓` | **Brightness** Up / Down | `5%` | KDE Plasma 6 `org.kde.ScreenBrightness` DBus (`brightnessctl` / `ddcutil` / `sysfs` fallback) |
| **Bottom Edge** | Slide `←` / `→` | **Media Seek** Backward / Forward | `10s` | MPRIS2 DBus (VLC, mpv, browsers) + Browser Extension Bridge + `playerctl` |
| **Top Edge** | Reserved | **Custom** (future actions) | — | Visible in Test Mode |

- **Two activation modes** (switchable in Settings): **Instant Edge Slide** (default) and **Double-Tap & Slide (2×)**.
- **Safe on Wayland:** Passive read-only `evdev` (`O_RDONLY | O_NONBLOCK`, never calls `EVIOCGRAB`). Normal cursor movement, clicks, and 2/3/4-finger KDE gestures remain 100% intact even if the service stops or crashes.
- **Minimal security footprint:** Uses a single read-only (`r`) udev ACL rule limited strictly to `ID_INPUT_TOUCHPAD=="1"` devices — no `input` group, no keyboard access, no permanent root privileges.
- **Ultra-lightweight:** Event-driven `epoll`/`selectors` daemon (`0.0%` CPU idle, `~14–21 MB` RAM) with auto-reconnect on suspend/resume.

---

## Quick Install (3 Commands)

```bash
git clone https://github.com/AbdullayevTemurmalik/Temurmalik-Touch-Gestures.git
cd Temurmalik-Touch-Gestures
./install.sh --setup-udev
```

Open the Settings window anytime:

```bash
~/.local/bin/ttg-gui
```

> **Tip:** To install user-space files only (without touching udev), run `./install.sh` without `--setup-udev`.

---

## Screenshots

| Dark Theme (Volume HUD) | Light Theme (Media Seek HUD) |
| :---: | :---: |
| <img src="docs/gui-dark.png" alt="Dark Theme Settings GUI" width="430" /> | <img src="docs/gui-light.png" alt="Light Theme Settings GUI" width="430" /> |

*Animated top-down touchpad map, live finger indicator, Dark/Light theme, per-edge toggles, sensitivity/speed/step sliders, seek interval selector (`5s / 10s / 15s / 30s`), device picker, Test Mode, system tray icon, and login autostart.*

---

## Browser Extension (YouTube / Chromium / Chrome / Firefox)

VLC, mpv, and MPRIS-enabled players work **automatically**. For exact HTML5 `<video>` seeking with a floating `+10s / -10s` toast in browsers:

1. **Chromium / Chrome:** Open `chrome://extensions` → enable **Developer mode** → **Load unpacked** → select `browser_extension/`.
2. Copy the Extension ID and register the Native Messaging host:
   ```bash
   ./install.sh --setup-browser-host <EXTENSION_ID>
   ```
3. **Firefox:** Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on** → select `browser_extension/manifest.firefox.json`.

---

## Useful Commands

| Command | Description |
| :--- | :--- |
| `~/.local/bin/ttg-gui` | Open Settings GUI (`--tray` starts minimized) |
| `~/.local/bin/ttg-cli diag` | Full hardware, backend, and service diagnostics |
| `~/.local/bin/ttg-cli status` | Show live background service status |
| `~/.local/bin/ttg-cli monitor` | Print live touchpad edge zones & gesture events |
| `systemctl --user status temurmalik-touch-gestures.service` | Check systemd user service |

Logs: `~/.local/state/temurmalik-touch-gestures/ttg.log`
Config: `~/.config/temurmalik-touch-gestures/config.json`

---

## Uninstall

```bash
./uninstall.sh --remove-config --remove-udev
```

*(Omit the flags to keep your saved settings and udev rule.)*

---

## Wayland Note

Because Wayland compositors (KWin) handle raw single-finger touchpad input exclusively, passive `evdev` reading lets gestures work safely without blocking or risking touchpad lockups. As a minor trade-off, sliding directly on an edge strip may slightly move the cursor during the gesture; the central touchpad area stays completely unaffected.

---

<div align="center">

Made by **Temurmalik Abdullayev** • Released under the [MIT License](LICENSE)

</div>
