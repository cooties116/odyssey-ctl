import pytest

from odyssey_ctl.simulator import FakeOdyssey
from odyssey_ctl.ddc import decode_get_reply, encode_get, encode_set, DDCError
from odyssey_ctl.discover import parse_edid
from odyssey_ctl.monitor import Monitor, MonitorError


@pytest.fixture
def mon(monkeypatch):
    import odyssey_ctl.monitor as monitor_mod
    monkeypatch.setattr(monitor_mod, "POLL", 0.001)
    return Monitor(FakeOdyssey(), settle=0, timeout=0.2)


# --- wire format (bytes captured from a real monitor) ---

def test_encode_set_matches_ddcutil():
    assert encode_set(0xE3, 0x1001).hex(" ") == "51 84 03 e3 10 01 4a"


def test_encode_get():
    assert encode_get(0x10) == bytes([0x51, 0x82, 0x01, 0x10, 0x51 ^ 0x82 ^ 0x01 ^ 0x10 ^ 0x6E])


def test_decode_real_reply():
    v = decode_get_reply(0x2D, bytes.fromhex("6e 88 02 00 2d 00 00 0a 00 09 9a"))
    assert (v.current, v.maximum) == (9, 10)


def test_decode_bad_checksum():
    with pytest.raises(DDCError):
        decode_get_reply(0x2D, bytes.fromhex("6e 88 02 00 2d 00 00 0a 00 09 00"))


def test_parse_edid():
    edid = bytearray(128)
    edid[:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    edid[8:10] = bytes([0x4C, 0x2D])           # "SAM"
    edid[54:72] = b"\x00\x00\x00\xfc\x00" + b"Odyssey G93SD"
    assert parse_edid(bytes(edid))[:2] == ("SAM", "Odyssey G93SD")


# --- multiview state machine ---

@pytest.mark.parametrize("path", [
    ["pbp", "wide-left", "wide-right", "pip", "pbp", "off"],
    ["pip", "off", "pip", "wide-right", "off"],
    ["on", "pip", "on", "off"],
])
def test_mode_transitions(mon, path):
    for mode in path:
        mv = mon.set_mode(mode)
        assert mv.mode == (mon.multiview().mode)
        if mode != "on":
            assert mv.mode == mode


def test_pip_size_and_position(mon):
    mon.set_mode("pip")
    mon.set_pip_size("large")
    mon.set_pip_position("top-left")
    mv = mon.multiview()
    assert (mv.pip_size, mv.pip_position) == ("large", "top-left")


def test_mode_change_not_applied_raises(mon):
    mon.t._multiview = lambda v: None          # monitor ignores the command
    with pytest.raises(MonitorError):
        mon.set_mode("pbp")


def test_mode_change_survives_reconnect(mon):
    fake = mon.t
    real_get, fails = fake.get, {"n": 0}

    def flaky_get(code):
        # after the mode command, the first few reads fail like a DP re-connect
        if code == 0xE2 and fake.mv_on and fails["n"] < 3:
            fails["n"] += 1
            raise DDCError("Input/output error")
        return real_get(code)

    fake.get = flaky_get
    assert mon.set_mode("pbp").mode == "pbp"
    assert fails["n"] == 3


def test_pip_commands_need_pip(mon):
    with pytest.raises(MonitorError):
        mon.set_pip_size("small")


def test_sources_and_swap(mon):
    mon.set_sub_source("hdmi1")
    assert mon.sources() == ("dp", "hdmi1")
    mon.swap()
    assert mon.sources() == ("hdmi1", "dp")
    with pytest.raises(MonitorError):          # dp is already on the right
        mon.set_main_source("dp")
    mon.place_source("main", "dp")             # -> swaps instead
    mon.set_sub_source("hdmi2")
    assert mon.sources() == ("dp", "hdmi2")


def test_duplicate_source_refused_unless_allowed(mon):
    assert mon.sources() == ("dp", "hdmi2")
    with pytest.raises(MonitorError):
        mon.set_sub_source("dp")
    mon.set_sub_source("dp", allow_duplicate=True)
    assert mon.sources() == ("dp", "dp")


def test_place_source_swaps_instead_of_duplicating(mon):
    mon.place_source("sub", "dp")
    assert mon.sources() == ("hdmi2", "dp")
    mon.place_source("main", "hdmi1")
    assert mon.sources() == ("hdmi1", "dp")


def test_vendor_mode_enabled_once(mon):
    mon.freesync(); mon.eye_saver()
    assert mon.t.writes.count((0xEB, 0xA1)) == 1


def test_picture_unavailable_in_pbp(mon):
    mon.set_mode("pbp")
    assert mon.picture_mode() is None


def test_lighting(mon):
    mon.set_coresync(True)
    assert mon.lighting()["coresync"] and mon.lighting()["on"]
    mon.set_lighting(False)
    s = mon.lighting()
    assert not s["on"] and s["coresync"]


def test_percent_scale(mon):
    assert mon.percent(0x10) == 100            # raw 50 of 50
    mon.set_percent(0x10, 80)
    assert mon.get(0x10).current == 40 and mon.percent(0x10) == 80
    with pytest.raises(MonitorError):
        mon.set_percent(0x10, 101)


def test_aim_reset_keeps_style(mon):
    mon.set_aim_style(2)
    mon.move_aim("right", 8)
    mon.reset_aim()
    assert mon.aim() == (2, 852, 239)


def test_aim_move(mon):
    mon.set_aim_style(1)
    mon.move_aim("right", 5)
    mon.move_aim("up", 5)
    assert mon.aim() == (1, 862, 219)


@pytest.mark.parametrize("call", [
    lambda m: m.set_black_equalizer(0),
    lambda m: m.set_light_colour(48),
    lambda m: m.set_picture_mode("cinema"),
    lambda m: m.set_aim_style(7),
])
def test_rejects_invalid_values(mon, call):
    with pytest.raises(MonitorError):
        call(mon)
    assert all(code == 0xEB for code, _ in mon.t.writes)


def test_freesync_and_input_skip_when_unchanged(mon):
    mon.set_freesync(True)
    mon.set_input("dp")
    assert all(code == 0xEB for code, _ in mon.t.writes)
    mon.set_freesync(False)
    assert not mon.freesync()
    mon.set_input("hdmi1")
    assert mon.input() == "hdmi1"
