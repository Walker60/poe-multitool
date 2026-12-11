"""Map timer overlay: time in the current map and, during a session, time spent outside maps."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QToolButton, QVBoxLayout

from multitool.ui.overlay import DragHeader, OverlayWindow, ask_text, clear_menu

from .tracker import fmt_duration

if TYPE_CHECKING:
    from .tool import MapTimerTool

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 235); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 12px; font-weight: 600; color: #f2d27a; }
#Name { color: #aab0b9; font-size: 12px; }
#Time { font-size: 18px; font-weight: 600; color: #e6e9ee; font-family: Consolas, monospace; }
#Time[paused="true"] { color: #6b7079; }
#Footer { color: #8a8f98; font-size: 11px; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 1px 5px; font-size: 12px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QToolButton:checked { background: #3a3f47; border-radius: 4px; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
QMenu::item:disabled { color: #6b7079; }
"""


class MapTimerOverlay(OverlayWindow):
    def __init__(self, tool: "MapTimerTool"):
        super().__init__(tool.settings, "maps", "Map Timer", min_size=(170, 60),
                         default_geometry=("right", 260, 40, 230, 96), default_opacity=0.92, style=STYLE)
        self.tool = tool

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 6, 8, 6)
        root.setSpacing(2)

        self.header = DragHeader(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.title = QLabel("Map Timer", objectName="Title")
        h.addWidget(self.title, 1)
        self.menu_btn = self._btn("☰", "Session and options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position", self.toggle_lock)
        self.lock_btn.setCheckable(True)
        close = self._btn("✕", "Hide (or the hotkey)", self.hide)
        for b in (self.menu_btn, self.lock_btn, close):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(0)
        self.map_name = QLabel(objectName="Name")
        self.map_time = QLabel(objectName="Time")
        self.out_name = QLabel("Outside maps", objectName="Name")
        self.out_time = QLabel(objectName="Time")
        for t in (self.map_time, self.out_time):
            t.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(self.map_name, 0, 0)
        grid.addWidget(self.map_time, 0, 1)
        grid.addWidget(self.out_name, 1, 0)
        grid.addWidget(self.out_time, 1, 1)
        grid.setColumnStretch(0, 1)
        root.addLayout(grid)

        self.footer = QLabel(objectName="Footer")
        self.footer.hide()
        root.addWidget(self.footer)

        self.finish_setup()
        self.refresh()

    def _show(self, key: str) -> bool:
        return bool(self.settings.get(f"maps.{key}", True))

    def refresh(self):
        """Update the timers (called every second while visible, and on changes)."""
        now = time.time()
        tr = self.tool.tracker
        show_map = self._show("show_map_timer")
        show_out = self._show("show_outside_timer") and tr.session is not None
        if tr.current is None:
            self.map_name.setText("No map yet")
        else:
            lvl = f"  (lvl {tr.current.level})" if tr.current.level else ""
            self.map_name.setText(f"{tr.current.name}{lvl}" if tr.in_map else f"{tr.current.name} · paused")
        self.map_name.setToolTip(self.map_name.text())
        self.map_time.setText(fmt_duration(tr.map_elapsed(now)) if tr.current else "—")
        self._set_paused(self.map_time, not tr.in_map)
        self.out_time.setText(fmt_duration(tr.outside_elapsed(now)))
        self._set_paused(self.out_time, tr.in_map)
        changed = False
        for w, on in ((self.map_name, show_map), (self.map_time, show_map),
                      (self.out_name, show_out), (self.out_time, show_out)):
            if w.isVisibleTo(self) != on:
                w.setVisible(on)
                changed = True
        if tr.session is None:
            self.title.setText("Map Timer")
        else:
            self.title.setText(f"Map Timer · {tr.session['name'] or 'session'}")
        self.title.setToolTip(self.title.text())
        if changed:
            self._fit()

    @staticmethod
    def _set_paused(label: QLabel, paused: bool):
        if label.property("paused") != paused:
            label.setProperty("paused", paused)
            label.style().unpolish(label)
            label.style().polish(label)

    def _fit(self):
        """Shrink or grow the height to the rows shown (the width is the user's)."""
        self.layout().activate()
        self.resize(self.width(), self.sizeHint().height())

    def flash(self, message: str):
        self.footer.show()
        super().flash(message)
        self._fit()

    def footer_idle(self):
        if self.footer is not None:
            self.footer.setText("")
            self.footer.hide()
            self._fit()

    def _rename(self):
        s = self.tool.tracker.session
        if s is not None:
            name, ok = ask_text(self, "Rename session", "Session name:", s["name"])
            if ok:
                self.tool.rename_current(name)

    def _build_menu(self):
        clear_menu(self.menu)
        if self.tool.tracker.session is None:
            self.menu.addAction("Start session", self.tool.start_session)
        else:
            self.menu.addAction("Rename session…", self._rename)
            self.menu.addAction("End session", self.tool.end_session)
        self.menu.addSeparator()
        for key, label in (("show_map_timer", "Show map timer"), ("show_outside_timer", "Show outside-map timer")):
            a = self.menu.addAction(label)
            a.setCheckable(True)
            a.setChecked(self._show(key))
            a.triggered.connect(lambda on, k=key: self.settings.set(f"maps.{k}", on))
        self.menu.addAction("Open session stats", self.tool.open_page)
        self.add_opacity_slider(self.menu)
