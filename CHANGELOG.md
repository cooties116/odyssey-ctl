# Changelog

## 0.2.0 (2026-12-18)

- Flatpak (packaging/flatpak), app icon and AppStream metadata; signed
  Flatpak repository on GitHub Pages with automatic updates
- Tray: "Start at login" toggle (Background portal inside Flatpak)
- Clear setup hints when /dev/i2c-* is missing or not accessible
- Settings window: hint texts readable on dark themes
- PBP/PIP sources: the input that's already on the other side is no longer
  offered (it would show a duplicated picture); use Swap instead. The CLI
  refuses it unless `--allow-duplicate`.
- Profiles: save and restore whole setups (CLI `profile`, tray Profiles menu,
  settings window Profiles tab), stored in ~/.config/odyssey-ctl/profiles.json
- Brightness and contrast shown and set in percent (0-100%) everywhere;
  `odyssey-ctl brightness 80` now means 80%
- Wide PBP layouts drawn at 2/3 : 1/3
- PBP/PIP layouts shown as small diagrams in the tray menu and settings window;
  shorter names (PBP, PBP wide left, PBP wide right, PIP)
- Aim point "reset position" (`odyssey-ctl aim reset`, button in the settings window)
- Settings window (tray menu "Settings…", or the app menu entry): picture
  sliders, PBP/PIP sources and PIP corner picker, lighting colour palette,
  aim point arrows
- Tray: `--launcher enable|disable` adds the app to the application menu
- Tray: single instance; launching again opens the running app's menu

## 0.1.0 (2026-12-18)

First release. Verified on the Samsung Odyssey OLED G9 (G93SD), firmware 1005.

### Command line (`odyssey-ctl`)
- Auto-detects Odyssey monitors from the DRM connectors' EDID; talks DDC/CI
  directly over `/dev/i2c-*` (no `ddcutil` needed)
- PIP/PBP: mode (PBP, wide left, wide right, PIP), per-side sources, swap,
  sound source, PIP size and position
- Picture mode, Eye Saver, Black Equalizer, FreeSync, screen size, input,
  brightness, contrast, volume, sharpness
- Virtual aim point style and position
- Infinity Lighting on/off, effect, palette colour and CoreSync
- `raw` access to any VCP code for experiments

### Tray app (`odyssey-ctl-tray`)
- Menus for all of the above, except aim point and lighting colour.
  Current settings ticked; menus that don't apply are greyed out
- Background worker so slow changes never freeze the UI
- `--autostart enable|disable`, `--demo` (simulated monitor)

### Reliability
- Waits until the monitor reports each change. PIP/PBP, source, FreeSync and
  input changes make the monitor drop off DisplayPort for 1-10 seconds.

### Docs
- `docs/PROTOCOL.md`: the Samsung "LEMON" DDC/CI protocol, code by code
