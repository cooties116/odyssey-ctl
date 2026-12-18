"""Tray app against the simulated monitor (headless). Skipped without PySide6."""

import os
import time

import pytest

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from odyssey_ctl import tray as T  # noqa: E402
from odyssey_ctl.monitor import CONTRAST  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def tray(app):
    worker = T.Worker(T._open_demo)
    t = T.Tray(app, worker)

    def wait(cond, secs=20):
        end = time.monotonic() + secs
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)
            if not t.busy and worker._jobs.empty() and cond():
                return True
        return False

    t.wait = wait
    assert wait(lambda: bool(t.state)), "tray never received state"
    yield t
    t.tray.hide()


def click(t, key, value):
    next(a for a in t._choices[key].actions() if a.data() == value).trigger()


def checked(t, key):
    return [a.data() for a in t._choices[key].actions() if a.isCheckable() and a.isChecked()]


def test_initial_state(tray):
    assert checked(tray, "mode") == ["off"]
    assert not tray._choices["main"].isEnabled()      # sources need PBP/PIP on


def test_pbp_sources_and_swap(tray):
    click(tray, "mode", "pbp")
    assert tray.wait(lambda: tray.state["mode"] == "pbp")
    assert not tray._choices["picture"].isEnabled()   # locked during PBP
    click(tray, "sub", "hdmi1")
    assert tray.wait(lambda: tray.state.get("sub") == "hdmi1")
    tray.swap.trigger()
    assert tray.wait(lambda: tray.state.get("main") == "hdmi1")
    assert checked(tray, "main") == ["hdmi1"] and checked(tray, "sub") == ["dp"]
    # The other side's source isn't offered (it would duplicate the picture).
    visible = [a.data() for a in tray._choices["sub"].actions() if a.isVisible()]
    assert "hdmi1" not in visible and "dp" in visible


def test_levels_blackeq_and_size(tray):
    menu = tray._levels[CONTRAST][1]
    next(a for a in menu.actions() if a.data() == 60).trigger()
    assert tray.wait(lambda: tray.state["contrast"] == 60)
    assert menu.title() == "Contrast: 60%"
    click(tray, "blackeq", "3")
    assert tray.wait(lambda: tray.state["blackeq"] == 3)
    click(tray, "size", "27-16:9")
    assert tray.wait(lambda: tray.state["size"] == "27-16:9")


def test_autostart_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert "enabled" in T.set_autostart(True)
    entry = (tmp_path / "autostart" / f"{T.APP_ID}.desktop").read_text()
    assert "Exec=" in entry and "Type=Application" in entry
    assert "disabled" in T.set_autostart(False)
    assert not list((tmp_path / "autostart").glob("*.desktop"))


def test_tray_autostart_toggle(tray, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    tray._menu_opening()                       # re-reads autostart state
    assert not tray.autostart.isChecked()
    tray.autostart.trigger()
    assert tray.autostart.isChecked() and T.autostart_enabled()
    tray.autostart.trigger()
    assert not tray.autostart.isChecked() and not T.autostart_enabled()


def test_launcher_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert "enabled" in T.set_launcher(True)
    entry = (tmp_path / "applications" / f"{T.APP_ID}.desktop").read_text()
    assert "Name=Odyssey monitor control" in entry and "Autostart" not in entry
    assert "disabled" in T.set_launcher(False)


def test_settings_window(tray):
    tray.show_settings()
    win = tray.settings
    assert tray.wait(lambda: win.tabs.isEnabled())
    assert win.picture.currentData() == "custom"
    assert win.brightness.slider.value() == 100
    assert win.brightness.value.text() == "100%"

    win.brightness.slider.setValue(60)          # keyboard-style change -> debounced send
    assert tray.wait(lambda: tray.state["brightness"] == 60)


    win.swatches[0].click()
    assert tray.wait(lambda: tray.state["lighting"]["colour"] == 0)
    assert win.swatches[0].isChecked() and not win.swatches[9].isChecked()

    win.mode_buttons["pbp"].click()
    assert tray.wait(lambda: tray.state["mode"] == "pbp")
    assert win.sources_box.isEnabled() and not win.pip_box.isEnabled()
    # Right-hand list hides the left's source (dp), left-hand list hides the right's.
    assert win.sub_src.view().isRowHidden(win.sub_src.findData(tray.state["main"]))
    assert win.main_src.view().isRowHidden(win.main_src.findData(tray.state["sub"]))
    assert not win.sub_src.view().isRowHidden(win.sub_src.findData("hdmi1"))
    assert not win.picture.isEnabled()          # picture mode locked in PBP

    win.mode_buttons["pip"].click()
    assert tray.wait(lambda: tray.state["mode"] == "pip")
    win.pip_pos_buttons["top-left"].click()
    assert tray.wait(lambda: tray.state["pip_position"] == "top-left")
    win.mode_buttons["off"].click()
    assert tray.wait(lambda: tray.state["mode"] == "off")

    win.aim_style.setCurrentIndex(1)
    win.aim_style.activated.emit(1)
    assert tray.wait(lambda: tray.state["aim"][0] == 1)
    x = tray.state["aim"][1]
    win.aim_steps.setValue(3)
    next(b for b in win.aim_pad.findChildren(type(win.swatches[0])) if b.text() == "▶").click()
    assert tray.wait(lambda: tray.state["aim"][1] == x + 6)
    win.close()


def test_profiles_from_tray(tray, tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from odyssey_ctl import profiles
    notices = []
    tray.worker.notice.connect(notices.append)

    tray.save_profile("Desk")
    assert tray.wait(lambda: "Desk" in profiles.load_all())
    click(tray, "mode", "pbp")
    assert tray.wait(lambda: tray.state["mode"] == "pbp")

    tray.restore_profile("Desk")
    assert tray.wait(lambda: tray.state["mode"] == "off" and any("Restored" in n for n in notices))

    tray._fill_profiles_menu()
    assert "Desk" in [a.text() for a in tray.profiles_menu.actions()]
    tray.show_settings(tab="Profiles")
    names = [tray.settings.profile_list.item(i).text()
             for i in range(tray.settings.profile_list.count())]
    assert names == ["Desk"]
    tray.settings.close()
