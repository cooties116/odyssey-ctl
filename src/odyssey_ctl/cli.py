"""odyssey-ctl command line interface."""

from __future__ import annotations

import argparse
import sys
import time

from . import __version__
from .ddc import DDCError, I2CTransport, UnsupportedFeature
from .discover import find_odyssey, list_displays
from .monitor import (BRIGHTNESS, CONTRAST, EYE_SAVER_LEVELS, INPUTS, LIGHT_EFFECTS,
                      MV_SOURCES, PICTURE_MODES, PIP_POSITIONS, PIP_SIZES, SCREEN_SIZES,
                      SHARPNESS, VOLUME, Monitor, MonitorError)

ONOFF = ["on", "off"]


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="odyssey-ctl",
        description="Control Samsung Odyssey monitors over DDC/CI. "
                    "Commands without a value show the current setting.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("-b", "--bus", type=int, help="I2C bus number (default: auto-detect)")
    p.add_argument("-d", "--display", help="connector or model to pick when several are found")
    sub = p.add_subparsers(dest="cmd", metavar="COMMAND")

    def cmd(name, help_, *aliases):
        return sub.add_parser(name, help=help_, aliases=list(aliases))

    cmd("list", "list detected monitors")
    cmd("status", "show the main settings")
    cmd("input", "input source").add_argument("value", nargs="?", choices=list(INPUTS))
    for name in ("brightness", "contrast", "volume", "sharpness"):
        cmd(name, f"{name} in percent (e.g. 80, +10, -10)").add_argument("value", nargs="?")

    cmd("mode", "PIP/PBP mode").add_argument(
        "value", nargs="?", choices=["off", "on", "pbp", "wide-left", "wide-right", "pip"])
    pip = cmd("pip", "PIP window size or position")
    pip.add_argument("value", choices=PIP_SIZES + PIP_POSITIONS)
    for name, help_ in (("left", "left/main picture source"), ("right", "right/sub picture source")):
        side = cmd(name, help_, {"left": "main", "right": "sub"}[name])
        side.add_argument("value", nargs="?", choices=list(MV_SOURCES))
        side.add_argument("--allow-duplicate", action="store_true",
                          help="allow the same source on both sides (duplicated picture)")
    cmd("swap", "swap the two pictures")
    cmd("sound", "which picture's audio plays").add_argument(
        "value", nargs="?", choices=["left", "right", "main", "sub", "1", "2"])

    cmd("picture", "picture mode").add_argument("value", nargs="?", choices=PICTURE_MODES)
    cmd("eyesaver", "Eye Saver mode").add_argument("value", nargs="?", choices=EYE_SAVER_LEVELS)
    cmd("blackeq", "Black Equalizer 1-10").add_argument("value", nargs="?", type=int)
    cmd("freesync", "FreeSync / Adaptive-Sync").add_argument("value", nargs="?", choices=ONOFF)
    cmd("size", "screen size (aspect)").add_argument("value", nargs="?", choices=SCREEN_SIZES)

    aim = cmd("aim", "virtual aim point: off, 1-6, reset, or up/down/left/right [steps]")
    aim.add_argument("value", nargs="?")
    aim.add_argument("steps", nargs="?", type=int, default=1)

    light = cmd("light", "Infinity Lighting")
    light.add_argument("what", nargs="?",
                       choices=["on", "off", "coresync", "effect", "colour", "color"])
    light.add_argument("args", nargs="*")

    prof = cmd("profile", "saved setups: list, show NAME, save NAME, load NAME, "
                          "delete NAME, rename OLD NEW")
    prof.add_argument("action", nargs="?", default="list",
                      choices=["list", "show", "save", "load", "delete", "rename"])
    prof.add_argument("names", nargs="*")

    raw = cmd("raw", "read or write any VCP code (hex), e.g. 'raw e2' or 'raw e2 03'")
    raw.add_argument("code")
    raw.add_argument("value", nargs="?")
    return p


def _open(args) -> tuple[Monitor, str]:
    if args.bus is not None:
        dev = f"/dev/i2c-{args.bus}"
        return Monitor(I2CTransport(dev)), dev
    # A monitor that just changed PIP/PBP mode disappears for a few seconds.
    deadline = time.monotonic() + 10
    found = find_odyssey()
    while not found and time.monotonic() < deadline:
        time.sleep(0.5)
        found = find_odyssey()
    if args.display:
        found = [d for d in found
                 if args.display == d.connector or args.display.lower() in d.model.lower()]
    if not found:
        raise MonitorError("no Samsung Odyssey monitor found (try 'odyssey-ctl list' or --bus N)")
    if len(found) > 1:
        names = ", ".join(f"{d.connector} ({d.model})" for d in found)
        raise MonitorError(f"several monitors found, pick one with --display: {names}")
    d = found[0]
    return Monitor(I2CTransport(d.device)), f"{d.model} on {d.connector}"


def _level(m: Monitor, code: int, label: str, value: str | None) -> None:
    """Levels in percent; '+N'/'-N' are relative (percentage points)."""
    if value is not None:
        value = value.rstrip("%")
        if value[0] in "+-":
            cur = m.percent(code)
            if cur is None:
                raise MonitorError(f"{label.lower()} is locked (Eye Saver or PIP/PBP on)")
            new = max(0, min(100, cur + int(value)))
        else:
            new = int(value)
        m.set_percent(code, new)
    pct = m.percent(code)
    print(f"{label}: {'unavailable' if pct is None else f'{pct}%'}")


def _show_mode(m: Monitor) -> None:
    mv = m.multiview()
    extra = f" ({mv.pip_size}, {mv.pip_position})" if mv.on and mv.layout == "pip" else ""
    print(f"Mode: {mv.mode}{extra}")


def _status(m: Monitor) -> None:
    print(f"Input: {m.input()}")
    for code, label in ((BRIGHTNESS, "Brightness"), (CONTRAST, "Contrast")):
        pct = m.percent(code)
        print(f"{label}: {'unavailable' if pct is None else f'{pct}%'}")
    _show_mode(m)
    if m.multiview().on:
        left, right = m.sources()
        print(f"Left/main: {left}  Right/sub: {right}  Sound: {m.sound_source()}")
    print(f"Picture: {m.picture_mode() or 'unavailable'}")
    print(f"Eye Saver: {m.eye_saver()}")
    print(f"FreeSync: {'on' if m.freesync() else 'off'}")


def _profile(args) -> None:
    from . import profiles
    act, names = args.action, args.names
    need = {"show": 1, "save": 1, "load": 1, "delete": 1, "rename": 2}.get(act, 0)
    if len(names) != need:
        raise MonitorError(f"profile {act} needs {need} name(s)" if need
                           else "profile list takes no names")
    if act == "list":
        saved = profiles.load_all()
        if not saved:
            print("No profiles yet. Save one with: odyssey-ctl profile save NAME")
        for name, p in saved.items():
            print(f"{name:20} {profiles.describe(p)}")
        return
    if act == "delete":
        profiles.delete(names[0])
        print(f"Deleted profile '{names[0]}'")
        return
    if act == "rename":
        profiles.rename(*names)
        print(f"Renamed '{names[0]}' to '{names[1]}'")
        return
    if act == "show":
        p = profiles.load_all().get(names[0])
        if p is None:
            raise MonitorError(f"no profile named '{names[0]}'")
        for k, v in p.items():
            print(f"{k:16} {v}")
        return
    m, where = _open(args)
    if act == "save":
        p = profiles.capture(m)
        profiles.save(names[0], p)
        print(f"Saved profile '{names[0]}': {profiles.describe(p)}")
    else:
        p = profiles.load_all().get(names[0])
        if p is None:
            raise MonitorError(f"no profile named '{names[0]}'")
        warnings = profiles.apply(m, p, progress=lambda s: print(f"  {s}…", flush=True))
        for w in warnings:
            print(f"  warning: {w}", file=sys.stderr)
        print(f"Restored profile '{names[0]}'" + (" with warnings" if warnings else ""))


def run(args) -> None:
    if args.cmd == "profile":
        _profile(args)
        return
    if args.cmd in (None, "list"):
        if args.cmd is None:
            _parser().print_help()
            return
        for d in list_displays():
            tag = "  <- supported" if d.is_samsung_odyssey else ""
            print(f"{d.connector:16} /dev/i2c-{d.i2c_bus:<3} {d.manufacturer} {d.model}{tag}")
        return

    m, where = _open(args)
    c, v = args.cmd, getattr(args, "value", None)

    if c == "status":
        print(where)
        _status(m)
    elif c == "input":
        if v:
            m.set_input(v)   # monitor keeps answering on this cable after switching
        print(f"Input: {m.input()}")
    elif c in ("brightness", "contrast", "volume", "sharpness"):
        code = {"brightness": BRIGHTNESS, "contrast": CONTRAST,
                "volume": VOLUME, "sharpness": SHARPNESS}[c]
        _level(m, code, c.capitalize(), v)
    elif c == "mode":
        if v:
            m.set_mode(v)
        _show_mode(m)
    elif c == "pip":
        (m.set_pip_size if v in PIP_SIZES else m.set_pip_position)(v)
        _show_mode(m)
    elif c in ("left", "main", "right", "sub"):
        if v:
            setter = m.set_main_source if c in ("left", "main") else m.set_sub_source
            try:
                setter(v, allow_duplicate=args.allow_duplicate)
            except MonitorError as e:
                raise MonitorError(f"{e}. Use 'odyssey-ctl swap' to swap the pictures, or "
                                   "--allow-duplicate to show it on both sides") from e
            if args.allow_duplicate and m.sources()[0] == m.sources()[1]:
                print("Note: the same source is now on both sides (not standard behaviour)")
        left, right = m.sources()
        print(f"Left/main: {left}  Right/sub: {right}")
    elif c == "swap":
        m.swap()
        left, right = m.sources()
        print(f"Left/main: {left}  Right/sub: {right}")
    elif c == "sound":
        if v:
            m.set_sound_source(v)
        print(f"Sound: {m.sound_source()}")
    elif c == "picture":
        if v:
            m.set_picture_mode(v)
        print(f"Picture: {m.picture_mode() or 'unavailable (Eye Saver or PIP/PBP on)'}")
    elif c == "eyesaver":
        if v:
            m.set_eye_saver(v)
        print(f"Eye Saver: {m.eye_saver()}")
    elif c == "blackeq":
        if v is not None:
            m.set_black_equalizer(v)
        be = m.black_equalizer()
        print(f"Black Equalizer: {be if be is not None else 'unavailable'}")
    elif c == "freesync":
        if v:
            m.set_freesync(v == "on")
        print(f"FreeSync: {'on' if m.freesync() else 'off'}")
    elif c == "size":
        if v:
            m.set_screen_size(v)
        print(f"Screen size: {m.screen_size()}")
    elif c == "aim":
        if v in ("up", "down", "left", "right"):
            m.move_aim(v, args.steps)
        elif v == "off":
            m.set_aim_style(0)
        elif v == "reset":
            m.reset_aim()
        elif v is not None:
            if not v.isdigit():
                raise MonitorError("aim: off, 1-6, reset, or up/down/left/right [steps]")
            m.set_aim_style(int(v))
        style, x, y = m.aim()
        print("Aim point: off" if style == 0 else f"Aim point: style {style} (x={x}, y={y})")
    elif c == "light":
        _light(m, args.what, args.args)
    elif c == "raw":
        code = int(args.code, 16)
        if args.value is not None:
            m.set(code, int(args.value, 16))
        r = m.get(code)
        print(f"0x{code:02X}: current 0x{r.current:04X} ({r.current}), max 0x{r.maximum:04X}")


def _light(m: Monitor, what: str | None, rest: list[str]) -> None:
    if what in ("on", "off"):
        m.set_lighting(what == "on")
    elif what == "coresync":
        if not rest or rest[0] not in ONOFF:
            raise MonitorError("light coresync on|off")
        m.set_coresync(rest[0] == "on")
    elif what == "effect":
        if not rest:
            raise MonitorError(f"light effect {'|'.join(LIGHT_EFFECTS)}")
        m.set_light_effect(rest[0])
    elif what in ("colour", "color"):
        if len(rest) == 2:   # row (1-4) and column (1-12) in the on-screen palette
            row, col = int(rest[0]), int(rest[1])
            if not (1 <= row <= 4 and 1 <= col <= 12):
                raise MonitorError("light colour ROW(1-4) COL(1-12)")
            m.set_light_colour((row - 1) * 12 + col - 1)
        elif len(rest) == 1:
            m.set_light_colour(int(rest[0]))
        else:
            raise MonitorError("light colour N (0-47) or light colour ROW COL")
    s = m.lighting()
    if not s["on"]:
        print(f"Lighting: off (CoreSync {'on' if s['coresync'] else 'off'})")
    elif s["coresync"]:
        print("Lighting: on, CoreSync on")
    else:
        col = s["colour"]
        colour = "n/a" if col is None else f"{col} (row {col // 12 + 1}, column {col % 12 + 1})"
        print(f"Lighting: on, effect {s['effect']}, colour {colour}")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        run(args)
    except UnsupportedFeature as e:
        print(f"odyssey-ctl: {e}", file=sys.stderr)
        return 2
    except (MonitorError, DDCError, ValueError) as e:
        print(f"odyssey-ctl: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
