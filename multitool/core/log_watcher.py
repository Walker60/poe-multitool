"""Tail the game's Client.txt and emit high-level events."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QTimer, Signal

from .logparse import AreaEvent, LevelEvent, SceneEvent, parse_line

BACKFILL_BYTES = 2 * 1024 * 1024


class LogWatcher(QObject):
    # zone name, area code ("" if unknown), area level (0 if unknown), is_backfill
    zone_entered = Signal(str, str, int, bool)
    level_up = Signal(str, str, int, bool)  # character, class, level, is_backfill
    status_changed = Signal(str)

    def __init__(self, parent=None, interval_ms: int = 250):
        super().__init__(parent)
        self.path = ""
        self._pos = 0
        self._buf = b""
        self._area: AreaEvent | None = None
        self._missing = False          # the file couldn't be read at the last check
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.poll)
        self.status = "No log file set"

    def _set_status(self, text: str) -> None:
        if text != self.status:
            self.status = text
            self.status_changed.emit(text)

    def start(self, path: str) -> None:
        self.stop()
        self.path = path
        self._buf, self._area, self._pos = b"", None, 0
        self._missing = False
        self._timer.start()  # keep polling even if the file is missing: it may appear later
        if not path:
            self._set_status("No log file set")
            return
        try:
            self._backfill()
        except OSError:      # missing, or locked / deleted between checks: poll() retries
            self._mark_missing()

    def _mark_missing(self) -> None:
        self._missing = True
        self._set_status(f"Log file not found: {self.path}")

    def stop(self) -> None:
        self._timer.stop()

    def _backfill(self) -> None:
        """Replay the end of the log so we know the current zone and character."""
        size = os.path.getsize(self.path)
        start = max(0, size - BACKFILL_BYTES)
        with open(self.path, "rb") as f:
            f.seek(start)
            data = f.read(size - start)   # poll() picks up anything written after `size`
        if start > 0:
            data = data.split(b"\n", 1)[-1]  # drop partial first line
        last: dict[str, tuple] = {}    # only the latest zone and level matter for a replay
        # A trailing line without "\n" may still be being written: leave it for poll().
        complete, _, partial = data.rpartition(b"\n")
        size -= len(partial)
        for raw in complete.splitlines():
            ev = self._interpret(raw.decode("utf-8", errors="replace"))
            if ev:
                last[ev[0]] = ev[1]
        if "level" in last:
            self.level_up.emit(*last["level"], True)
        if "zone" in last:
            self.zone_entered.emit(*last["zone"], True)
        self._pos = size
        self._missing = False
        self._set_status(f"Watching {self.path}")

    def _interpret(self, line: str) -> tuple[str, tuple] | None:
        """("zone", (name, code, level)) or ("level", (character, class, level)) for a line
        that changes either; tracks the area that the next scene line belongs to."""
        ev = parse_line(line)
        if isinstance(ev, AreaEvent):
            self._area = ev
        elif isinstance(ev, SceneEvent):
            a = self._area
            return "zone", (ev.name, a.code if a else "", a.level if a else 0)
        elif isinstance(ev, LevelEvent):
            return "level", (ev.character, ev.char_class, ev.level)
        return None

    def poll(self) -> None:
        if not self.path:
            return
        try:
            size = os.path.getsize(self.path)
        except OSError:
            self._mark_missing()
            return
        if self._missing:
            if self._pos == 0 or self._pos > size:
                # First sight of the file (or it was replaced): replay its end as backfill
                # instead of streaming the whole, possibly huge, log as live events.
                self._buf, self._area = b"", None
                try:
                    self._backfill()
                except OSError:
                    pass
                return
            self._missing = False
            self._set_status(f"Watching {self.path}")
        if size < self._pos:  # truncated / replaced
            self._pos, self._buf = 0, b""
        if size == self._pos:
            return
        try:
            with open(self.path, "rb") as f:
                f.seek(self._pos)
                chunk = f.read(size - self._pos)
        except OSError:
            return
        self._pos += len(chunk)
        self._buf += chunk
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            self._handle(raw.decode("utf-8", errors="replace"))

    def _handle(self, line: str) -> None:
        ev = self._interpret(line)
        if ev:
            (self.zone_entered if ev[0] == "zone" else self.level_up).emit(*ev[1], False)
