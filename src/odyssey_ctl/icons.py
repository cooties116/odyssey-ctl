"""Small drawn icons for the PBP/PIP layouts (no image files needed)."""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication

# Width share of the wide picture in the wide-left / wide-right layouts (approximate).
WIDE_SHARE = 2 / 3


def _colours() -> tuple[QColor, QColor, QColor]:
    pal = QApplication.palette()
    main = pal.color(QPalette.ColorRole.Highlight)
    sub = pal.color(QPalette.ColorRole.Mid)
    frame = pal.color(QPalette.ColorRole.WindowText)
    return main, sub, frame


def layout_icon(mode: str, width: int = 64, height: int = 24, scale: float = 2.0,
                aspect: float = 32 / 9) -> QIcon:
    """Draw a 'screen' showing the layout. Main/left is the highlight colour.

    Use a smaller aspect (e.g. 2.0) for tiny square menu icons so the split
    stays readable.
    """
    pm = QPixmap(int(width * scale), int(height * scale))
    pm.setDevicePixelRatio(scale)
    pm.fill(Qt.GlobalColor.transparent)
    main, sub, frame = _colours()

    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Screen rectangle at the given aspect ratio, centred.
    sw = width - 2
    sh = min(height - 2, sw / aspect)
    screen = QRectF((width - sw) / 2, (height - sh) / 2, sw, sh)
    gap = max(1.0, sw * 0.02)

    def box(r: QRectF, colour: QColor) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawRoundedRect(r, 1.5, 1.5)

    if mode == "off":
        box(screen, main)
    elif mode in ("pbp", "wide-left", "wide-right"):
        share = {"pbp": 0.5, "wide-left": WIDE_SHARE, "wide-right": 1 - WIDE_SHARE}[mode]
        left_w = (sw - gap) * share
        box(QRectF(screen.left(), screen.top(), left_w, sh), main)
        box(QRectF(screen.left() + left_w + gap, screen.top(), sw - left_w - gap, sh), sub)
    elif mode == "pip":
        box(screen, main)
        pw, ph = sw * 0.28, sh * 0.42
        inset = QRectF(screen.right() - pw - gap * 2, screen.bottom() - ph - gap * 2, pw, ph)
        p.setPen(QPen(frame, 1))
        p.setBrush(sub)
        p.drawRoundedRect(inset, 1, 1)

    p.setPen(QPen(frame, 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(screen, 1.5, 1.5)
    p.end()
    return QIcon(pm)
