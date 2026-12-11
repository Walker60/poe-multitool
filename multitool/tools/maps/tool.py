"""Map Timer tool: times atlas maps and map sessions, with an overlay and session stats."""
from __future__ import annotations

import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QAbstractItemView, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QListWidget,
                               QListWidgetItem, QMessageBox, QPushButton, QSplitter, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from multitool.core import sendkeys
from multitool.tools.base import HotkeyAction, Tool

from .overlay import MapTimerOverlay
from .store import MapSessionsStore
from .tracker import MapTracker, fmt_duration, session_label, session_stats

TICK_MS = 1000              # overlay / live stats refresh
GAME_CHECK_MS = 5000        # how often to look for the game window (a closed game ends the session)
SAVE_OPEN_S = 30            # the running session is also saved this often, besides on zone changes
CURRENT = "__current__"     # session list id of the running session


def _when(epoch: float) -> str:
    return datetime.fromtimestamp(epoch).strftime("%d %b %H:%M")


class MapTimerTool(Tool):
    id = "maps"
    name = "Map Timer"
    description = ("Times each atlas map you run (going back in through a portal carries on its timer) and, "
                   "during a session, the time you spend between maps. Session stats show every map's time "
                   "and averages by map.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.tracker = MapTracker()
        self.store = MapSessionsStore()
        self._page: QWidget | None = None
        self._game_seen = False
        self._last_open_save = 0.0
        self.overlay = MapTimerOverlay(self)

        self._tick = QTimer(interval=TICK_MS)
        self._tick.timeout.connect(self._on_tick)
        self._tick.start()
        self._game_check = QTimer(interval=GAME_CHECK_MS)
        self._game_check.timeout.connect(self._check_game)
        self._game_check.start()

        ctx.log.area_entered.connect(self.on_area_entered)
        self.settings.changed.connect(self._on_setting)
        self.store.changed.connect(self._fill_sessions)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("maps_toggle", "Show / hide map timer overlay", self.overlay.toggle_visible),
                HotkeyAction("maps_session", "Start / end map session", self.toggle_session)]

    def on_game_changed(self, game: str):
        now = time.time()
        self.end_session(now)
        self.tracker.stop(now)
        self._refresh()

    def shutdown(self):
        self.end_session()

    def _on_setting(self, key: str):
        if key == "maps.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key.startswith("maps.show_"):
            self.overlay.refresh()

    # ----- events -----
    def on_area_entered(self, name: str, code: str, level: int, seed: int, backfill: bool):
        if backfill:
            return              # time spent before MultiTool started can't be known
        now = time.time()
        self.tracker.enter(name, code, level, seed, now)
        self._save_open(now)
        self._refresh()

    def _check_game(self):
        if sendkeys.game_window_open():
            self._game_seen = True
            return
        if not self._game_seen:
            return
        self._game_seen = False
        now = time.time()
        had_session = self.tracker.session is not None
        self.end_session(now)
        self.tracker.stop(now)
        if had_session:
            self.overlay.flash("Session ended (game closed)")
        self._refresh()

    def _on_tick(self):
        now = time.time()
        if self.overlay.isVisible():
            self.overlay.refresh()
        if self.tracker.session is not None:
            if now - self._last_open_save >= SAVE_OPEN_S:
                self._save_open(now)
            if self._page is not None and self._page.isVisible():
                self._update_status()
                if self._selected() == CURRENT:
                    self._show_session()

    def _save_open(self, now: float):
        if self.tracker.session is not None:
            self.store.save_open(self.tracker.snapshot(now))
            self._last_open_save = now

    # ----- sessions -----
    def start_session(self):
        if self.tracker.session is None:
            now = time.time()
            self.tracker.start_session(now)
            self._save_open(now)
            self.overlay.present()
            self._fill_sessions()
            self._refresh()

    def end_session(self, now: float | None = None):
        record = self.tracker.end_session(now or time.time())
        if record is not None:
            self.store.add(record)          # emits changed: the list is refilled
            self._select(record["id"])
            self._refresh()

    def rename_current(self, name: str):
        """Name the running session."""
        if self.tracker.session is not None and self.tracker.session["name"] != name.strip():
            self.tracker.session["name"] = name.strip()
            self._save_open(time.time())
            self._fill_sessions()
            self._refresh()

    def toggle_session(self):
        if self.tracker.session is None:
            self.start_session()
        else:
            self.end_session()

    def _refresh(self):
        self.overlay.refresh()
        self._update_status()

    # ----- main window page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        hint = QLabel("The map timer starts when you enter an atlas map and stops when you leave it; going "
                      "back into the same map carries on its time. Start a session to keep the maps you run "
                      "and to time the gaps between them. A session ends with <b>End session</b>, when the "
                      "game closes, or when MultiTool quits.")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        top = QHBoxLayout()
        self.session_btn = QPushButton()
        self.session_btn.clicked.connect(self.toggle_session)
        self.status = QLabel()
        show = QPushButton("Show overlay")
        show.clicked.connect(self.overlay.present)
        top.addWidget(self.session_btn)
        top.addWidget(self.status, 1)
        top.addWidget(show)
        lay.addLayout(top)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.session_list = QListWidget()
        self.session_list.currentItemChanged.connect(lambda *_: self._show_session())
        self.session_list.itemDoubleClicked.connect(lambda _: self._rename())
        ll.addWidget(self.session_list, 1)
        row = QHBoxLayout()
        self.rename_btn = QPushButton("Rename")
        self.rename_btn.setToolTip("Name the selected session (or double-click it)")
        self.rename_btn.clicked.connect(self._rename)
        self.delete_btn = QPushButton("Delete")
        self.delete_btn.clicked.connect(self._delete)
        row.addWidget(self.rename_btn)
        row.addWidget(self.delete_btn)
        ll.addLayout(row)
        split.addWidget(left)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.session_title = QLabel()
        self.session_title.setStyleSheet("font-size:15px; font-weight:600; color:#f2d27a;")
        rl.addWidget(self.session_title)
        summary = QGridLayout()
        self.summary: dict[str, QLabel] = {}
        for i, (key, label) in enumerate((("map_count", "Maps run"), ("total_seconds", "Session time"),
                                          ("avg_map_seconds", "Average per map"),
                                          ("map_seconds", "Time in maps"),
                                          ("outside_seconds", "Time outside maps"))):
            name = QLabel(label)
            name.setStyleSheet("color:#8a8f98;")
            value = QLabel()
            value.setStyleSheet("font-size:15px; font-weight:600;")
            summary.addWidget(name, 0, i)
            summary.addWidget(value, 1, i)
            self.summary[key] = value
        rl.addLayout(summary)
        rl.addWidget(QLabel("<b>Maps run</b>"))
        self.runs_table = self._table(["#", "Map", "Level", "Time"])
        rl.addWidget(self.runs_table, 3)
        rl.addWidget(QLabel("<b>Average by map</b>"))
        self.names_table = self._table(["Map", "Runs", "Average", "Best"])
        rl.addWidget(self.names_table, 2)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 560])
        lay.addWidget(split, 1)

        self._page = w
        self._fill_sessions()
        self._update_status()
        return w

    @staticmethod
    def _table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        hh = t.horizontalHeader()
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(56)          # room for h:mm:ss
        for i in range(len(headers)):
            hh.setSectionResizeMode(i, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1 if headers[0] == "#" else 0, QHeaderView.Stretch)
        return t

    def _update_status(self):
        if self._page is None:
            return
        s = self.tracker.session
        self.session_btn.setText("End session" if s else "Start session")
        if s:
            named = f"“{s['name']}” " if s["name"] else ""
            self.status.setText(f"Session {named}running since {_when(s['started'])}, "
                                f"{len(s['runs'])} map{'s' if len(s['runs']) != 1 else ''} so far.")
        else:
            self.status.setText("No session running.")

    def _selected(self) -> str | None:
        item = self.session_list.currentItem() if self._page is not None else None
        return item.data(Qt.UserRole) if item is not None else None

    def _select(self, session_id: str):
        if self._page is None:
            return
        for i in range(self.session_list.count()):
            if self.session_list.item(i).data(Qt.UserRole) == session_id:
                self.session_list.setCurrentRow(i)
                return

    def _fill_sessions(self):
        if self._page is None:
            return
        keep = self._selected()
        self.session_list.blockSignals(True)
        self.session_list.clear()
        if self.tracker.session is not None:
            item = QListWidgetItem(f"● {self.tracker.session['name'] or 'Current session'}")
            item.setData(Qt.UserRole, CURRENT)
            self.session_list.addItem(item)
        for s in reversed(self.store.sessions()):
            st = session_stats(s)
            n = st["map_count"]
            when = _when(s["started"])
            label = f"{s['name']} · {when}" if s.get("name") else when
            item = QListWidgetItem(f"{label} · {n} map{'s' if n != 1 else ''} · "
                                   f"{fmt_duration(st['total_seconds'])}")
            item.setData(Qt.UserRole, s["id"])
            self.session_list.addItem(item)
        self.session_list.blockSignals(False)
        ids = [self.session_list.item(i).data(Qt.UserRole) for i in range(self.session_list.count())]
        if ids:
            self.session_list.setCurrentRow(ids.index(keep) if keep in ids else 0)
        self._show_session()

    def _show_session(self):
        if self._page is None:
            return
        sid = self._selected()
        now = time.time()
        session = self.tracker.snapshot(now) if sid == CURRENT else (self.store.get(sid) if sid else None)
        self.delete_btn.setEnabled(sid not in (None, CURRENT))
        self.rename_btn.setEnabled(session is not None)
        if session is None:
            self.session_title.setText("")
            for v in self.summary.values():
                v.setText("—")
            self.runs_table.setRowCount(0)
            self.names_table.setRowCount(0)
            return
        st = session_stats(session, now)
        when = _when(session["started"])
        self.session_title.setText(f"{session['name']}  ·  {when}" if session.get("name") else when)
        self.summary["map_count"].setText(str(st["map_count"]))
        for key in ("total_seconds", "avg_map_seconds", "map_seconds", "outside_seconds"):
            self.summary[key].setText(fmt_duration(st[key]))
        self._fill_table(self.runs_table, [
            (str(i), m["name"], str(m["level"] or ""), fmt_duration(m["seconds"]))
            for i, m in enumerate(st["runs"], 1)], left=1)
        self._fill_table(self.names_table, [
            (name, str(n), fmt_duration(avg), fmt_duration(best)) for name, n, avg, best in st["by_name"]], left=0)

    @staticmethod
    def _fill_table(table: QTableWidget, rows: list[tuple[str, ...]], left: int):
        """Fill `table`; column `left` (the map name) is left-aligned, the figures right-aligned."""
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, text in enumerate(row):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignVCenter | (Qt.AlignLeft if c == left else Qt.AlignRight))
                table.setItem(r, c, item)

    def _rename(self):
        sid = self._selected()
        s = self.tracker.session if sid == CURRENT else (self.store.get(sid) if sid else None)
        if s is None:
            return
        name, ok = QInputDialog.getText(self._page, "Rename session", "Session name:", text=s["name"])
        if not ok:
            return
        if sid == CURRENT:
            self.rename_current(name)
        else:
            self.store.rename(sid, name)

    def _delete(self):
        sid = self._selected()
        s = self.store.get(sid) if sid and sid != CURRENT else None
        if s and QMessageBox.question(self._page, "Delete session",
                                      f"Delete the session “{session_label(s, _when(s['started']))}”?"
                                      ) == QMessageBox.Yes:
            self.store.delete(sid)
