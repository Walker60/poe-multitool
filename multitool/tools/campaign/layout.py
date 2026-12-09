"""The campaign layout guide window: zone layout images and navigation tips for the current zone.

A second window of the same CampaignTool, separate from the checklist overlay.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import TYPE_CHECKING

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizeGrip,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from multitool.ui.overlay import DragHeader, OverlayWindow

from .overlay import STYLE
from .zone_images import act_tips, images_for, tips_for

if TYPE_CHECKING:
    from .tool import CampaignTool


_PIXMAPS: "OrderedDict[str, QPixmap]" = OrderedDict()
_PIXMAP_CACHE = 8               # zone images kept decoded (a zone has one to three)


def _pixmap(path) -> QPixmap:
    """The decoded image, from a small cache: going back and forth between zones (or toggling
    sections) doesn't decode the large webp files again."""
    key = str(path)
    pm = _PIXMAPS.get(key)
    if pm is None:
        pm = QPixmap(key)
        _PIXMAPS[key] = pm
        while len(_PIXMAPS) > _PIXMAP_CACHE:
            _PIXMAPS.popitem(last=False)
    else:
        _PIXMAPS.move_to_end(key)
    return pm


class _ZoneImage(QWidget):
    """A zone layout image scaled to the available width, keeping its aspect ratio."""
    MAX_H = 520

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.pix = _pixmap(path)
        self._scaled: QPixmap | None = None     # self.pix at the size last painted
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
        dpr = self.devicePixelRatioF()
        size = QSize(round(w * dpr), round(h * dpr))
        if self._scaled is None or self._scaled.size() != size:
            # Smooth-scaling the full image is slow: do it once per size, not on every repaint.
            self._scaled = self.pix.scaled(size, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self._scaled.setDevicePixelRatio(dpr)
        p = QPainter(self)
        p.drawPixmap((self.width() - w) // 2, 0, self._scaled)
        p.end()


class LayoutOverlay(OverlayWindow):
    """Frameless always-on-top window showing layout images and tips for the current zone."""

    def __init__(self, tool: "CampaignTool"):
        # Shares the checklist overlay's opacity slider (campaign.opacity).
        super().__init__(tool.settings, "layout", "Campaign Layout Guide", min_size=(260, 200),
                         default_geometry=("right", 820, 120, 400, 560), default_opacity=0.92,
                         style=STYLE, opacity_key="campaign.opacity")
        self.tool = tool
        self._zone, self._act = "", 0
        self._shown: tuple | None = None   # what the body currently shows

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = DragHeader(self)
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
        self.menu_btn = self._btn("☰", "Show / hide sections")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        self.menu = QMenu(self.menu_btn)
        self.menu_btn.setMenu(self.menu)
        self._actions: dict[str, QAction] = {}
        for key, name in (("show_act_notes", "act notes"), ("show_images", "layout image"),
                          ("show_tips", "layout tips")):
            a = QAction(f"Show {name}", self.menu, checkable=True)
            a.toggled.connect(lambda checked, k=key: self._toggle(k, checked))
            self.menu.addAction(a)
            self._actions[key] = a
        self.add_opacity_slider(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.close_btn = self._btn("✕", "Hide layout guide (hotkey shows it again)", self.hide)
        self.lock_btn.setCheckable(True)
        for b in (self.menu_btn, self.lock_btn, self.close_btn):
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

        self.finish_setup()
        self._sync_toggles()

    # ----- helpers -----
    def _toggle(self, key: str, checked: bool):
        self.settings.set(f"layout.{key}", checked)     # the checkmark and the setting always agree
        self.show_zone(self._zone, self._act)

    def _sync_toggles(self):
        for key, a in self._actions.items():
            a.blockSignals(True)
            a.setChecked(bool(self.settings.get(f"layout.{key}")))
            a.blockSignals(False)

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
        s = self.settings
        show_img, show_tips = bool(s.get("layout.show_images")), bool(s.get("layout.show_tips"))
        show_notes = bool(s.get("layout.show_act_notes"))
        key = (zone, act, show_img, show_tips, show_notes)
        if key == self._shown:
            return      # refresh() runs on every tick and log event: don't reload the images
        self._shown = key
        changed = (zone, act) != (self._zone, self._act)
        self._zone, self._act = zone, act
        self.title.setText(zone or "Layout guide")
        self.sub.setText(f"Act {act}" if act else "")
        self._clear()
        zone_images = images_for(zone)
        images = zone_images if show_img else []
        tips = tips_for(zone) if show_tips else []
        for path in images:
            self.body.addWidget(_ZoneImage(path))
        if tips:
            items = "".join(f"<li style='margin-bottom:3px'>{t}</li>" for t in tips)
            self.body.addWidget(self._label(f"<ul style='margin-left:-18px'>{items}</ul>"))
        general = act_tips(act) if show_notes else []
        if show_tips and not tips and not zone_images:
            self.body.addWidget(self._label("<i>No layout info for this zone.</i>", "color:#8a8f98;"))
        if general:
            items = "".join(f"<li>{t}</li>" for t in general)
            self.body.addWidget(self._label(
                f"<b style='color:#f2d27a'>Act {act} notes</b><ul style='margin-left:-18px'>{items}</ul>",
                "background:#1f2630; border-radius:5px; padding:4px 8px; font-size:11px; color:#c9ced6;"))
        if not show_img and not show_tips and not show_notes:
            self.body.addWidget(self._label("<i>Everything is hidden (see the ☰ menu).</i>",
                                            "color:#8a8f98;"))
        self.body.addStretch(1)
        if changed:
            self.scroll.verticalScrollBar().setValue(0)
