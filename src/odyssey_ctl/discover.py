"""Find connected monitors and the I2C bus that carries DDC/CI for each.

Uses /sys/class/drm: each connector exposes its EDID, and either an I2C
adapter as a child (DisplayPort AUX, e.g. card1-DP-1/i2c-9) or a 'ddc'
symlink (HDMI/DVI). For DisplayPort the AUX adapter is the one that works.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

DRM = Path("/sys/class/drm")


@dataclass(frozen=True)
class Display:
    connector: str          # e.g. "card1-DP-1"
    i2c_bus: int            # N in /dev/i2c-N
    manufacturer: str       # 3-letter PNP id, e.g. "SAM"
    model: str              # EDID monitor name, e.g. "Odyssey G93SD"
    serial: str             # EDID serial string ('' if absent)

    @property
    def device(self) -> str:
        return f"/dev/i2c-{self.i2c_bus}"

    @property
    def is_samsung_odyssey(self) -> bool:
        return self.manufacturer == "SAM" and self.model.lower().startswith("odyssey")


def parse_edid(edid: bytes) -> tuple[str, str, str]:
    """Return (manufacturer, model name, serial string) from a base EDID block."""
    if len(edid) < 128 or edid[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return "", "", ""
    m = (edid[8] << 8) | edid[9]
    mfg = "".join(chr(((m >> s) & 0x1F) + 64) for s in (10, 5, 0))
    model = serial = ""
    for i in range(4):
        d = edid[54 + 18 * i: 72 + 18 * i]
        if d[:3] == b"\x00\x00\x00":
            text = d[5:18].split(b"\n")[0].decode("ascii", "replace").strip()
            if d[3] == 0xFC:
                model = text
            elif d[3] == 0xFF:
                serial = text
    return mfg, model, serial


def _connector_buses(conn: Path) -> list[int]:
    buses = []
    # Child adapters first (DisplayPort AUX channel).
    for child in sorted(conn.glob("i2c-*")):
        mt = re.fullmatch(r"i2c-(\d+)", child.name)
        if mt:
            buses.append(int(mt.group(1)))
    ddc = conn / "ddc"
    if ddc.exists():
        mt = re.search(r"i2c-(\d+)$", os.path.realpath(ddc))
        if mt and int(mt.group(1)) not in buses:
            buses.append(int(mt.group(1)))
    return buses


def list_displays(drm: Path = DRM) -> list[Display]:
    out = []
    for conn in sorted(drm.glob("card*-*")):
        try:
            if (conn / "status").read_text().strip() != "connected":
                continue
            edid = (conn / "edid").read_bytes()
        except OSError:
            continue
        mfg, model, serial = parse_edid(edid)
        buses = _connector_buses(conn)
        if mfg and buses:
            out.append(Display(conn.name, buses[0], mfg, model, serial))
    return out


def find_odyssey(drm: Path = DRM, model: str | None = None) -> list[Display]:
    found = [d for d in list_displays(drm) if d.is_samsung_odyssey]
    if model:
        found = [d for d in found if model.lower() in d.model.lower()]
    return found
