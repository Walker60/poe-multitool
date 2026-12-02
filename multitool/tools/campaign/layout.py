"""The campaign layout guide window: zone layout images and navigation tips for the current zone.

A second window of the same CampaignTool, separate from the checklist overlay.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QScrollArea, QSizeGrip, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)

from .overlay import STYLE
from .zone_images import act_tips, images_for, tips_for

if TYPE_CHECKING:
    from .tool import CampaignTool


class _ZoneImage(QWidget):
    """A zone layout image scaled to the available width, keeping its aspect ratio."""
    MAX_H = 520

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.pix = QPixmap(str(path))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

    def _size_for(self, w: int) -> tuple[int, int]:
        if self.pix.isNull() or self.pix.width() == 0:
            return 0, 0
        h = round(w * self.pix.height() / self.pix.width())
        if h > self.MAX_H:
            w, h = round(self.MAX_H * self.pix.width() / self.pix.height()), self.MAX_H
        return w, h

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._size_for(w)[1]

    def sizeHint(self):
        w, h = self._size_for(360)
        return QSize(w, h)

    def paintEvent(self, _e):
        w, h = self._size_for(self.width())
        if not w:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap((self.width() - w) // 2, 0, w, h, self.pix)


class _Header(QWidget):
    def __init__(self, win: "LayoutOverlay"):
        super().__init__(win)
        self.win = win
        self._drag: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.win.locked:
            self._drag = e.globalPosition().toPoint() - self.win.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.win.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.win.geometry_changed()


class LayoutOverlay(QWidget):
    """Frameless always-on-top window showing layout images and tips for the current zone."""

    def __init__(self, tool: "CampaignTool"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Campaign Layout Guide")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(260, 200)
        self.locked = bool(self.settings.get("layout.locked"))
        self._zone, self._act = "", 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = _Header(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel("Layout guide", objectName="Title")
        self.title.setWordWrap(True)
        self.sub = QLabel(objectName="Sub")
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.img_btn = self._btn("🗺", "Show / hide layout images", lambda: self._toggle("show_images"))
        self.tip_btn = self._btn("💡", "Show / hide tips", lambda: self._toggle("show_tips"))
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.close_btn = self._btn("✕", "Hide layout guide (hotkey shows it again)", self.hide)
        for b in (self.img_btn, self.tip_btn, self.lock_btn):
            b.setCheckable(True)
        for b in (self.img_btn, self.tip_btn, self.lock_btn, self.close_btn):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.host = QWidget(objectName="Steps")
        self.body = QVBoxLayout(self.host)
        self.body.setContentsMargins(0, 0, 4, 0)
        self.body.setSpacing(6)
        self.scroll.setWidget(self.host)
        root.addWidget(self.scroll, 1)

        foot = QHBoxLayout()
        foot.addStretch(1)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_geometry)
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("campaign.opacity", 0.92)))
        self._sync_buttons()

    # ----- helpers -----
    def _btn(self, text, tip, slot) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(slot)
        return b

    def _restore_geometry(self):
        geo = self.settings.get("layout.geometry")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        self.setGeometry(screen.right() - 820, screen.top() + 120, 400, 560)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("layout.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def _toggle(self, key: str):
        self.settings.set(f"layout.{key}", not self.settings.get(f"layout.{key}"))
        self._sync_buttons()
        self.show_zone(self._zone, self._act)

    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set("layout.locked", self.locked)
        self._sync_buttons()

    def _sync_buttons(self):
        self.img_btn.setChecked(bool(self.settings.get("layout.show_images")))
        self.tip_btn.setChecked(bool(self.settings.get("layout.show_tips")))
        self.lock_btn.setChecked(self.locked)
        self.lock_btn.setText("🔒" if self.locked else "🔓")
        self.grip.setVisible(not self.locked)
        self.header.setCursor(Qt.ArrowCursor if self.locked else Qt.SizeAllCursor)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    # ----- content -----
    def _clear(self):
        while self.body.count():
            it = self.body.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    @staticmethod
    def _label(html: str, style: str = "") -> QLabel:
        lbl = QLabel(html)
        lbl.setWordWrap(True)
        lbl.setTextFormat(Qt.RichText)
        if style:
            lbl.setStyleSheet(style)
        return lbl

    def show_zone(self, zone: str, act: int):
        """Show the layout images and tips for a zone (in-game zone name)."""
        changed = (zone, act) != (self._zone, self._act)
        self._zone, self._act = zone, act
        self.title.setText(zone or "Layout guide")
        self.sub.setText(f"Act {act}" if act else "")
        self._clear()
        s = self.settings
        show_img, show_tips = s.get("layout.show_images"), s.get("layout.show_tips")
        images = images_for(zone) if show_img else []
        tips = tips_for(zone) if show_tips else []
        for path in images:
            self.body.addWidget(_ZoneImage(path))
        if tips:
            items = "".join(f"<li style='margin-bottom:3px'>{t}</li>" for t in tips)
            self.body.addWidget(self._label(f"<ul style='margin-left:-18px'>{items}</ul>"))
        general = act_tips(act) if show_tips else []
        if show_tips and not tips and not images_for(zone):
            self.body.addWidget(self._label("<i>No layout info for this zone.</i>", "color:#8a8f98;"))
        if general:
            items = "".join(f"<li>{t}</li>" for t in general)
            self.body.addWidget(self._label(
                f"<b style='color:#f2d27a'>Act {act} notes</b><ul style='margin-left:-18px'>{items}</ul>",
                "background:#1f2630; border-radius:5px; padding:4px 8px; font-size:11px; color:#c9ced6;"))
        if not show_img and not show_tips:
            self.body.addWidget(self._label("<i>Images and tips are both hidden (🗺 / 💡).</i>",
                                            "color:#8a8f98;"))
        self.body.addStretch(1)
        if changed:
            self.scroll.verticalScrollBar().setValue(0)
