import pytest

from odyssey_ctl import profiles
from odyssey_ctl.monitor import BRIGHTNESS, Monitor, MonitorError
from odyssey_ctl.simulator import FakeOdyssey


@pytest.fixture
def mon(monkeypatch):
    import odyssey_ctl.monitor as monitor_mod
    monkeypatch.setattr(monitor_mod, "POLL", 0.001)
    return Monitor(FakeOdyssey(), settle=0, timeout=0.2)


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    return tmp_path


def test_save_load_rename_delete(mon):
    profiles.save("Work", profiles.capture(mon))
    assert list(profiles.load_all()) == ["Work"]
    profiles.rename("Work", "Office")
    assert list(profiles.load_all()) == ["Office"]
    with pytest.raises(MonitorError):
        profiles.rename("Office", "")
    profiles.delete("Office")
    assert profiles.load_all() == {}


def test_restore_single_picture_setup(mon):
    mon.set_percent(BRIGHTNESS, 60)
    mon.set_picture_mode("fps")
    mon.set_light_colour(9)
    mon.set_aim_style(2)
    saved = profiles.capture(mon)

    # Scramble: PBP on (locks picture + aim), Eye Saver on, other colour.
    mon.set_aim_style(0)
    mon.set_light_colour(0)
    mon.set_mode("pbp")
    mon.t.regs[0x0A] = 2

    assert profiles.apply(mon, saved) == []
    now = profiles.capture(mon)
    assert now == saved
    assert now["mode"] == "off" and now["brightness"] == 60 and now["aim_style"] == 2


def test_restore_pip_setup(mon):
    mon.set_mode("pip")
    mon.set_sub_source("hdmi1")
    mon.set_pip_size("large")
    mon.set_pip_position("top-left")
    saved = profiles.capture(mon)
    assert saved["picture"] is None             # locked during PIP: not saved

    mon.set_mode("off")
    mon.set_picture_mode("eco")
    assert profiles.apply(mon, saved) == []
    now = profiles.capture(mon)
    assert (now["mode"], now["sub"], now["pip_size"], now["pip_position"]) == \
        ("pip", "hdmi1", "large", "top-left")


def test_restore_swapped_sources_uses_one_swap(mon):
    mon.set_mode("pbp")
    saved = profiles.capture(mon)               # dp | hdmi2
    mon.swap()                                  # hdmi2 | dp
    mon.t.writes.clear()
    assert profiles.apply(mon, saved) == []
    assert mon.sources() == ("dp", "hdmi2")
    assert [v for c, v in mon.t.writes if c == 0xE3] == [0x1000]


def test_eye_saver_profile_sets_picture_first(mon):
    mon.set_picture_mode("rpg")
    mon.set_eye_saver("low")
    saved = profiles.capture(mon)
    mon.set_eye_saver("off")
    mon.set_picture_mode("custom")
    profiles.apply(mon, saved)
    assert mon.eye_saver() == "low"


def test_describe():
    assert profiles.describe({"mode": "pbp", "main": "dp", "sub": "hdmi1",
                              "brightness": 80}) == "PBP: DP | HDMI 1 · 80%"
