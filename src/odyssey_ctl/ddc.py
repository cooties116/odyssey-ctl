"""Minimal DDC/CI transport over a Linux /dev/i2c-N device.

Only the two VCP operations this project needs are implemented:
"Get VCP Feature" and "Set VCP Feature" (MCCS / DDC/CI 1.1).
"""

from __future__ import annotations

import fcntl
import os
import time
from dataclasses import dataclass

I2C_SLAVE = 0x0703
DDC_ADDR = 0x37          # DDC/CI device address (7-bit)
HOST_ADDR = 0x51         # source address used by the host
DEST_ADDR_W = 0x6E       # 0x37 << 1, used in the host->monitor checksum
DEST_ADDR_R = 0x50       # virtual address used in the monitor->host checksum

# Timings from the DDC/CI spec, with some margin for slow monitors.
REPLY_DELAY = 0.05
WRITE_DELAY = 0.06
RETRY_DELAY = 0.1


class DDCError(Exception):
    """A DDC/CI exchange failed."""


class UnsupportedFeature(DDCError):
    """The monitor said it does not support this VCP code."""


@dataclass(frozen=True)
class VCPValue:
    code: int
    current: int   # 16-bit: (sh << 8) | sl
    maximum: int   # 16-bit: (mh << 8) | ml

    @property
    def sl(self) -> int:
        return self.current & 0xFF

    @property
    def sh(self) -> int:
        return self.current >> 8


def _xor(data: bytes, start: int) -> int:
    chk = start
    for b in data:
        chk ^= b
    return chk


def encode_get(code: int) -> bytes:
    msg = bytes([HOST_ADDR, 0x82, 0x01, code & 0xFF])
    return msg + bytes([_xor(msg, DEST_ADDR_W)])


def encode_set(code: int, value: int) -> bytes:
    if not 0 <= value <= 0xFFFF:
        raise ValueError(f"VCP value out of range: {value}")
    msg = bytes([HOST_ADDR, 0x84, 0x03, code & 0xFF, value >> 8, value & 0xFF])
    return msg + bytes([_xor(msg, DEST_ADDR_W)])


def decode_get_reply(code: int, reply: bytes) -> VCPValue:
    """Parse an 11-byte 'Get VCP Feature' reply."""
    if len(reply) < 11:
        raise DDCError(f"short reply: {reply.hex(' ')}")
    r = reply[:11]
    if r[1] != 0x88 or r[2] != 0x02:
        raise DDCError(f"unexpected reply: {r.hex(' ')}")
    if _xor(r[:10], DEST_ADDR_R) != r[10]:
        raise DDCError(f"bad checksum: {r.hex(' ')}")
    if r[4] != code:
        raise DDCError(f"reply for 0x{r[4]:02X}, expected 0x{code:02X}")
    if r[3] != 0x00:
        raise UnsupportedFeature(f"VCP 0x{code:02X} unsupported")
    return VCPValue(code, (r[8] << 8) | r[9], (r[6] << 8) | r[7])


class Transport:
    """Interface used by the monitor classes (lets tests substitute a fake)."""

    def reopen(self) -> None:
        pass

    def get(self, code: int) -> VCPValue:  # pragma: no cover - interface
        raise NotImplementedError

    def set(self, code: int, value: int) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def close(self) -> None:
        pass


class I2CTransport(Transport):
    def __init__(self, device: str, retries: int = 3):
        self.device = device
        self.retries = retries
        try:
            self._fd = os.open(device, os.O_RDWR)
        except PermissionError as e:
            raise DDCError(
                f"no permission to open {device}. One-time setup: add yourself to the "
                "'i2c' group (sudo usermod -aG i2c $USER, then log out and in) or install "
                "the udev rule from the project page"
            ) from e
        except FileNotFoundError as e:
            raise DDCError(
                f"{device} doesn't exist: the i2c-dev kernel module isn't loaded. "
                "Load it with 'sudo modprobe i2c-dev' (and add i2c-dev to "
                "/etc/modules-load.d/ to load it at boot)"
            ) from e
        fcntl.ioctl(self._fd, I2C_SLAVE, DDC_ADDR)

    def reopen(self) -> None:
        """Reopen the device, e.g. after the monitor re-connected (mode changes do this)."""
        self.close()
        self._fd = os.open(self.device, os.O_RDWR)
        fcntl.ioctl(self._fd, I2C_SLAVE, DDC_ADDR)

    def get(self, code: int) -> VCPValue:
        last: Exception | None = None
        for _ in range(self.retries):
            try:
                os.write(self._fd, encode_get(code))
                time.sleep(REPLY_DELAY)
                return decode_get_reply(code, os.read(self._fd, 11))
            except UnsupportedFeature:
                raise
            except (OSError, DDCError) as e:
                last = e
                time.sleep(RETRY_DELAY)
        raise DDCError(f"get 0x{code:02X} failed on {self.device}: {last}")

    def set(self, code: int, value: int) -> None:
        last: Exception | None = None
        for _ in range(self.retries):
            try:
                os.write(self._fd, encode_set(code, value))
                time.sleep(WRITE_DELAY)
                return
            except OSError as e:
                last = e
                time.sleep(RETRY_DELAY)
        raise DDCError(f"set 0x{code:02X} failed on {self.device}: {last}")

    def close(self) -> None:
        if self._fd >= 0:
            os.close(self._fd)
            self._fd = -1

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
