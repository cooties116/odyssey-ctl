"""Settings window for odyssey-ctl-tray.

Shares the tray's Worker, so all monitor I/O stays on one thread and the
window and the tray menu always show the same state.
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QFrame,
                               QGridLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton,
                               QRadioButton, QSlider, QSpinBox, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from . import profiles

from .icons import layout_icon
from .monitor import (BRIGHTNESS, CONTRAST, EYE_SAVER_LEVELS, INPUTS, LIGHT_EFFECTS,
                      MV_SOURCES, PICTURE_MODES, PIP_POSITIONS, PIP_SIZES, SCREEN_SIZES,
                      Monitor)

# Approximation of the on-screen 12x4 lighting palette (hue per column,
# saturation/value per row). The monitor only receives the index 0-47.
_PALETTE_HUES = [0, 12, 30, 45, 58, 120, 180, 200, 230, 265, 300, 330]
_PALETTE_ROWS = [(255, 255), (100, 255), (190, 240), (230, 215)]


def palette_colour(index: int) -> QColor:
    row, col = divmod(index, 12)
    s, v = _PALETTE_ROWS[row]
    return QColor.fromHsv(_PALETTE_HUES[col], s, v)


class LevelSlider(QWidget):
    """Slider + value label that sends on release, or after a pause when
    changed with the keyboard or mouse wheel."""

    def __init__(self, send: Callable[[int], None], lo: int = 0, hi: int = 100,
                 suffix: str = ""):
        super().__init__()
        self._send = send
        self._suffix = suffix
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.value = QLabel("–")
        self.value.setMinimumWidth(44)
        self.value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.value)
        self._timer = QTimer(self, singleShot=True, interval=400)
        self._timer.timeout.connect(self._emit)
        self.slider.valueChanged.connect(self._changed)
        self.slider.sliderReleased.connect(self._emit)

    def _changed(self, v: int) -> None:
        self.value.setText(f"{v}{self._suffix}")
        if not self.slider.isSliderDown():
            self._timer.start()

    def _emit(self) -> None:
        self._timer.stop()
        self._send(self.slider.value())

    def show_value(self, value: int | None) -> None:
        # Don't overwrite a value the user is dragging or that is about to be sent.
        if self.slider.isSliderDown() or self._timer.isActive():
            return
        self.slider.blockSignals(True)
        available = value is not None
        if available:
            self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.value.setText(f"{value}{self._suffix}" if available else "n/a")
        self.setEnabled(available)


def _hint(label: QLabel) -> None:
    """Secondary text in the theme's hint colour (readable on light and dark themes)."""
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)


def _combo(options: list[str], label: Callable[[str], str]) -> QComboBox:
    box = QComboBox()
    for opt in options:
        box.addItem(label(opt), opt)
    return box


def _set_combo(box: QComboBox, value: str | None) -> None:
    box.blockSignals(True)
    i = box.findData(value)
    box.setCurrentIndex(i)
    box.blockSignals(False)


def _set_checked(widget, on: bool) -> None:
    widget.blockSignals(True)
    widget.setChecked(on)
    widget.blockSignals(False)


class SettingsWindow(QWidget):
    def __init__(self, worker, label: Callable[[str], str], tray=None):
        super().__init__()
        self.worker = worker
        self.label = label
        self.tray = tray
        self.setWindowTitle("Odyssey monitor control")
        self.setWindowIcon(QIcon.fromTheme("io.github.cooties116.odyssey-ctl",
                                           QIcon.fromTheme("video-display")))
        self.setMinimumWidth(520)

        root = QVBoxLayout(self)
        head = QHBoxLayout()
        self.title = QLabel("<b>Odyssey</b>")
        self.status = QLabel("")
        _hint(self.status)
        head.addWidget(self.title, 1)
        head.addWidget(self.status)
        refresh = QToolButton()
        refresh.setIcon(QIcon.fromTheme("view-refresh"))
        refresh.setToolTip("Re-read the monitor's settings")
        refresh.clicked.connect(lambda: self.worker.submit("Refreshing", None))
        head.addWidget(refresh)
        root.addLayout(head)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._picture_tab(), "Picture")
        self.tabs.addTab(self._multiview_tab(), "PBP / PIP")
        self.tabs.addTab(self._lighting_tab(), "Lighting")
        self.tabs.addTab(self._aim_tab(), "Aim point")
        self.tabs.addTab(self._profiles_tab(), "Profiles")
        root.addWidget(self.tabs)

        worker.state_ready.connect(self.update_state)
        worker.busy_changed.connect(self._busy)
        worker.failed.connect(lambda msg: self.status.setText(f"⚠ {msg}"))
        worker.notice.connect(self._notice)
        self.state: dict = {}
        self.tabs.setEnabled(False)

    # -- helpers -----------------------------------------------------------
    def select_tab(self, name: str) -> None:
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == name:
                self.tabs.setCurrentIndex(i)
                if name == "Profiles":
                    self.reload_profiles()

    def _notice(self, msg: str) -> None:
        self.status.setText(msg.splitlines()[0])
        self.reload_profiles()

    def _do(self, description: str, fn: Callable[[Monitor], Any]) -> None:
        self.worker.submit(description, fn)

    def showEvent(self, event) -> None:   # noqa: N802 (Qt naming)
        self.worker.submit("Refreshing", None)
        super().showEvent(event)

    def _busy(self, busy: bool, description: str) -> None:
        if busy:
            self.status.setText(f"⏳ {description}…")
        elif self.status.text().startswith("⏳"):
            self.status.setText("")

    # -- tabs --------------------------------------------------------------
    def _picture_tab(self) -> QWidget:
        w = QWidget()
        form = QFormLayout(w)
        L = self.label

        self.input = _combo(list(INPUTS), L)
        self.input.activated.connect(lambda _: self._do(
            "Input", lambda m, v=self.input.currentData(): m.set_input(v)))
        form.addRow("Input", self.input)

        self.picture = _combo(PICTURE_MODES, L)
        self.picture.activated.connect(lambda _: self._do(
            "Picture mode", lambda m, v=self.picture.currentData(): m.set_picture_mode(v)))
        form.addRow("Picture mode", self.picture)

        self.eyesaver = _combo(EYE_SAVER_LEVELS, L)
        self.eyesaver.activated.connect(lambda _: self._do(
            "Eye Saver", lambda m, v=self.eyesaver.currentData(): m.set_eye_saver(v)))
        form.addRow("Eye Saver", self.eyesaver)

        self.brightness = LevelSlider(lambda v: self._do(
            f"Brightness {v}%", lambda m: m.set_percent(BRIGHTNESS, v)), suffix="%")
        form.addRow("Brightness", self.brightness)
        self.contrast = LevelSlider(lambda v: self._do(
            f"Contrast {v}%", lambda m: m.set_percent(CONTRAST, v)), suffix="%")
        form.addRow("Contrast", self.contrast)
        self.blackeq = LevelSlider(lambda v: self._do(
            f"Black Equalizer {v}", lambda m: m.set_black_equalizer(v)), 1, 10)
        form.addRow("Black Equalizer", self.blackeq)

        self.size = _combo(SCREEN_SIZES, L)
        self.size.activated.connect(lambda _: self._do(
            "Screen size", lambda m, v=self.size.currentData(): m.set_screen_size(v)))
        form.addRow("Screen size", self.size)

        self.freesync = QCheckBox("FreeSync / Adaptive-Sync")
        self.freesync.clicked.connect(lambda on: self._do(
            "FreeSync", lambda m: m.set_freesync(on)))
        form.addRow("", self.freesync)
        self.picture_note = QLabel("")
        self.picture_note.setWordWrap(True)
        _hint(self.picture_note)
        form.addRow(self.picture_note)
        return w

    def _multiview_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        L = self.label

        modes = QGroupBox("Mode")
        mlay = QGridLayout(modes)
        tips = {"off": "One picture", "pbp": "Two pictures side by side, equal halves",
                "wide-left": "Wide picture on the left, thin on the right",
                "wide-right": "Thin picture on the left, wide on the right",
                "pip": "Small picture inside the main one"}
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for i, mode in enumerate(["off", "pbp", "wide-left", "wide-right", "pip"]):
            rb = QRadioButton(L(mode))
            rb.setIcon(layout_icon(mode, 72, 24))
            rb.setIconSize(QSize(72, 24))
            rb.setToolTip(tips[mode])
            rb.clicked.connect(lambda _=False, md=mode: self._do(
                f"Mode: {L(md)}", lambda m: m.set_mode(md)))
            self.mode_group.addButton(rb)
            self.mode_buttons[mode] = rb
            mlay.addWidget(rb, i // 3, i % 3)
        lay.addWidget(modes)

        self.sources_box = QGroupBox("Sources")
        form = QFormLayout(self.sources_box)
        self.main_src = _combo(list(MV_SOURCES), L)
        self.main_src.activated.connect(lambda _: self._do(
            "Left source", lambda m, v=self.main_src.currentData(): m.place_source("main", v)))
        self.sub_src = _combo(list(MV_SOURCES), L)
        self.sub_src.activated.connect(lambda _: self._do(
            "Right source", lambda m, v=self.sub_src.currentData(): m.place_source("sub", v)))
        swap = QPushButton(QIcon.fromTheme("object-flip-horizontal"), "Swap left and right")
        swap.clicked.connect(lambda: self._do("Swap", lambda m: m.swap()))
        form.addRow("Left / main", self.main_src)
        form.addRow("Right / sub", self.sub_src)
        form.addRow("", swap)
        self.sound = _combo(["main", "sub"], L)
        self.sound.activated.connect(lambda _: self._do(
            "Sound", lambda m, v=self.sound.currentData(): m.set_sound_source(v)))
        form.addRow("Sound from", self.sound)
        lay.addWidget(self.sources_box)

        self.pip_box = QGroupBox("PIP window")
        play = QHBoxLayout(self.pip_box)
        sizes = QVBoxLayout()
        self.pip_size_group = QButtonGroup(self)
        self.pip_size_buttons = {}
        for size in PIP_SIZES:
            rb = QRadioButton(L(size))
            rb.clicked.connect(lambda _=False, sz=size: self._do(
                f"PIP {sz}", lambda m: m.set_pip_size(sz)))
            self.pip_size_group.addButton(rb)
            self.pip_size_buttons[size] = rb
            sizes.addWidget(rb)
        sizes.addStretch()
        play.addLayout(sizes)
        play.addSpacing(16)
        play.addWidget(QLabel("Position:"))
        # A small "screen" with one button per corner.
        screen = QFrame()
        screen.setFrameShape(QFrame.Shape.Box)
        screen.setFixedSize(256, 72)
        grid = QGridLayout(screen)
        grid.setContentsMargins(4, 4, 4, 4)
        self.pip_pos_buttons = {}
        for i, pos in enumerate(PIP_POSITIONS):
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(40, 24)
            b.setToolTip(f"PIP window {L(pos).lower()}")
            b.setStyleSheet("QPushButton { border: 1px solid palette(mid); border-radius: 2px; }"
                            " QPushButton:checked { background: palette(highlight); }")
            b.clicked.connect(lambda _=False, p=pos: self._do(
                f"PIP {L(p)}", lambda m: m.set_pip_position(p)))
            r, c = divmod(i, 2)
            grid.addWidget(b, r, c * 2,
                           Qt.AlignmentFlag.AlignLeft if c == 0 else Qt.AlignmentFlag.AlignRight)
            self.pip_pos_buttons[pos] = b
        grid.setColumnStretch(1, 1)
        play.addWidget(screen)
        play.addStretch()
        lay.addWidget(self.pip_box)
        lay.addStretch()
        return w

    def _lighting_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        self.light_on = QCheckBox("Lighting on")
        self.light_on.clicked.connect(lambda on: self._do(
            "Lighting", lambda m: m.set_lighting(on)))
        self.coresync = QCheckBox("CoreSync (follow the screen)")
        self.coresync.clicked.connect(lambda on: self._do(
            "CoreSync", lambda m: m.set_coresync(on)))
        top.addWidget(self.light_on)
        top.addWidget(self.coresync)
        top.addStretch()
        lay.addLayout(top)

        form = QFormLayout()
        self.effect = _combo(LIGHT_EFFECTS, self.label)
        self.effect.activated.connect(lambda _: self._do(
            "Effect", lambda m, v=self.effect.currentData(): m.set_light_effect(v)))
        form.addRow("Effect", self.effect)
        lay.addLayout(form)

        self.palette_box = QGroupBox("Colour")
        grid = QGridLayout(self.palette_box)
        grid.setSpacing(4)
        self.swatches = []
        for i in range(48):
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(28, 28)
            r, c = divmod(i, 12)
            b.setToolTip(f"Colour {i} (row {r + 1}, column {c + 1})")
            b.setStyleSheet(
                f"QPushButton {{ background: {palette_colour(i).name()}; border: 1px solid #444;"
                " border-radius: 3px; }"
                " QPushButton:checked { border: 3px solid palette(highlight); }")
            b.clicked.connect(lambda _=False, idx=i: self._do(
                f"Colour {idx}", lambda m: m.set_light_colour(idx)))
            grid.addWidget(b, r, c)
            self.swatches.append(b)
        lay.addWidget(self.palette_box)
        note = QLabel("Colours on screen are approximate; the monitor's palette is used.")
        _hint(note)
        lay.addWidget(note)
        lay.addStretch()
        return w

    def _aim_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        form = QFormLayout()
        self.aim_style = QComboBox()
        self.aim_style.addItem("Off", 0)
        for i in range(1, 7):
            self.aim_style.addItem(f"Style {i}", i)
        self.aim_style.activated.connect(lambda _: self._do(
            "Aim point", lambda m, v=self.aim_style.currentData(): m.set_aim_style(v)))
        form.addRow("Crosshair", self.aim_style)
        self.aim_steps = QSpinBox()
        self.aim_steps.setRange(1, 50)
        self.aim_steps.setValue(5)
        form.addRow("Steps per click", self.aim_steps)
        self.aim_pos = QLabel("–")
        form.addRow("Position", self.aim_pos)
        lay.addLayout(form)

        self.aim_pad = QWidget()
        pad = QGridLayout(self.aim_pad)
        for (r, c), (d, arrow) in {(0, 1): ("up", "▲"), (1, 0): ("left", "◀"),
                                   (1, 2): ("right", "▶"), (2, 1): ("down", "▼")}.items():
            b = QPushButton(arrow)
            b.setFixedSize(48, 40)
            b.setAutoRepeat(False)
            b.clicked.connect(lambda _=False, dd=d: self._do(
                f"Move aim {dd}", lambda m, n=self.aim_steps.value(): m.move_aim(dd, n)))
            pad.addWidget(b, r, c)
        self.aim_reset = QPushButton(QIcon.fromTheme("edit-undo"), "Reset position")
        self.aim_reset.setToolTip("Move the aim point back to its default position")
        self.aim_reset.clicked.connect(lambda: self._do("Reset aim point", lambda m: m.reset_aim()))
        row = QHBoxLayout()
        row.addWidget(self.aim_pad)
        row.addSpacing(16)
        row.addWidget(self.aim_reset, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        lay.addLayout(row)
        note = QLabel("The aim point isn't available while PIP/PBP is on.")
        _hint(note)
        lay.addWidget(note)
        lay.addStretch()
        return w

    def _profiles_tab(self) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        left = QVBoxLayout()
        self.profile_list = QListWidget()
        self.profile_list.itemDoubleClicked.connect(lambda _: self._restore_selected())
        self.profile_list.currentItemChanged.connect(lambda *_: self._profile_selected())
        left.addWidget(self.profile_list, 1)
        self.profile_info = QLabel("")
        self.profile_info.setWordWrap(True)
        _hint(self.profile_info)
        left.addWidget(self.profile_info)
        lay.addLayout(left, 1)

        buttons = QVBoxLayout()
        def button(text, icon, slot):
            b = QPushButton(QIcon.fromTheme(icon), text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
            return b
        self.btn_restore = button("Restore", "document-revert", self._restore_selected)
        buttons.addSpacing(12)
        button("Save current as new…", "document-save-as", self._save_new)
        self.btn_update = button("Update with current", "document-save", self._update_selected)
        self.btn_rename = button("Rename…", "edit-rename", self._rename_selected)
        self.btn_delete = button("Delete", "edit-delete", self._delete_selected)
        buttons.addStretch()
        lay.addLayout(buttons)
        self.reload_profiles()
        return w

    def reload_profiles(self) -> None:
        current = self._selected_profile()
        self.profile_list.clear()
        try:
            saved = profiles.load_all()
        except Exception as e:   # noqa: BLE001 - show any storage problem
            saved = {}
            self.profile_info.setText(str(e))
        for name, p in saved.items():
            item = QListWidgetItem(name)
            item.setToolTip(profiles.describe(p))
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.profile_list.addItem(item)
            if name == current:
                self.profile_list.setCurrentItem(item)
        if not saved:
            self.profile_info.setText(
                "No profiles yet. Set the monitor up the way you like it, then use "
                "\"Save current as new…\". Profiles are also in the tray menu.")
        self._profile_selected()

    def _selected_profile(self) -> str | None:
        item = self.profile_list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _profile_selected(self) -> None:
        name = self._selected_profile()
        for b in (self.btn_restore, self.btn_update, self.btn_rename, self.btn_delete):
            b.setEnabled(name is not None)
        if name:
            p = profiles.load_all().get(name, {})
            self.profile_info.setText(profiles.describe(p))

    def _restore_selected(self) -> None:
        name = self._selected_profile()
        if name and self.tray:
            self.tray.restore_profile(name)

    def _save_new(self) -> None:
        name, ok = QInputDialog.getText(self, "Save profile", "Name for the current monitor setup:")
        name = name.strip()
        if not ok or not name:
            return
        if name in profiles.load_all() and QMessageBox.question(
                self, "Save profile", f"Replace the existing profile '{name}'?") \
                != QMessageBox.StandardButton.Yes:
            return
        if self.tray:
            self.tray.save_profile(name)

    def _update_selected(self) -> None:
        name = self._selected_profile()
        if name and self.tray and QMessageBox.question(
                self, "Update profile",
                f"Replace '{name}' with the monitor's current setup?") \
                == QMessageBox.StandardButton.Yes:
            self.tray.save_profile(name)

    def _rename_selected(self) -> None:
        name = self._selected_profile()
        if not name:
            return
        new, ok = QInputDialog.getText(self, "Rename profile", "New name:", text=name)
        if ok and new.strip() and new.strip() != name:
            try:
                profiles.rename(name, new)
            except Exception as e:   # noqa: BLE001
                QMessageBox.warning(self, "Rename profile", str(e))
            self.reload_profiles()

    def _delete_selected(self) -> None:
        name = self._selected_profile()
        if name and QMessageBox.question(self, "Delete profile", f"Delete '{name}'?") \
                == QMessageBox.StandardButton.Yes:
            profiles.delete(name)
            self.reload_profiles()

    # -- state -> widgets --------------------------------------------------
    def update_state(self, s: dict) -> None:
        self.state = s
        self.tabs.setEnabled(True)
        self.title.setText(f"<b>{s['name']}</b>")

        _set_combo(self.input, s["input"])
        _set_combo(self.picture, s["picture"])
        self.picture.setEnabled(s["picture"] is not None)
        _set_combo(self.eyesaver, s["eyesaver"])
        self.brightness.show_value(s["brightness"])
        self.contrast.show_value(s["contrast"])
        self.blackeq.show_value(s["blackeq"])
        _set_combo(self.size, s["size"])
        _set_checked(self.freesync, s["freesync"])
        locked = []
        if s["picture"] is None:
            locked.append("picture mode")
        if s["brightness"] is None:
            locked.append("brightness and contrast")
        self.picture_note.setText(
            f"Locked by Eye Saver or PIP/PBP: {', '.join(locked)}." if locked else "")

        on = s["mode"] != "off"
        _set_checked(self.mode_buttons[s["mode"]], True) if s["mode"] in self.mode_buttons else None
        self.sources_box.setEnabled(on)
        if on:
            # Hide the other side's source (it would duplicate the picture);
            # the Swap button moves it instead.
            for box, other in ((self.main_src, s["sub"]), (self.sub_src, s["main"])):
                for i in range(box.count()):
                    box.view().setRowHidden(i, box.itemData(i) == other)
            _set_combo(self.main_src, s["main"])
            _set_combo(self.sub_src, s["sub"])
            _set_combo(self.sound, s["sound"])
        pip = s["mode"] == "pip"
        self.pip_box.setEnabled(pip)
        _set_checked(self.pip_size_buttons[s["pip_size"]], True)
        for pos, b in self.pip_pos_buttons.items():
            _set_checked(b, pos == s["pip_position"])

        lt = s["lighting"]
        _set_checked(self.light_on, lt["on"])
        _set_checked(self.coresync, lt["coresync"])
        manual = lt["on"] and not lt["coresync"]
        self.effect.setEnabled(manual)
        _set_combo(self.effect, lt["effect"])
        self.palette_box.setEnabled(manual and lt["colour"] is not None)
        for i, b in enumerate(self.swatches):
            _set_checked(b, i == lt["colour"])

        style, x, y = s.get("aim", (0, None, None))
        i = self.aim_style.findData(style)
        self.aim_style.blockSignals(True)
        self.aim_style.setCurrentIndex(i)
        self.aim_style.blockSignals(False)
        self.aim_pad.setEnabled(style not in (0, None) and not on)
        self.aim_reset.setEnabled(style not in (0, None) and not on)
        self.aim_style.setEnabled(not on)
        self.aim_pos.setText(f"x = {x}, y = {y}" if x is not None else "–")
