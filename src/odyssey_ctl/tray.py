"""System tray app for odyssey-ctl (Qt / PySide6).

All monitor I/O runs on one worker thread: some changes take several seconds
(see docs/PROTOCOL.md), and DDC/CI must not be used from two threads at once.
The menu shows the last known state and updates when a change completes.
"""

from __future__ import annotations

import argparse
import queue
import sys
import threading
import time
from typing import Any, Callable

try:
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtGui import QAction, QActionGroup, QCursor, QIcon
    from PySide6.QtWidgets import (QApplication, QInputDialog, QMenu, QMessageBox,
                               QSystemTrayIcon)
except ImportError:  # pragma: no cover
    sys.exit("odyssey-ctl-tray needs PySide6: pip install 'odyssey-ctl[gui]'")

from . import __version__, profiles
from .ddc import DDCError, I2CTransport
from .discover import find_odyssey
from .monitor import (BRIGHTNESS, CONTRAST, EYE_SAVER_LEVELS, SCREEN_SIZES, INPUTS, LIGHT_EFFECTS, MV_SOURCES,
                      PICTURE_MODES, PIP_POSITIONS, PIP_SIZES, Monitor, MonitorError)

LABELS = {
    "dp": "DisplayPort", "hdmi1": "HDMI 1", "hdmi2": "HDMI 2",
    "off": "Off", "pbp": "PBP", "wide-left": "PBP wide left",
    "wide-right": "PBP wide right", "pip": "PIP",
    "game-standard": "Game Standard", "rpg": "RPG", "rts": "RTS", "fps": "FPS",
    "aurora-rotation": "Aurora Rotation",
    "main": "Left / main picture", "sub": "Right / sub picture",
    "auto": "Auto", "wide": "Wide", "17-4:3": '17" (4:3)', "19-4:3": '19" (4:3)',
    "19-16:10": '19" Wide (16:10)', "21.5-16:9": '21.5" Wide (16:9)',
    "22-16:10": '22" Wide (16:10)', "23-16:9": '23" Wide (16:9)',
    "27-16:9": '27" Wide (16:9)', "29-21:9": '29" Wide (21:9)',
}


def label(key: str) -> str:
    return LABELS.get(key, key.replace("-", " ").capitalize())


# --------------------------------------------------------------------------
# Worker
# --------------------------------------------------------------------------

class Worker(QObject):
    """Runs monitor jobs one at a time and reports state back to the GUI."""

    state_ready = Signal(dict)
    busy_changed = Signal(bool, str)
    failed = Signal(str)
    notice = Signal(str)     # a job returned a message for the user

    def __init__(self, open_monitor: Callable[[], tuple[Monitor, str]]):
        super().__init__()
        self._open = open_monitor
        self._monitor: Monitor | None = None
        self.name = ""
        self._jobs: queue.Queue = queue.Queue()
        threading.Thread(target=self._run, name="odyssey-worker", daemon=True).start()

    def submit(self, description: str, fn: Callable[[Monitor], Any] | None) -> None:
        """Queue fn(monitor); state is re-read afterwards. fn=None just refreshes.

        If fn returns a string it is shown to the user (Worker.notice).
        """
        self._jobs.put((description, fn))

    def _monitor_or_open(self) -> Monitor:
        if self._monitor is None:
            self._monitor, self.name = self._open()
        return self._monitor

    def _run(self) -> None:
        while True:
            description, fn = self._jobs.get()
            # Coalesce queued refreshes.
            if fn is None and not self._jobs.empty():
                continue
            if fn is not None:
                self.busy_changed.emit(True, description)
            try:
                m = self._monitor_or_open()
                result = fn(m) if fn is not None else None
                self.state_ready.emit(read_state(m, self.name))
                if isinstance(result, str):
                    self.notice.emit(result)
            except (MonitorError, DDCError, OSError, ValueError) as e:
                if isinstance(e, (DDCError, OSError)):
                    self._monitor = None     # re-detect next time
                self.failed.emit(f"{description}: {e}" if fn else str(e))
            finally:
                if fn is not None:
                    self.busy_changed.emit(False, "")


def read_state(m: Monitor, name: str) -> dict:
    mv = m.multiview()
    st: dict[str, Any] = {
        "name": name,
        "input": m.input(),
        "brightness": m.percent(BRIGHTNESS),     # 0-100, None when locked
        "contrast": m.percent(CONTRAST),
        "blackeq": m.black_equalizer(),
        "size": m.screen_size(),
        "mode": mv.mode,
        "layout": mv.layout,
        "pip_size": mv.pip_size,
        "pip_position": mv.pip_position,
        "picture": m.picture_mode(),
        "eyesaver": m.eye_saver(),
        "freesync": m.freesync(),
        "lighting": m.lighting(),
        "aim": m.aim(),
    }
    if mv.on:
        st["main"], st["sub"] = m.sources()
        st["sound"] = m.sound_source()
    return st


# --------------------------------------------------------------------------
# Tray
# --------------------------------------------------------------------------

class Tray(QObject):
    def __init__(self, app: QApplication, worker: Worker):
        super().__init__()
        self.app = app
        self.worker = worker
        self.state: dict = {}
        self.busy = False
        self.settings = None

        icon = QIcon.fromTheme("video-display", QIcon.fromTheme("preferences-desktop-display"))
        self.tray = QSystemTrayIcon(icon)
        self.tray.setToolTip("Odyssey: connecting…")
        self.menu = QMenu()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        self.menu.aboutToShow.connect(self._menu_opening)

        worker.state_ready.connect(self._on_state)
        worker.busy_changed.connect(self._on_busy)
        worker.failed.connect(self._on_error)
        worker.notice.connect(lambda msg: self.tray.showMessage(
            "Odyssey", msg, QSystemTrayIcon.MessageIcon.Information, 5000))

        self._build_menu()
        self.tray.show()
        worker.submit("Connecting", None)

    # -- menu construction --------------------------------------------------
    def _choice_menu(self, title: str, options: list[str], key: str,
                     apply: Callable[[Monitor, str], None]) -> QMenu:
        menu = self.menu.addMenu(title)
        group = QActionGroup(menu)
        group.setExclusive(True)
        for opt in options:
            act = QAction(label(opt), menu, checkable=True)
            act.setData(opt)
            act.triggered.connect(lambda _=False, o=opt: self._do(
                f"{title}: {label(o)}", lambda m, o=o: apply(m, o)))
            group.addAction(act)
            menu.addAction(act)
        self._choices[key] = menu
        return menu

    def _build_menu(self) -> None:
        self._choices: dict[str, QMenu] = {}
        self.header = self.menu.addAction("Odyssey")
        self.header.setEnabled(False)
        self.status = self.menu.addAction("")
        self.status.setEnabled(False)
        self.status.setVisible(False)
        settings = self.menu.addAction(QIcon.fromTheme("configure"), "Settings…")
        settings.triggered.connect(lambda: self.show_settings())
        self.profiles_menu = self.menu.addMenu(QIcon.fromTheme("bookmarks"), "Profiles")
        self.profiles_menu.aboutToShow.connect(self._fill_profiles_menu)
        self._fill_profiles_menu()
        self.menu.addSeparator()

        modes = self._choice_menu("PBP/PIP Mode", ["off", "pbp", "wide-left", "wide-right", "pip"],
                                  "mode", lambda m, v: m.set_mode(v))
        from .icons import layout_icon
        for act in modes.actions():
            act.setIcon(layout_icon(act.data(), 32, 32, aspect=1.6))
        self._choice_menu("Left / main source", list(MV_SOURCES), "main",
                          lambda m, v: m.place_source("main", v))
        self._choice_menu("Right / sub source", list(MV_SOURCES), "sub",
                          lambda m, v: m.place_source("sub", v))
        self.swap = self.menu.addAction("Swap pictures")
        self.swap.triggered.connect(lambda: self._do("Swap", lambda m: m.swap()))
        self._choice_menu("Sound from", ["main", "sub"], "sound",
                          lambda m, v: m.set_sound_source(v))
        pip = self.menu.addMenu("PIP window")
        self._choices["pip"] = pip
        for opt in PIP_SIZES + PIP_POSITIONS:
            act = QAction(label(opt), pip, checkable=True)
            act.setData(opt)
            fn = (lambda m, o=opt: m.set_pip_size(o)) if opt in PIP_SIZES else \
                 (lambda m, o=opt: m.set_pip_position(o))
            act.triggered.connect(lambda _=False, o=opt, f=fn: self._do(f"PIP: {label(o)}", f))
            pip.addAction(act)
            if opt == PIP_SIZES[-1]:
                pip.addSeparator()
        self.menu.addSeparator()

        self._choice_menu("Input", list(INPUTS), "input", lambda m, v: m.set_input(v))
        self._choice_menu("Picture mode", PICTURE_MODES, "picture",
                          lambda m, v: m.set_picture_mode(v))
        self._choice_menu("Eye Saver", EYE_SAVER_LEVELS, "eyesaver",
                          lambda m, v: m.set_eye_saver(v))
        self._levels = {}
        self._level_menu("Brightness", BRIGHTNESS)
        self._level_menu("Contrast", CONTRAST)
        self._choice_menu("Black Equalizer", [str(i) for i in range(1, 11)], "blackeq",
                          lambda m, v: m.set_black_equalizer(int(v)))
        self._choice_menu("Screen size", SCREEN_SIZES, "size",
                          lambda m, v: m.set_screen_size(v))
        self.freesync = QAction("FreeSync", self.menu, checkable=True)
        self.freesync.triggered.connect(lambda on: self._do(
            "FreeSync", lambda m: m.set_freesync(on)))
        self.menu.addAction(self.freesync)
        self.menu.addSeparator()

        light = self.menu.addMenu("Lighting")
        self.light_on = QAction("On", light, checkable=True)
        self.light_on.triggered.connect(lambda on: self._do(
            "Lighting", lambda m: m.set_lighting(on)))
        self.coresync = QAction("CoreSync (follow screen)", light, checkable=True)
        self.coresync.triggered.connect(lambda on: self._do(
            "CoreSync", lambda m: m.set_coresync(on)))
        light.addAction(self.light_on)
        light.addAction(self.coresync)
        effects = light.addMenu("Effect")
        group = QActionGroup(effects)
        for i, eff in enumerate(LIGHT_EFFECTS):
            act = QAction(label(eff), effects, checkable=True)
            act.setData(eff)
            act.triggered.connect(lambda _=False, e=eff: self._do(
                f"Effect: {label(e)}", lambda m: m.set_light_effect(e)))
            group.addAction(act)
            effects.addAction(act)
        self._choices["effect"] = effects
        self._light_menu = light
        self.menu.addSeparator()

        refresh = self.menu.addAction("Refresh")
        refresh.triggered.connect(lambda: self.worker.submit("Refreshing", None))
        self.autostart = self.menu.addAction("Start at login")
        self.autostart.setCheckable(True)
        self.autostart.setChecked(autostart_enabled())
        self.autostart.triggered.connect(self._toggle_autostart)
        about = self.menu.addAction("About")
        about.triggered.connect(self._about)
        self.menu.addAction("Quit").triggered.connect(self.app.quit)
        self._apply_state()

    LEVEL_STEPS = (0, 20, 40, 60, 80, 100)   # percent of the monitor's maximum

    def _level_menu(self, title: str, code: int) -> None:
        # A submenu rather than a slider: tray menus on KDE/GNOME (DBusMenu)
        # can't show custom widgets.
        menu = self.menu.addMenu(title)
        for text, delta in (("Increase", +10), ("Decrease", -10)):
            act = menu.addAction(text)
            act.triggered.connect(lambda _=False, d=delta: self._level_step(title, code, d))
        menu.addSeparator()
        group = QActionGroup(menu)
        for pct in self.LEVEL_STEPS:
            act = QAction(f"{pct}%", menu, checkable=True)
            act.setData(pct)
            act.triggered.connect(lambda _=False, p=pct: self._level_percent(title, code, p))
            group.addAction(act)
            menu.addAction(act)
        self._levels[code] = (title, menu)

    def _level_step(self, title: str, code: int, delta: int) -> None:
        def fn(m: Monitor) -> None:
            cur = m.percent(code)
            if cur is not None:
                m.set_percent(code, max(0, min(100, cur + delta)))
        self._do(title, fn)

    def _level_percent(self, title: str, code: int, pct: int) -> None:
        self._do(f"{title} {pct}%", lambda m: m.set_percent(code, pct))

    # -- state -> menu -------------------------------------------------------
    def _check(self, key: str, value: str | None) -> None:
        for act in self._choices[key].actions():
            if act.isCheckable():
                act.setChecked(act.data() == value)

    def _apply_state(self) -> None:
        s = self.state
        known = bool(s)
        self.header.setText(s.get("name", "Odyssey") if known else "Odyssey (not connected)")
        for menu in self._choices.values():
            menu.setEnabled(known and not self.busy)
        for act in (self.swap, self.freesync):
            act.setEnabled(known and not self.busy)
        for _, menu in self._levels.values():
            menu.setEnabled(known and not self.busy)
        self._light_menu.setEnabled(known and not self.busy)
        if not known:
            return

        on = s["mode"] != "off"
        pip = s["mode"] == "pip"
        self._check("mode", s["mode"])
        self._check("input", s["input"])
        self._check("eyesaver", s["eyesaver"])
        self._check("picture", s["picture"])
        self._choices["picture"].setEnabled(not self.busy and s["picture"] is not None)
        for key in ("main", "sub", "sound"):
            self._check(key, s.get(key))
            self._choices[key].setEnabled(not self.busy and on)
        # Hide the source that's on the other side: the same input on both
        # halves is a duplicated picture. "Swap pictures" covers moving it.
        for key, other in (("main", "sub"), ("sub", "main")):
            for act in self._choices[key].actions():
                act.setVisible(not (on and act.data() == s.get(other)))
        self.swap.setEnabled(not self.busy and on)
        for act in self._choices["pip"].actions():
            act.setChecked(act.data() in (s["pip_size"], s["pip_position"]))
        self._choices["pip"].setEnabled(not self.busy and pip)
        self.freesync.setChecked(s["freesync"])

        for code, key in ((BRIGHTNESS, "brightness"), (CONTRAST, "contrast")):
            title, menu = self._levels[code]
            pct = s[key]
            menu.setTitle(f"{title}: {pct}%" if pct is not None else f"{title}: n/a")
            menu.setEnabled(not self.busy and pct is not None)
            for act in menu.actions():
                if act.isCheckable():
                    act.setChecked(act.data() == pct)

        be = s["blackeq"]
        self._check("blackeq", None if be is None else str(be))
        self._choices["blackeq"].setTitle(f"Black Equalizer: {be}" if be is not None
                                          else "Black Equalizer: n/a")
        self._choices["blackeq"].setEnabled(not self.busy and be is not None)
        self._check("size", s["size"])

        lt = s["lighting"]
        self.light_on.setChecked(lt["on"])
        self.coresync.setChecked(lt["coresync"])
        self._check("effect", lt["effect"])
        self._choices["effect"].setEnabled(not self.busy and lt["on"] and not lt["coresync"])

        tip = f"{s['name']}\nInput: {label(s['input'])}\nMode: {label(s['mode'])}"
        if on:
            tip += f"\nLeft: {label(s['main'])}   Right: {label(s['sub'])}"
        self.tray.setToolTip(tip)

    def _on_state(self, state: dict) -> None:
        self.state = state
        self._apply_state()

    def _on_busy(self, busy: bool, description: str) -> None:
        self.busy = busy
        self.status.setText(f"⏳ {description}…" if busy else "")
        self.status.setVisible(busy)
        if busy:
            self.tray.setToolTip(f"Odyssey: {description}…")
        self._apply_state()

    def _on_error(self, message: str) -> None:
        self.tray.showMessage("Odyssey", message, QSystemTrayIcon.MessageIcon.Warning, 8000)
        if not self.state:
            self.tray.setToolTip(f"Odyssey: {message}")

    # -- actions -------------------------------------------------------------
    def _do(self, description: str, fn: Callable[[Monitor], Any]) -> None:
        self.worker.submit(description, fn)

    # -- profiles ------------------------------------------------------------
    def _fill_profiles_menu(self) -> None:
        menu = self.profiles_menu
        menu.clear()
        try:
            saved = profiles.load_all()
        except MonitorError as e:
            saved = {}
            menu.addAction(str(e)).setEnabled(False)
        for name, p in saved.items():
            act = menu.addAction(name)
            act.setToolTip(profiles.describe(p))
            act.setStatusTip(profiles.describe(p))
            act.triggered.connect(lambda _=False, n=name: self.restore_profile(n))
        if not saved:
            menu.addAction("No profiles yet").setEnabled(False)
        menu.addSeparator()
        menu.addAction(QIcon.fromTheme("document-save-as"), "Save current setup as…").triggered \
            .connect(self.save_profile_dialog)
        menu.addAction(QIcon.fromTheme("configure"), "Manage profiles…").triggered \
            .connect(lambda: self.show_settings(tab="Profiles"))

    def restore_profile(self, name: str) -> None:
        p = profiles.load_all().get(name)
        if p is None:
            return

        def job(m: Monitor) -> str:
            warnings = profiles.apply(
                m, p, progress=lambda step: self.worker.busy_changed.emit(True, f"{name}: {step}"))
            if warnings:
                return f"Restored '{name}', but:\n" + "\n".join(warnings)
            return f"Restored profile '{name}'"
        self._do(f"Restoring '{name}'", job)

    def save_profile(self, name: str) -> None:
        def job(m: Monitor) -> str:
            p = profiles.capture(m)
            profiles.save(name, p)
            return f"Saved profile '{name}': {profiles.describe(p)}"
        self._do(f"Saving '{name}'", job)

    def save_profile_dialog(self) -> None:
        name, ok = QInputDialog.getText(None, "Save profile",
                                        "Name for the current monitor setup:")
        name = name.strip()
        if not ok or not name:
            return
        if name in profiles.load_all() and QMessageBox.question(
                None, "Save profile", f"Replace the existing profile '{name}'?") \
                != QMessageBox.StandardButton.Yes:
            return
        self.save_profile(name)

    def show_settings(self, tab: str | None = None) -> None:
        if self.settings is None:
            from .settings import SettingsWindow
            self.settings = SettingsWindow(self.worker, label, self)
            if self.state:
                self.settings.update_state(self.state)
        if tab:
            self.settings.select_tab(tab)
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def show_menu(self) -> None:
        """Called when the app is launched again while already running."""
        self.worker.submit("Refreshing", None)
        self.menu.popup(QCursor.pos())
        self.menu.activateWindow()

    def _activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:   # left click: show the menu
            self.menu.popup(QCursor.pos())

    def _menu_opening(self) -> None:
        self.worker.submit("Refreshing", None)
        self.autostart.setChecked(autostart_enabled())   # may change elsewhere

    def _toggle_autostart(self, on: bool) -> None:
        try:
            self.tray.showMessage("Odyssey", set_autostart(on),
                                  QSystemTrayIcon.MessageIcon.Information, 4000)
        except (MonitorError, OSError) as e:
            self._on_error(str(e))
        self.autostart.setChecked(autostart_enabled())

    def _about(self) -> None:
        QMessageBox.about(None, "odyssey-ctl", (
            f"<b>odyssey-ctl {__version__}</b><br>"
            "Control Samsung Odyssey monitors over DDC/CI.<br>"
            "Not affiliated with Samsung.<br><br>"
            "License: GPL-3.0-only"))


# --------------------------------------------------------------------------

def _open_real(bus: int | None) -> Callable[[], tuple[Monitor, str]]:
    def opener() -> tuple[Monitor, str]:
        if bus is not None:
            return Monitor(I2CTransport(f"/dev/i2c-{bus}")), f"Monitor on /dev/i2c-{bus}"
        deadline = time.monotonic() + 10
        found = find_odyssey()
        while not found and time.monotonic() < deadline:
            time.sleep(0.5)
            found = find_odyssey()
        if not found:
            raise MonitorError("no Samsung Odyssey monitor found")
        d = found[0]
        return Monitor(I2CTransport(d.device)), f"{d.model} ({d.connector})"
    return opener


def _open_demo() -> tuple[Monitor, str]:
    from .simulator import FakeOdyssey
    return Monitor(FakeOdyssey(), settle=0.3), "Odyssey G93SD (demo)"


APP_ID = "io.github.cooties116.odyssey-ctl"


def _xdg(env: str, default: str):
    import os
    from pathlib import Path
    return Path(os.environ.get(env) or Path.home() / default)


def autostart_path():
    return _xdg("XDG_CONFIG_HOME", ".config") / "autostart" / f"{APP_ID}.desktop"


def launcher_path():
    return _xdg("XDG_DATA_HOME", ".local/share") / "applications" / f"{APP_ID}.desktop"


def _desktop_entry(autostart: bool, args: str = "") -> str:
    import os
    import shlex
    exe = os.path.abspath(sys.argv[0])
    if not os.access(exe, os.X_OK):
        exe = "odyssey-ctl-tray"
    entry = ("[Desktop Entry]\n"
             "Type=Application\n"
             "Name=Odyssey monitor control\n"
             "GenericName=Monitor control\n"
             "Comment=Tray control for Samsung Odyssey monitors\n"
             f"Exec={shlex.quote(exe)}{args}\n"
             "Icon=video-display\n"
             "Terminal=false\n"
             "Categories=Settings;HardwareSettings;\n"
             "Keywords=monitor;display;samsung;odyssey;pbp;pip;ddc;\n")
    if autostart:
        entry += "X-GNOME-Autostart-enabled=true\nX-KDE-autostart-after=panel\n"
    return entry


def _set_entry(path, enable: bool, what: str, autostart: bool, args: str = "") -> str:
    if not enable:
        if path.exists():
            path.unlink()
            return f"{what} disabled (removed {path})"
        return f"{what} was not enabled"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_desktop_entry(autostart, args))
    return f"{what} enabled ({path})"


def in_flatpak() -> bool:
    import os
    return bool(os.environ.get("FLATPAK_ID"))


def _portal_autostart(enable: bool) -> str:
    """Ask the Background portal to (not) start us at login (Flatpak sandbox)."""
    from PySide6.QtDBus import QDBusConnection, QDBusMessage
    msg = QDBusMessage.createMethodCall(
        "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.Background", "RequestBackground")
    msg.setArguments(["", {
        "reason": "Show the Odyssey monitor controls in the system tray after login",
        "autostart": enable,
        "commandline": ["odyssey-ctl-tray"],
        "dbus-activatable": False,
    }])
    reply = QDBusConnection.sessionBus().call(msg)
    if reply.type() == QDBusMessage.MessageType.ErrorMessage:
        raise MonitorError(f"autostart request failed: {reply.errorMessage()}")
    _flag_path().parent.mkdir(parents=True, exist_ok=True)
    if enable:
        _flag_path().write_text("1\n")
    elif _flag_path().exists():
        _flag_path().unlink()
    return f"Autostart {'enabled' if enable else 'disabled'} (via the desktop's Background portal)"


def _flag_path():
    # The portal can't be asked whether autostart is on, so remember it.
    return _xdg("XDG_CONFIG_HOME", ".config") / "odyssey-ctl" / "autostart"


def autostart_enabled() -> bool:
    return (_flag_path() if in_flatpak() else autostart_path()).exists()


def set_autostart(enable: bool) -> str:
    """Start the tray app at login, or stop doing so (KDE, GNOME, XFCE, ...)."""
    if in_flatpak():
        return _portal_autostart(enable)
    return _set_entry(autostart_path(), enable, "Autostart", autostart=True)


def set_launcher(enable: bool) -> str:
    """Add or remove the app from the desktop's application menu."""
    if in_flatpak():
        return "Not needed: the Flatpak already adds the app to the application menu"
    return _set_entry(launcher_path(), enable, "Application menu entry", autostart=False,
                      args=" --settings")


# -- single instance -----------------------------------------------------------

def _instance_name() -> str:
    import os
    return f"odyssey-ctl-tray-{os.getuid()}"


def _signal_running_instance(message: bytes = b"show") -> bool:
    """If the tray app is already running, send it a message. True if it was."""
    from PySide6.QtNetwork import QLocalSocket
    sock = QLocalSocket()
    sock.connectToServer(_instance_name())
    if not sock.waitForConnected(500):
        return False
    sock.write(message + b"\n")
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def _listen_for_instances(tray: "Tray"):
    from PySide6.QtNetwork import QLocalServer
    server = QLocalServer()
    QLocalServer.removeServer(_instance_name())   # stale socket from a crash
    server.listen(_instance_name())

    def on_connection():
        conn = server.nextPendingConnection()
        if conn is not None:
            def handle(c=conn):
                msg = bytes(c.readAll()).strip()
                (tray.show_settings if msg == b"settings" else tray.show_menu)()
            conn.readyRead.connect(handle)
    server.newConnection.connect(on_connection)
    return server


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="odyssey-ctl-tray",
                                description="System tray control for Samsung Odyssey monitors")
    p.add_argument("-b", "--bus", type=int, help="I2C bus number (default: auto-detect)")
    p.add_argument("--demo", action="store_true", help="use a simulated monitor")
    p.add_argument("--autostart", choices=["enable", "disable"],
                   help="start the tray app at login (or stop doing so), then exit")
    p.add_argument("--settings", action="store_true",
                   help="open the settings window (in the running instance if there is one)")
    p.add_argument("--launcher", choices=["enable", "disable"],
                   help="add to (or remove from) the application menu, then exit")
    args = p.parse_args(argv)
    if args.autostart or args.launcher:
        if args.autostart:
            print(set_autostart(args.autostart == "enable"))
        if args.launcher:
            print(set_launcher(args.launcher == "enable"))
        return 0

    app = QApplication(sys.argv[:1])
    app.setApplicationName("odyssey-ctl")
    app.setDesktopFileName(APP_ID)
    app.setQuitOnLastWindowClosed(False)
    if not args.demo and _signal_running_instance(b"settings" if args.settings else b"show"):
        print("odyssey-ctl-tray is already running; "
              + ("opening its settings window" if args.settings else "showing its menu"))
        return 0
    if not QSystemTrayIcon.isSystemTrayAvailable():
        print("odyssey-ctl-tray: no system tray available", file=sys.stderr)
        return 1
    worker = Worker(_open_demo if args.demo else _open_real(args.bus))
    tray = Tray(app, worker)
    server = _listen_for_instances(tray) if not args.demo else None  # noqa: F841 - keep alive
    if args.settings:
        tray.show_settings()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
