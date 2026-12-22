"""Tail the game's Client.txt and emit high-level events."""
from __future__ import annotations

import os

from PySide6.QtCore import QObject, QTimer, Signal

from .logparse import (AreaEvent, DeathEvent, LevelEvent, PresenceEvent, SceneEvent,
                       parse_line)

BACKFILL_BYTES = 2 * 1024 * 1024


def _file_id(st: os.stat_result) -> tuple[int, int] | None:
    """Which file this is (volume, file index), or None where the system doesn't say."""
    return (st.st_dev, st.st_ino) if st.st_ino else None


class LogWatcher(QObject):
    # zone name, area code ("" if unknown), area level (0 if unknown), is_backfill
    zone_entered = Signal(str, str, int, bool)
    # the same, with the instance seed (0 if unknown): name, code, level, seed, is_backfill.
    # The seed is passed as a Python int (object): seeds go past 2^31, which overflows a Qt int.
    area_entered = Signal(str, str, int, object, bool)
    level_up = Signal(str, str, int, bool)  # character, class, level, is_backfill
    # The character being played, or its level, changed: name, class ("" if unknown),
    # level (0 if unknown), is_backfill. Comes from level-ups and deaths.
    character_changed = Signal(str, str, int, bool)
    own_character_found = Signal(str)       # a name not seen before is one of yours: save it
    status_changed = Signal(str)

    def __init__(self, parent=None, interval_ms: int = 250):
        super().__init__(parent)
        self.path = ""
        self._pos = 0
        self._buf = b""
        self._area: AreaEvent | None = None
        self._missing = False          # the file couldn't be read at the last check
        self._file: tuple[int, int] | None = None   # the file being read, to spot a replacement
        self.own: dict[str, tuple[str, int]] = {}   # your characters: name -> (class, level)
        self._others: set[str] = set()              # names seen joining or leaving your area
        self.current = ""                           # the character being played, "" if unknown
        self._emitted: tuple | None = None          # last character_changed payload
        self._timer = QTimer(self)
        self._timer.setInterval(interval_ms)
        self._timer.timeout.connect(self.poll)
        self.status = "No log file set"

    def _set_status(self, text: str) -> None:
        if text != self.status:
            self.status = text
            self.status_changed.emit(text)

    def set_known_characters(self, names) -> None:
        """Seed your characters (saved from earlier runs), so a death line is recognised as
        yours even if the name was seen joining your area."""
        self.own = {n: ("", 0) for n in names if n}

    def start(self, path: str) -> None:
        self.stop()
        self.path = path
        self._buf, self._area, self._pos, self._file = b"", None, 0, None
        self._others, self.current, self._emitted = set(), "", None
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
        st = os.stat(self.path)
        size = st.st_size
        start = max(0, size - BACKFILL_BYTES)
        with open(self.path, "rb") as f:
            f.seek(start)
            data = f.read(size - start)   # poll() picks up anything written after `size`
        if start > 0:
            data = data.split(b"\n", 1)[-1]  # drop partial first line
        last: dict[str, tuple] = {}    # only the latest zone, level and character matter
        found: list[str] = []
        # A trailing line without "\n" may still be being written: leave it for poll().
        complete, _, partial = data.rpartition(b"\n")
        size -= len(partial)
        for raw in complete.splitlines():
            for kind, args in self._interpret(raw.decode("utf-8", errors="replace")):
                if kind == "found":
                    found.extend(args)
                else:
                    last[kind] = args
        for name in found:
            self.own_character_found.emit(name)
        if "char" in last:
            self.character_changed.emit(*last["char"], True)
        if "level" in last:
            self.level_up.emit(*last["level"], True)
        if "zone" in last:
            self._emit_zone(last["zone"], True)
        self._pos = size
        self._file = _file_id(st)
        self._missing = False
        self._set_status(f"Watching {self.path}")

    def _interpret(self, line: str) -> list[tuple[str, tuple]]:
        """What a line changes: ("zone", (name, code, level, seed)), ("level", (character, class,
        level)), ("char", (character, class, level)) and ("found", (new names...)). Also tracks
        the area that the next scene line belongs to, and which names are yours."""
        ev = parse_line(line)
        if isinstance(ev, AreaEvent):
            self._area = ev
        elif isinstance(ev, SceneEvent):
            a = self._area
            return [("zone", (ev.name, a.code if a else "", a.level if a else 0, a.seed if a else 0))]
        elif isinstance(ev, LevelEvent):
            out = self._claim(ev.character, ev.char_class, ev.level)
            return [("level", (ev.character, ev.char_class, ev.level))] + out
        elif isinstance(ev, DeathEvent):
            if ev.character in self._others and ev.character not in self.own:
                return []        # someone in your area
            return self._claim(ev.character)
        elif isinstance(ev, PresenceEvent):
            if ev.character not in self.own:
                self._others.add(ev.character)
        return []

    def _claim(self, name: str, cls: str = "", level: int = 0) -> list[tuple[str, tuple]]:
        """`name` is yours and is the character being played; update what's known about it."""
        out: list[tuple[str, tuple]] = []
        if name not in self.own:
            out.append(("found", (name,)))
        old_cls, old_level = self.own.get(name, ("", 0))
        self.own[name] = (cls or old_cls, level or old_level)
        self._others.discard(name)
        self.current = name
        payload = (name, *self.own[name])
        if payload != self._emitted:
            self._emitted = payload
            out.append(("char", payload))
        return out

    def poll(self) -> None:
        if not self.path:
            return
        try:
            st = os.stat(self.path)
        except OSError:
            self._mark_missing()
            return
        size, file = st.st_size, _file_id(st)
        replaced = None not in (file, self._file) and file != self._file
        if (self._missing and self._pos == 0) or size < self._pos or replaced:
            # First sight of the file, or it was truncated / replaced: replay its end as backfill
            # instead of streaming the whole, possibly huge, log as live events.
            self._buf, self._area = b"", None
            try:
                self._backfill()
            except OSError:
                self._mark_missing()
            return
        if self._missing:
            self._missing = False
            self._set_status(f"Watching {self.path}")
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
        for kind, args in self._interpret(line):
            if kind == "found":
                for name in args:
                    self.own_character_found.emit(name)
            elif kind == "zone":
                self._emit_zone(args, False)
            else:
                signal = {"level": self.level_up, "char": self.character_changed}[kind]
                signal.emit(*args, False)

    def _emit_zone(self, zone: tuple, backfill: bool) -> None:
        name, code, level, seed = zone
        self.zone_entered.emit(name, code, level, backfill)
        self.area_entered.emit(name, code, level, seed, backfill)
