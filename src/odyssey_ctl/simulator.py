"""A simulated Odyssey G93SD that mimics the behaviour observed on real hardware.

Used by the tests and by `odyssey-ctl-tray --demo`.
"""

from .ddc import Transport, UnsupportedFeature, VCPValue


class FakeOdyssey(Transport):
    def __init__(self):
        self.vendor = False
        self.writes: list[tuple[int, int]] = []
        # multiview: on, layout (0 pbp,1 wl,2 wr,7 pip), size bit, position
        self.mv_on, self.mv_layout, self.mv_size, self.mv_pos = False, 0, 0, 2
        self.main, self.sub = 0x10, 0x01
        self.aim_x, self.aim_y, self.aim_toggle = 852, 229, False
        self.regs = {0x60: 0x0F, 0x10: 50, 0x12: 50, 0x2D: 9, 0x0A: 0, 0x2F: 5,
                     0xF2: 0x11, 0xED: 0, 0xF8: 0x01, 0xF9: 3, 0xFA: 9, 0xE8: 0, 0xDB: 0}
        self.maxima = {0x10: 50, 0x12: 50, 0x2D: 10, 0x0A: 2, 0x2F: 10, 0xDB: 9}

    # --- reads ---
    def get(self, code):
        if code == 0xEB:
            return VCPValue(code, 0xA1 if self.vendor else 0xA0, 0xB1)
        if code >= 0xE0 and not self.vendor:
            raise UnsupportedFeature(hex(code))
        if code == 0xE2:
            sl = (self.mv_pos << 6) | (self.mv_size << 4) | (self.mv_layout << 1) | int(self.mv_on)
            return VCPValue(code, 0x3500 | sl, 0x7F)
        if code == 0xE3:
            return VCPValue(code, (self.main << 8) | self.sub, 0x5151)
        if code == 0xEF:
            self.aim_toggle = not self.aim_toggle
            return VCPValue(code, self.aim_x if self.aim_toggle else 0x2000 | self.aim_y, 0x3FFF)
        if code == 0x2D and self.mv_on:
            return VCPValue(code, 0xFD, 10)
        if code in self.regs:
            return VCPValue(code, self.regs[code], self.maxima.get(code, 0xFF))
        raise UnsupportedFeature(hex(code))

    # --- writes (only what the real monitor accepts) ---
    def set(self, code, value):
        self.writes.append((code, value))
        if code == 0xEB:
            self.vendor = value == 0xA1
        elif code == 0xE2:
            self._multiview(value)
        elif code == 0xE3:
            cmd, src = value >> 8, value & 0xFF
            if cmd == 0x00:
                self.main = src
            elif cmd == 0x01:
                self.sub = src
            elif value == 0x1000:
                self.main, self.sub = self.sub, self.main
        elif code == 0xEE:
            if value == 0: self.aim_y -= 2
            elif value == 1: self.aim_y += 2
            elif value == 2: self.aim_x -= 2
            elif value == 3: self.aim_x += 2
        elif code == 0xED and value == 7:          # reset position, keep style
            self.aim_x, self.aim_y = 852, 239
        elif code == 0xF8:
            if value in (0, 1):
                self.regs[0xF8] = (self.regs[0xF8] & 2) | value
            elif value in (0x10, 0x11):
                self.regs[0xF8] = (self.regs[0xF8] & 1) | ((value & 1) << 1)
        else:
            self.regs[code] = value

    def _multiview(self, v):
        pip = self.mv_layout == 7
        if not self.mv_on:
            if v == 0x01: self.mv_on = True
            elif v == 0x02: self.mv_layout = 0
            elif v == 0x10: self.mv_layout = 7
        elif pip:
            if v == 0x00: self.mv_on = False
            elif v in (0x11, 0x12): self.mv_size = v - 0x11
            elif 0x14 <= v <= 0x17: self.mv_pos = v - 0x14
        else:
            if v == 0x00: self.mv_on = False
            elif v in (0x03, 0x04, 0x05): self.mv_layout = v - 0x03
