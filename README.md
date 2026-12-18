# odyssey-ctl

Control Samsung Odyssey monitors from Linux: PIP/PBP, the source on each side,
picture mode, Eye Saver, FreeSync, virtual aim point, Infinity Lighting and more.
These are the settings Samsung only exposes through its Windows software.

It talks DDC/CI directly over `/dev/i2c-*`, so there is nothing to install
besides Python 3.10+. `ddcutil` is not required.

> **Status:** early. Verified on the **Odyssey OLED G9 (G93SD)** with firmware
> **1005**. Other Odyssey models with the same "LEMON" firmware protocol may work.
> Please report what you find. Not affiliated with or endorsed by Samsung.

**Smart Monitor models** (for example the Smart versions of the Odyssey OLED
G8/G9, the M-series and the Odyssey Ark) are untested. They run Samsung's
Tizen operating system, and according to Samsung's own documentation their
picture, game and PIP/PBP settings aren't controlled over DDC/CI the way they
are on regular models, so odyssey-ctl is unlikely to work with them. If you
have one, a report is still very welcome.

## Download

| | |
|---|---|
| **Flatpak, with automatic updates** (recommended) | [Install](https://cooties116.github.io/odyssey-ctl/io.github.cooties116.odyssey-ctl.flatpakref) (opens in Discover / GNOME Software) |
| **Flatpak file** (no automatic updates) | [odyssey-ctl.flatpak](https://github.com/cooties116/odyssey-ctl/releases/latest/download/odyssey-ctl.flatpak) (latest version) |
| **All versions and changelogs** | [Releases](https://github.com/cooties116/odyssey-ctl/releases) |

Before first use, the monitor needs a one-time I2C access setup on your PC: see
[Requirements](#requirements). Command-line installs and building it yourself
are under [Install](#install).

## Screenshots

<p>
<img src="docs/screenshots/tray-menu.png" alt="Tray menu" height="420">
<img src="docs/screenshots/settings-pbp.png" alt="Settings window: PBP / PIP tab" width="420">
</p>
<p>
<img src="docs/screenshots/settings-picture.png" alt="Settings window: Picture tab" width="420">
<img src="docs/screenshots/settings-lighting.png" alt="Settings window: Lighting tab" width="420">
</p>

## Example

```console
$ odyssey-ctl status
Odyssey G93SD on card1-DP-1
Input: dp
Brightness: 50
Contrast: 50
Mode: off
Picture: custom
Eye Saver: off
FreeSync: on

$ odyssey-ctl mode pbp          # split screen
$ odyssey-ctl right hdmi1       # right half shows HDMI 1
$ odyssey-ctl swap
$ odyssey-ctl sound right       # play audio from the right picture
$ odyssey-ctl mode pip
$ odyssey-ctl pip large
$ odyssey-ctl pip top-left
$ odyssey-ctl mode off
```

## Tray app

`odyssey-ctl-tray` puts an icon in the system tray with menus for PBP/PIP mode,
the source on each side, swap, sound, PIP window, input, picture mode, Eye
Saver, brightness, contrast, Black Equalizer, screen size, FreeSync and
Infinity Lighting. The current settings are
ticked. Settings that don't apply right now (for example sources while PBP/PIP
is off) are greyed out.

**Settings…** (or the application menu entry) opens a window with tabs for
Picture (sliders for brightness, contrast and Black Equalizer), PBP / PIP
(sources, swap, sound, PIP size and corner), Lighting (the 48-colour palette)
and Aim point (crosshair style and arrow buttons).

```sh
pip install --user '.[gui]'          # or: pipx install '.[gui]'
odyssey-ctl-tray                     # start it
odyssey-ctl-tray --launcher enable   # add "Odyssey monitor control" to the app menu
odyssey-ctl-tray --settings          # open the settings window
odyssey-ctl-tray --autostart enable  # start it at login (disable to undo)
odyssey-ctl-tray --demo              # try it without a monitor (simulated)
```

Only one copy runs at a time: launching it again opens the running app's menu.

Needs PySide6 (Qt 6) and a desktop with a system tray. KDE Plasma works out of
the box. GNOME needs the AppIndicator extension.

## Commands

Run a command without a value to show the current setting.

| Command | Values |
|---|---|
| `list` | show detected monitors |
| `status` | summary of the main settings |
| `input` | `dp`, `hdmi1`, `hdmi2` |
| `brightness`, `contrast`, `volume`, `sharpness` | percent `0`-`100`, or `+N` / `-N` |
| `mode` | `off`, `on`, `pbp`, `wide-left`, `wide-right`, `pip` |
| `pip` | `small`, `large`, `top-left`, `top-right`, `bottom-left`, `bottom-right` |
| `left` / `main`, `right` / `sub` | `dp`, `hdmi1`, `hdmi2` |
| `swap` | swap the two pictures |
| `sound` | `left`, `right` |
| `picture` | `entertain`, `graphic`, `eco`, `game-standard`, `rpg`, `rts`, `fps`, `sports`, `original`, `custom` |
| `eyesaver` | `off`, `low`, `high` |
| `blackeq` | `1`-`10` |
| `freesync` | `on`, `off` |
| `size` | `auto`, `wide`, `17-4:3`, `19-4:3`, `19-16:10`, `21.5-16:9`, `22-16:10`, `23-16:9`, `27-16:9`, `29-21:9` |
| `aim` | `off`, `1`-`6`, `reset`, or `up`/`down`/`left`/`right [steps]` |
| `light` | `on`, `off`, `coresync on\|off`, `effect NAME`, `colour N`, `colour ROW COL` |
| `profile` | `list`, `show NAME`, `save NAME`, `load NAME`, `delete NAME`, `rename OLD NEW` |
| `raw` | `raw CODE [VALUE]` (hex) for experiments |

Use `--bus N` to skip auto-detection, or `--display NAME` when more than one
Odyssey is connected.

## Profiles

Save the monitor's whole setup under a name and restore it later: PBP/PIP
layout and sources, input, picture mode, Eye Saver, brightness, contrast,
Black Equalizer, screen size, FreeSync, lighting and aim point.

```console
$ odyssey-ctl profile save "Work: laptop on the right"
$ odyssey-ctl profile load Gaming
$ odyssey-ctl profile list
Gaming               DP · FPS · 80%
Work: laptop on th…  PBP: DP | HDMI 1 · 80%
```

Profiles are also in the tray menu and on the settings window's Profiles tab.
They are stored in `~/.config/odyssey-ctl/profiles.json`. Restoring applies
settings in an order the monitor accepts (picture settings are locked during
PBP/PIP and Eye Saver) and skips anything that is already right.

## Requirements

1. **Monitor firmware with vendor control.** The G93SD needed firmware 1005.
   On 1003 the Samsung-specific settings are not available. Get the firmware
   from your model's Samsung support page. Use the file that matches your
   monitor's hardware revision exactly (e.g. `GGAB` vs `GGAA`).
2. **DDC/CI enabled** in the monitor's menu, if your model has that option.
3. **Access to the I2C devices.** Load the kernel module and give your user
   access:

   ```sh
   # load i2c-dev now and at every boot
   sudo modprobe i2c-dev
   echo i2c-dev | sudo tee /etc/modules-load.d/odyssey-ctl.conf

   # either: add yourself to the i2c group (Fedora, Arch, openSUSE...)
   sudo groupadd -f i2c && sudo usermod -aG i2c "$USER"   # then log out and back in
   # or: install the udev rule that grants access to the logged-in user
   sudo cp packaging/udev/60-odyssey-ctl.rules /etc/udev/rules.d/
   sudo udevadm control --reload && sudo udevadm trigger
   ```

   If `ddcutil detect` already works for your user, you are set.

## Install

### Flatpak (recommended)

```sh
flatpak install --user https://cooties116.github.io/odyssey-ctl/io.github.cooties116.odyssey-ctl.flatpakref
```

or open that link with Discover / GNOME Software. Updates then come with your
other Flatpak updates. A single `.flatpak` file is also attached to every
[release](https://github.com/cooties116/odyssey-ctl/releases)
(`flatpak install --user odyssey-ctl-X.Y.Z.flatpak`, no automatic updates).

The Flatpak adds "Odyssey monitor control" to the application menu, and the
tray menu's "Start at login" uses the desktop's Background portal. The I2C
setup below is still needed once, on the host. The Flatpak uses
`--device=all` because Flatpak has no narrower permission for `/dev/i2c-*`.
Profiles are kept in `~/.var/app/io.github.cooties116.odyssey-ctl/config/`.

To build it yourself:

```sh
flatpak run org.flatpak.Builder --user --install --force-clean \
    flatpak-build packaging/flatpak/io.github.cooties116.odyssey-ctl.yml
```

### pipx / pip

```sh
pipx install git+https://github.com/cooties116/odyssey-ctl
# or from a checkout:
pip install --user .
```

## How it works

Samsung's extra settings sit behind vendor-specific DDC/CI codes that need an
"enable" command first, and several of them use different encodings for reads
and writes. [docs/PROTOCOL.md](docs/PROTOCOL.md) documents every code, with the
quirks and the values that are known to cause trouble.

## Contributing

Reports from other Odyssey models are the most useful contribution. Run
`odyssey-ctl list`, then `odyssey-ctl raw` for each code in the protocol
document while changing the matching setting in the on-screen menu, and
open an issue with the results and your firmware version.

Run the tests (they use a simulated monitor, no hardware needed):

```sh
pip install -e '.[test]' && pytest
```

## How this was made

I'm not a programmer. I'm a G9 owner who moved to Linux and couldn't find any
way to control the monitor's PBP/PIP and other settings outside Samsung's
Windows software. I used an AI assistant (Claude) to learn how the monitor
works and to write this app. I did all the testing and confirmed every feature
on my own Odyssey OLED G9 (G93SD, firmware 1005).

Bug reports and reports from other Odyssey models are very welcome.

## Disclaimer

Use at your own risk. odyssey-ctl changes monitor settings through
undocumented vendor commands, and while everything here was tested on real
hardware, a different model or firmware may react differently.

Samsung and Odyssey are trademarks of Samsung Electronics Co., Ltd. This
project is not affiliated with or endorsed by Samsung.

## License

GPL-3.0-only. See [LICENSE](LICENSE).
