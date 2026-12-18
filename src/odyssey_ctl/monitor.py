"""High-level control of Samsung Odyssey monitors with "LEMON" firmware.

See docs/PROTOCOL.md for how each code was identified. Everything here was
verified on an Odyssey OLED G9 (G93SD), firmware 1005. Other models may
differ; unknown values are reported, never guessed.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .ddc import DDCError, Transport, VCPValue

UNAVAILABLE = 0xFD   # value read while a feature is locked (e.g. picture mode during PBP)

# --- Standard MCCS codes -----------------------------------------------------
BRIGHTNESS, CONTRAST, SHARPNESS, VOLUME = 0x10, 0x12, 0x87, 0x62
INPUT_SOURCE = 0x60
SCREEN_SIZE = 0xDB

INPUTS = {"dp": 0x0F, "hdmi1": 0x11, "hdmi2": 0x12}

SCREEN_SIZES = ["auto", "wide", "17-4:3", "19-4:3", "19-16:10", "21.5-16:9",
                "22-16:10", "23-16:9", "27-16:9", "29-21:9"]

# --- Samsung vendor codes ----------------------------------------------------
SAMSUNG_ENABLE = 0xEB      # write 0xA1 to enable vendor control ("LEMON" mode)
EYE_SAVER = 0x0A           # 0 off, 1 low, 2 high (reuses MCCS "factory reset" code!)
PICTURE_MODE = 0x2D
BLACK_EQUALIZER = 0x2F
MULTIVIEW = 0xE2           # PIP/PBP mode, size, position
MULTIVIEW_SOURCES = 0xE3   # main/sub sources
MULTIVIEW_SOUND = 0xE8     # which picture's audio plays
AIM_STYLE = 0xED           # 0 off, 1-6 styles; writing 7 resets the position
AIM_MOVE = 0xEE
AIM_POSITION = 0xEF
FREESYNC = 0xF2
LIGHT = 0xF8
LIGHT_EFFECT = 0xF9
LIGHT_COLOUR = 0xFA

PICTURE_MODES = ["entertain", "graphic", "eco", "game-standard", "rpg", "rts",
                 "fps", "sports", "original", "custom"]
EYE_SAVER_LEVELS = ["off", "low", "high"]
LIGHT_EFFECTS = ["aurora", "aurora-rotation", "comet", "static", "rainbow", "breathing"]

# Multiview (0xE2). Reads are bit fields; writes are commands.
LAYOUTS = {0: "pbp", 1: "wide-left", 2: "wide-right", 7: "pip"}
PIP_POSITIONS = ["top-left", "top-right", "bottom-left", "bottom-right"]
PIP_SIZES = ["small", "large"]
MV_OFF, MV_ON, MV_SELECT_SPLIT, MV_SELECT_PIP = 0x00, 0x01, 0x02, 0x10
MV_SPLIT_CMDS = {"pbp": 0x03, "wide-left": 0x04, "wide-right": 0x05}
MV_PIP_SIZE_CMDS = {"small": 0x11, "large": 0x12}
MV_PIP_POS_CMDS = {p: 0x14 + i for i, p in enumerate(PIP_POSITIONS)}

# Multiview sources (0xE3): source numbers differ from MCCS input codes.
MV_SOURCES = {"hdmi1": 0x00, "hdmi2": 0x01, "dp": 0x10}
MV_SET_MAIN, MV_SET_SUB, MV_SWAP = 0x0000, 0x0100, 0x1000

AIM_DIRECTIONS = {"up": 0, "down": 1, "left": 2, "right": 3}

MODE_TIMEOUT = 15.0  # max seconds to wait for a multiview change to show up
MODE_SETTLE = 1.0    # pause after a change before sending the next command
POLL = 0.5   # seconds between state reads while waiting


class MonitorError(Exception):
    pass


@dataclass(frozen=True)
class Multiview:
    on: bool
    layout: str          # pbp / wide-left / wide-right / pip / unknown(N)
    pip_size: str
    pip_position: str

    @classmethod
    def decode(cls, sl: int) -> "Multiview":
        lay = (sl >> 1) & 7
        return cls(bool(sl & 1), LAYOUTS.get(lay, f"unknown({lay})"),
                   PIP_SIZES[(sl >> 4) & 1], PIP_POSITIONS[(sl >> 6) & 3])

    @property
    def mode(self) -> str:
        return self.layout if self.on else "off"


def _name(table: dict[str, int], value: int) -> str:
    for k, v in table.items():
        if v == value:
            return k
    return f"0x{value:02X}"


def _lookup(table, name: str, what: str) -> int:
    key = name.lower()
    if isinstance(table, dict):
        if key in table:
            return table[key]
        choices = table
    else:
        if key in table:
            return table.index(key)
        choices = table
    raise MonitorError(f"unknown {what} '{name}'; choose from: {', '.join(choices)}")


class Monitor:
    def __init__(self, transport: Transport, settle: float = MODE_SETTLE,
                 timeout: float = MODE_TIMEOUT):
        self.t = transport
        self.settle = settle
        self.timeout = timeout
        self._enabled = False

    # -- helpers -------------------------------------------------------------
    def get(self, code: int) -> VCPValue:
        return self.t.get(code)

    def set(self, code: int, value: int) -> None:
        self.t.set(code, value)

    def enable_vendor(self) -> None:
        """Turn on Samsung's vendor control mode (required for 0xE0-0xFF codes)."""
        if self._enabled:
            return
        self.set(SAMSUNG_ENABLE, 0xA1)
        if self.get(SAMSUNG_ENABLE).sl != 0xA1:
            raise MonitorError("monitor did not enter Samsung control mode "
                               "(firmware too old? G93SD needs 1005 or newer)")
        self._enabled = True

    def _vendor_get(self, code: int) -> int:
        self.enable_vendor()
        return self.get(code).sl

    def _vendor_set(self, code: int, value: int) -> None:
        self.enable_vendor()
        self.set(code, value)

    # -- standard ------------------------------------------------------------
    def input(self) -> str:
        return _name(INPUTS, self.get(INPUT_SOURCE).sl)

    def set_input(self, name: str) -> None:
        code = _lookup(INPUTS, name, "input")
        before = self.get(INPUT_SOURCE).current
        if before & 0xFF == code:
            return
        self.set(INPUT_SOURCE, code)
        # The monitor keeps answering on this cable after switching away.
        self._wait_for(INPUT_SOURCE, before, f"input {name}")

    def level(self, code: int) -> VCPValue:
        return self.get(code)

    def set_level(self, code: int, value: int) -> None:
        mx = self.get(code).maximum
        if not 0 <= value <= mx:
            raise MonitorError(f"value must be 0-{mx}")
        self.set(code, value)

    # Percent helpers: the G93SD's brightness/contrast run 0-50, but people
    # think in 0-100%. None means the setting is locked (reads 0xFD).
    def percent(self, code: int) -> int | None:
        v = self.get(code)
        if v.maximum == 0 or v.current > v.maximum:
            return None
        return round(v.current * 100 / v.maximum)

    def set_percent(self, code: int, pct: int) -> None:
        if not 0 <= pct <= 100:
            raise MonitorError("percent must be 0-100")
        v = self.get(code)
        if v.current > v.maximum:
            raise MonitorError("setting is locked (Eye Saver or PIP/PBP on)")
        self.set(code, round(pct * v.maximum / 100))

    def screen_size(self) -> str:
        v = self.get(SCREEN_SIZE).sl
        return SCREEN_SIZES[v] if v < len(SCREEN_SIZES) else f"unknown({v})"

    def set_screen_size(self, name: str) -> None:
        self.set(SCREEN_SIZE, _lookup(SCREEN_SIZES, name, "screen size"))

    # -- picture -------------------------------------------------------------
    def picture_mode(self) -> str | None:
        v = self._vendor_get(PICTURE_MODE)
        if v == UNAVAILABLE:
            return None
        return PICTURE_MODES[v] if v < len(PICTURE_MODES) else f"unknown({v})"

    def set_picture_mode(self, name: str) -> None:
        self._vendor_set(PICTURE_MODE, _lookup(PICTURE_MODES, name, "picture mode"))

    def eye_saver(self) -> str:
        v = self._vendor_get(EYE_SAVER)
        return EYE_SAVER_LEVELS[v] if v < 3 else f"unknown({v})"

    def set_eye_saver(self, level: str) -> None:
        self._vendor_set(EYE_SAVER, _lookup(EYE_SAVER_LEVELS, level, "eye saver level"))

    def black_equalizer(self) -> int | None:
        v = self._vendor_get(BLACK_EQUALIZER)
        return None if v == UNAVAILABLE else v

    def set_black_equalizer(self, value: int) -> None:
        if not 1 <= value <= 10:
            raise MonitorError("black equalizer must be 1-10")
        self._vendor_set(BLACK_EQUALIZER, value)

    def freesync(self) -> bool:
        return bool(self._vendor_get(FREESYNC) & 1)

    def set_freesync(self, on: bool) -> None:
        # Toggling FreeSync re-trains the DisplayPort link, so wait it out.
        self.enable_vendor()
        before = self.get(FREESYNC).current
        if bool(before & 1) == on:
            return
        self.set(FREESYNC, 1 if on else 0)
        self._wait_for(FREESYNC, before, "FreeSync change")

    # -- PIP / PBP -----------------------------------------------------------
    def multiview(self) -> Multiview:
        return Multiview.decode(self._vendor_get(MULTIVIEW))

    def _wait_for(self, code: int, before: int, what: str) -> None:
        """Poll `code` until its value differs from `before`.

        While the monitor re-syncs after a PIP/PBP or source change it can drop
        off DisplayPort or answer with stale replies; treat those as "busy".
        """
        deadline = time.monotonic() + self.timeout
        while time.monotonic() < deadline:
            time.sleep(POLL)
            try:
                if self.get(code).current != before:
                    break
            except (DDCError, OSError):
                self._enabled = False
                try:
                    self.t.reopen()
                except OSError:
                    pass
        else:
            raise MonitorError(f"monitor did not apply {what}")
        time.sleep(self.settle)
        self.enable_vendor()   # re-enable in case a reconnect reset vendor mode

    def _mv(self, cmd: int) -> None:
        """Send a multiview command and wait until the monitor reports the change.

        Some transitions (e.g. split screen -> off) take several seconds, and
        the monitor ignores further commands until it has finished.
        """
        self.enable_vendor()
        before = self.get(MULTIVIEW).current
        self.set(MULTIVIEW, cmd)
        self._wait_for(MULTIVIEW, before, f"PIP/PBP command 0x{cmd:02X}")

    def set_mode(self, mode: str) -> Multiview:
        """Switch to off/on/pbp/wide-left/wide-right/pip.

        The monitor only accepts some commands in some states, so this reads
        the current state and sends the shortest working sequence.
        """
        mode = mode.lower()
        cur = self.multiview()
        if mode == "off":
            if cur.on:
                self._mv(MV_OFF)
        elif mode == "on":
            if not cur.on:
                self._mv(MV_ON)
        elif mode in MV_SPLIT_CMDS:
            if cur.layout == "pip":
                if cur.on:
                    self._mv(MV_OFF)
                self._mv(MV_SELECT_SPLIT)
                self._mv(MV_ON)
            elif not cur.on:
                self._mv(MV_ON)
            if self.multiview().layout != mode:
                self._mv(MV_SPLIT_CMDS[mode])
        elif mode == "pip":
            if cur.layout != "pip":
                if cur.on:
                    self._mv(MV_OFF)
                self._mv(MV_SELECT_PIP)
            if not self.multiview().on:
                self._mv(MV_ON)
        else:
            raise MonitorError("mode must be off, on, pbp, wide-left, wide-right or pip")
        return self.multiview()

    def set_pip_size(self, size: str) -> None:
        cmd = _lookup(MV_PIP_SIZE_CMDS, size, "PIP size")
        if self._require_pip().pip_size != size.lower():
            self._mv(cmd)

    def set_pip_position(self, position: str) -> None:
        cmd = _lookup(MV_PIP_POS_CMDS, position, "PIP position")
        if self._require_pip().pip_position != position.lower():
            self._mv(cmd)

    def _require_pip(self) -> Multiview:
        mv = self.multiview()
        if not (mv.on and mv.layout == "pip"):
            raise MonitorError("PIP must be on first (odyssey-ctl mode pip)")
        return mv

    def sources(self) -> tuple[str, str]:
        self.enable_vendor()
        v = self.get(MULTIVIEW_SOURCES)
        return _name(MV_SOURCES, v.sh), _name(MV_SOURCES, v.sl)

    def _source_cmd(self, value: int, what: str) -> None:
        self.enable_vendor()
        before = self.get(MULTIVIEW_SOURCES).current
        self.set(MULTIVIEW_SOURCES, value)
        self._wait_for(MULTIVIEW_SOURCES, before, what)

    def set_main_source(self, name: str, allow_duplicate: bool = False) -> None:
        self._set_side(0, name, allow_duplicate)

    def set_sub_source(self, name: str, allow_duplicate: bool = False) -> None:
        self._set_side(1, name, allow_duplicate)

    def _set_side(self, side: int, name: str, allow_duplicate: bool) -> None:
        # The monitor accepts the same source on both sides (a duplicated
        # picture); that's almost never what's wanted, so refuse by default.
        src = _lookup(MV_SOURCES, name, "source")
        name = name.lower()
        current = self.sources()
        if current[side] == name:
            return
        if current[1 - side] == name and not allow_duplicate:
            other = ("left/main", "right/sub")[1 - side]
            raise MonitorError(f"{name} is already on the {other} side")
        cmd = (MV_SET_MAIN, MV_SET_SUB)[side]
        self._source_cmd(cmd | src, f"{('main', 'sub')[side]} source {name}")

    def place_source(self, side: str, name: str) -> None:
        """Show `name` on `side` ("main"/"sub"); if it's on the other side, swap."""
        idx = 0 if side in ("main", "left") else 1
        if self.sources()[1 - idx] == name.lower():
            self.swap()
        else:
            self._set_side(idx, name, allow_duplicate=False)

    def swap(self) -> None:
        main, sub = self.sources()
        if main != sub:
            self._source_cmd(MV_SWAP, "swap")

    def sound_source(self) -> str:
        return "sub" if self._vendor_get(MULTIVIEW_SOUND) & 1 else "main"

    def set_sound_source(self, which: str) -> None:
        w = which.lower()
        if w not in ("main", "sub", "left", "right", "1", "2"):
            raise MonitorError("sound source must be main/left/1 or sub/right/2")
        self._vendor_set(MULTIVIEW_SOUND, 1 if w in ("sub", "right", "2") else 0)

    # -- virtual aim point ---------------------------------------------------
    def aim(self) -> tuple[int, int | None, int | None]:
        """Return (style, x, y). Style 0 = off. 0xEF alternates X and 0x2000|Y."""
        style = self._vendor_get(AIM_STYLE)
        x = y = None
        for _ in range(2):
            v = self.get(AIM_POSITION).current
            if v & 0x2000:
                y = v & 0x1FFF
            else:
                x = v
        return style, x, y

    def set_aim_style(self, style: int) -> None:
        if not 0 <= style <= 6:
            raise MonitorError("aim style must be 0 (off) to 6")
        self._vendor_set(AIM_STYLE, style)

    def reset_aim(self) -> None:
        """Move the aim point back to its default position (keeps the style)."""
        self._vendor_set(AIM_STYLE, 7)

    def move_aim(self, direction: str, steps: int = 1) -> None:
        d = _lookup(AIM_DIRECTIONS, direction, "direction")
        for _ in range(steps):
            self._vendor_set(AIM_MOVE, d)

    # -- lighting ------------------------------------------------------------
    def lighting(self) -> dict:
        f8 = self._vendor_get(LIGHT)
        eff = self.get(LIGHT_EFFECT).sl
        col = self.get(LIGHT_COLOUR).sl
        return {
            "on": bool(f8 & 1),
            "coresync": bool(f8 & 2),
            "effect": LIGHT_EFFECTS[eff] if eff < len(LIGHT_EFFECTS) else None,
            "colour": col if col <= 47 else None,
        }

    def set_lighting(self, on: bool) -> None:
        self._vendor_set(LIGHT, 1 if on else 0)

    def set_coresync(self, on: bool) -> None:
        self._vendor_set(LIGHT, 0x11 if on else 0x10)

    def set_light_effect(self, name: str) -> None:
        self._vendor_set(LIGHT_EFFECT, _lookup(LIGHT_EFFECTS, name, "effect"))

    def set_light_colour(self, index: int) -> None:
        """Colour from the on-screen 12x4 palette, 0-47, row by row."""
        if not 0 <= index <= 47:
            raise MonitorError("colour must be 0-47")
        self._vendor_set(LIGHT_COLOUR, index)
