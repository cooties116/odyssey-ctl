# Samsung Odyssey "LEMON" DDC/CI protocol

This document describes how Samsung Odyssey monitors expose their PIP/PBP,
picture, game and lighting settings over DDC/CI. It was worked out on Linux in
three ways:

* reading every VCP code before and after changing one setting in the
  monitor's on-screen menu;
* finding the vendor enable command (`EB` = `A1`, section 1) and the list of
  codes Samsung uses by examining how Samsung's Windows software (Samsung
  Display Manager) talks to the monitor. No Samsung code or files are included
  in this project;
* testing every write on the real monitor, one at a time.

**Verified on:** Odyssey OLED G9 G93SD (EDID model `Odyssey G93SD`, product code
`0x772D`), firmware `1005.0`. Other models and firmware may differ. Reports from
other monitors are very welcome. Please open an issue with your model, firmware
and `odyssey-ctl raw` readings.

All values below are hexadecimal. "sh"/"sl" are the high and low bytes of the
16-bit VCP value; most settings live in "sl".

## 1. Enabling vendor control

Out of the box the monitor only answers standard MCCS codes. Samsung's extra
codes need **firmware with "LEMON" support** (on the G93SD, firmware 1003 did
not have it and 1005 does) and a **vendor enable command**:

| Step | Operation | Result |
|---|---|---|
| 1 | Set `EB` = `A1` | Vendor mode on |
| 2 | Get `EB` | Reads `A1` once enabled (`A0` before) |

After step 1, the capabilities string reports `model(LEMON23v3)` and lists the
extra codes (`2D 2F E0 E2 E3 E4 E8 EB ED EE EF F2 F8 F9 FA FC`, plus `0A`).
Send the enable command again after the monitor has been power-cycled.

`ddcutil` needs `--permit-unknown-feature` to write these codes.

## 2. General rules

* **Reads and writes often use different encodings.** For several codes, the
  value you read is a bit field describing the state, while the value you write
  is a *command*. Writing back a value you read is often silently ignored.
* **`FD` means "not available right now"**. For example, picture settings read
  `FD` while PIP/PBP or Eye Saver is on.
* **Invalid values are accepted silently.** The monitor does not reject
  out-of-range writes, and some put it in a confused state (see the warnings
  below). Only write values listed here.
* **Some changes make the monitor drop off DisplayPort for a moment**: entering
  or leaving PIP/PBP, changing the PIP/PBP sources, toggling FreeSync and
  switching input. For 1-10 seconds afterwards, reads can fail with I/O errors
  or return a stale reply to an earlier request, and further commands are
  ignored. Poll the value until it shows the change before sending more
  (simple changes take about 2-3 s; PIP to PBP takes about 10 s in total).
* The monitor keeps answering on the DisplayPort AUX channel while it shows a
  different input, and while the PC has the output disabled. So you can switch
  away and back from the PC.

## 3. Standard MCCS codes

| Code | Setting | Notes |
|---|---|---|
| `10` | Brightness | 0-50 on the G93SD |
| `12` | Contrast | 0-50 |
| `60` | Input source | `0F` DisplayPort 1, `11` HDMI 1, `12` HDMI 2 |
| `62` | Volume | 0-100 |
| `87` | Sharpness | |
| `DB` | Screen size (Game menu) | menu order: `0` Auto, `1` Wide, `2` 17" 4:3, `3` 19" 4:3, `4` 19" 16:10, `5` 21.5" 16:9, `6` 22" 16:10, `7` 23" 16:9, `8` 27" 16:9, `9` 29" 21:9 |
| `DC` | Display mode | mirrors picture mode (`2D`) |

## 4. Samsung codes

### 4.1 Picture mode: `2D`

Read and write use the same numbers, in on-screen menu order:

| Value | Mode | Value | Mode |
|---|---|---|---|
| `0` | Entertain | `5` | RTS |
| `1` | Graphic | `6` | FPS |
| `2` | Eco | `7` | Sports |
| `3` | Game Standard | `8` | Original |
| `4` | RPG | `9` | Custom |

> ⚠ `0A` is accepted, but the menu then shows "Off" and nothing is selected. Don't use it.

Reads `FD` while PIP/PBP or Eye Saver is on.

### 4.2 Eye Saver: `0A`

`0` off, `1` low, `2` high. **This reuses MCCS code `0A`, which the standard
defines as "Restore factory TV defaults".** On the G93SD in vendor mode, writing
it changes Eye Saver and does **not** reset anything. `ddcutil` refuses to read
it because the standard marks it write-only. A direct DDC read works.

### 4.3 Black Equalizer: `2F`

Values 1-10 (the monitor reports maximum 10). Reads `FD` when unavailable.

### 4.4 FreeSync: `F2`

Read: bit 0 = FreeSync on. The high nibble seems to reflect the input type
(`1x` DisplayPort, `0x` HDMI). Write `0` or `1`.

### 4.5 PIP/PBP mode, size and position: `E2`

**Read** (`sl` bit field; `sh` reads `35` on the G93SD):

| Bits | Meaning |
|---|---|
| 0 | on |
| 1-3 | layout: `0` PBP (equal halves), `1` wide left / thin right, `2` wide right / thin left, `7` PIP |
| 4 | PIP size: `0` small, `1` large |
| 6-7 | PIP position: `0` top-left, `1` top-right, `2` bottom-left, `3` bottom-right |

The layout, size and position are remembered while PIP/PBP is off. For example,
`8E` means off, PIP selected, small, bottom-left.

**Write**: commands, accepted only in certain states. Anything else is ignored.

| State | Command | Effect |
|---|---|---|
| off | `01` | turn on (last layout) |
| off | `02` | select split layout (PBP) |
| off | `10` | select PIP layout |
| split on | `03` / `04` / `05` | PBP / wide left / wide right |
| split on | `00` | off |
| PIP on | `00` | off |
| PIP on | `11` / `12` | size small / large |
| PIP on | `14` / `15` / `16` / `17` | position top-left / top-right / bottom-left / bottom-right |

So, to go from PIP to PBP: `00`, `02`, `01`, `03`. To go from a split layout to
PIP: `00`, `10`, `01`.

### 4.6 PIP/PBP sources: `E3`

PIP/PBP source numbers are **not** the MCCS input codes:

| Source | Number |
|---|---|
| HDMI 1 | `00` |
| HDMI 2 | `01` |
| DisplayPort 1 | `10` |

**Read:** `sh` = main/left picture, `sl` = sub/right picture.

**Write:** a command byte in `sh` with an argument in `sl`:

| Write | Effect |
|---|---|
| `00 ss` | set main/left source to `ss` |
| `01 ss` | set sub/right source to `ss` |
| `10 00` | swap main and sub |

> ⚠ Writing a source number that isn't in the table (e.g. `01 04`) is accepted and
> gives a confused state: both halves showed HDMI 1, and the menu had no source
> selected for one side.

### 4.7 PIP/PBP sound source: `E8`

`0` = main/left picture's audio, `1` = sub/right. Read and write.

### 4.8 Virtual Aim Point: `ED`, `EE`, `EF`

| Code | Use |
|---|---|
| `ED` | style: `0` off, `1`-`6` the six crosshairs (read/write). Writing `7` resets the position to the default and keeps the style ("Reset Position" in the on-screen menu) |
| `EE` | write to move one step: `0` up, `1` down, `2` left, `3` right |
| `EF` | read position: alternates between X and `2000 \| Y` on successive reads |

One step moves 2 units. Writing a position to `EF` directly is ignored.
Reads of `EE` cycle through four constant values whose meaning is unknown.

### 4.9 Infinity Lighting: `F8`, `F9`, `FA`

**`F8`:** read bit 0 = lighting on, bit 1 = CoreSync on. Writes are:

| Write | Effect |
|---|---|
| `00` / `01` | lighting off / on |
| `10` / `11` | CoreSync off / on |

**`F9`** effect: `0` Aurora, `1` Aurora Rotation, `2` Comet, `3` Static,
`4` Rainbow, `5` Breathing.

**`FA`** colour: index `0`-`47` into the on-screen 12x4 palette, left to right
then top to bottom (row 1 column 10 = `9`).

Effect and colour read `FD` while lighting or CoreSync makes them unavailable.

## 5. Not yet mapped

PIP/PBP screen ratio and contrast (per side), `E0`, `E1`, `E4`, `E5`, `E6`,
`E9`, `EC`, `F5`, `F7`, `FC`, `FE`. Samsung's Windows software also writes
`E7`, `F0`, `F1` and `F3`, which read back as unsupported on the G93SD.
Contributions welcome.
