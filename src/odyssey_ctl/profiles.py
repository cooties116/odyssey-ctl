"""Saved monitor setups ("profiles").

A profile is a plain dict of setting -> value, stored as JSON in
$XDG_CONFIG_HOME/odyssey-ctl/profiles.json. Settings that were locked when
the profile was saved (e.g. picture mode during PBP) are stored as null and
left alone on restore.

Restoring has to respect the monitor's locks: picture settings can't change
while PIP/PBP or Eye Saver is on, and the aim point is unavailable during
PIP/PBP. So the order is: leave PIP/PBP if needed -> input -> picture
settings -> Eye Saver -> other settings -> aim point -> PIP/PBP and sources.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Callable

from .monitor import BRIGHTNESS, CONTRAST, Monitor, MonitorError

VERSION = 1


def store_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "odyssey-ctl" / "profiles.json"


def load_all(path: Path | None = None) -> dict[str, dict]:
    path = path or store_path()
    try:
        data = json.loads(path.read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise MonitorError(f"can't read profiles from {path}: {e}") from e
    return dict(data.get("profiles", {}))


def _write_all(profiles: dict[str, dict], path: Path | None = None) -> None:
    path = path or store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": VERSION, "profiles": profiles}, indent=2) + "\n")
    tmp.replace(path)


def save(name: str, settings: dict, path: Path | None = None) -> None:
    name = name.strip()
    if not name:
        raise MonitorError("profile name can't be empty")
    profiles = load_all(path)
    profiles[name] = settings
    _write_all(profiles, path)


def delete(name: str, path: Path | None = None) -> None:
    profiles = load_all(path)
    if name not in profiles:
        raise MonitorError(f"no profile named '{name}'")
    del profiles[name]
    _write_all(profiles, path)


def rename(old: str, new: str, path: Path | None = None) -> None:
    new = new.strip()
    profiles = load_all(path)
    if old not in profiles:
        raise MonitorError(f"no profile named '{old}'")
    if not new:
        raise MonitorError("profile name can't be empty")
    if new in profiles and new != old:
        raise MonitorError(f"a profile named '{new}' already exists")
    profiles = {(new if k == old else k): v for k, v in profiles.items()}
    _write_all(profiles, path)


# --------------------------------------------------------------------------

def capture(m: Monitor) -> dict:
    """Read the monitor's current setup."""
    mv = m.multiview()
    light = m.lighting()
    style, _, _ = m.aim()
    p = {
        "input": m.input(),
        "mode": mv.mode,
        "picture": m.picture_mode(),               # None if locked
        "eye_saver": m.eye_saver(),
        "brightness": m.percent(BRIGHTNESS),       # None if locked
        "contrast": m.percent(CONTRAST),
        "black_equalizer": m.black_equalizer(),
        "screen_size": m.screen_size(),
        "freesync": m.freesync(),
        "lighting": light["on"],
        "coresync": light["coresync"],
        "light_effect": light["effect"],
        "light_colour": light["colour"],
        "aim_style": None if mv.on else style,     # unavailable during PIP/PBP
    }
    if mv.on:
        p["main"], p["sub"] = m.sources()
        p["sound"] = m.sound_source()
    if mv.layout == "pip":
        p["pip_size"], p["pip_position"] = mv.pip_size, mv.pip_position
    return p


def describe(p: dict) -> str:
    """One-line summary, e.g. 'PBP: DisplayPort | HDMI 1 · Custom · 80%'."""
    names = {"dp": "DP", "hdmi1": "HDMI 1", "hdmi2": "HDMI 2"}
    if p.get("mode", "off") == "off":
        parts = [names.get(p.get("input"), p.get("input", "?"))]
    else:
        mode = {"pbp": "PBP", "wide-left": "PBP wide left", "wide-right": "PBP wide right",
                "pip": "PIP"}.get(p["mode"], p["mode"])
        parts = [f"{mode}: {names.get(p.get('main'), '?')} | {names.get(p.get('sub'), '?')}"]
    if p.get("picture"):
        parts.append(p["picture"].replace("-", " ").title().replace("Rpg", "RPG")
                     .replace("Rts", "RTS").replace("Fps", "FPS"))
    if p.get("eye_saver") not in (None, "off"):
        parts.append(f"Eye Saver {p['eye_saver']}")
    if p.get("brightness") is not None:
        parts.append(f"{p['brightness']}%")
    return " · ".join(parts)


def apply(m: Monitor, p: dict, progress: Callable[[str], None] | None = None) -> list[str]:
    """Restore a profile. Returns warnings for settings that could not be applied."""
    warnings: list[str] = []
    say = progress or (lambda _msg: None)

    def step(label: str, fn: Callable[[], None]) -> None:
        say(label)
        try:
            fn()
        except MonitorError as e:
            warnings.append(f"{label}: {e}")

    def want(key: str):
        return p.get(key)

    target_mode = want("mode") or "off"
    picture_keys = ("picture", "brightness", "contrast", "black_equalizer")
    needs_picture = any(want(k) is not None for k in picture_keys)
    needs_aim = want("aim_style") is not None

    # Picture settings and the aim point are locked during PIP/PBP.
    if m.multiview().on and (needs_picture or needs_aim or target_mode == "off"):
        step("PBP/PIP off", lambda: m.set_mode("off"))

    if want("input") and target_mode == "off":
        step("Input", lambda: m.set_input(want("input")))

    # Eye Saver locks picture settings: turn it off first, back on last.
    eye = want("eye_saver")
    if needs_picture and m.eye_saver() != "off":
        step("Eye Saver off", lambda: m.set_eye_saver("off"))
    if want("picture") and m.picture_mode() != want("picture"):
        step("Picture mode", lambda: m.set_picture_mode(want("picture")))
    for key, code, label in (("brightness", BRIGHTNESS, "Brightness"),
                             ("contrast", CONTRAST, "Contrast")):
        if want(key) is not None and m.percent(code) != want(key):
            step(label, lambda c=code, k=key: m.set_percent(c, want(k)))
    if want("black_equalizer") is not None and m.black_equalizer() != want("black_equalizer"):
        step("Black Equalizer", lambda: m.set_black_equalizer(want("black_equalizer")))
    if eye and m.eye_saver() != eye:
        step("Eye Saver", lambda: m.set_eye_saver(eye))

    if want("screen_size") and m.screen_size() != want("screen_size"):
        step("Screen size", lambda: m.set_screen_size(want("screen_size")))
    if want("freesync") is not None:
        step("FreeSync", lambda: m.set_freesync(want("freesync")))

    light = m.lighting()
    if want("lighting") is not None and light["on"] != want("lighting"):
        step("Lighting", lambda: m.set_lighting(want("lighting")))
    if want("coresync") is not None and light["coresync"] != want("coresync"):
        step("CoreSync", lambda: m.set_coresync(want("coresync")))
    if want("lighting") and not want("coresync"):
        if want("light_effect") and light["effect"] != want("light_effect"):
            step("Lighting effect", lambda: m.set_light_effect(want("light_effect")))
        if want("light_colour") is not None and light["colour"] != want("light_colour"):
            step("Lighting colour", lambda: m.set_light_colour(want("light_colour")))

    if needs_aim and m.aim()[0] != want("aim_style"):
        step("Aim point", lambda: m.set_aim_style(want("aim_style")))

    if target_mode != "off":
        step("PBP/PIP mode", lambda: m.set_mode(target_mode))
        main, sub = want("main"), want("sub")
        if main and sub:
            def sources() -> None:
                cur = m.sources()
                if cur == (sub, main):
                    m.swap()                 # one step, no duplicated picture
                    return
                # Saved layouts may intentionally duplicate a source.
                if cur[0] != main:
                    m.set_main_source(main, allow_duplicate=True)
                if m.sources()[1] != sub:
                    m.set_sub_source(sub, allow_duplicate=True)
            step("Sources", sources)
        if want("sound"):
            step("Sound", lambda: m.set_sound_source(want("sound")))
        if target_mode == "pip":
            if want("pip_size"):
                step("PIP size", lambda: m.set_pip_size(want("pip_size")))
            if want("pip_position"):
                step("PIP position", lambda: m.set_pip_position(want("pip_position")))
    return warnings
