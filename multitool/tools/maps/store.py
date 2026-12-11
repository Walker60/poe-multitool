"""Saved map sessions, kept in map_sessions.json in the app data folder:
  {"sessions": [<session>, ...], "open": <session> | null}
A session: {"id", "name" ("" = none), "started", "ended", "outside_seconds",
            "maps": [{"seed", "name", "code", "level", "seconds", "first_entered"}, ...]}
Times are seconds since the epoch. "open" is the running session, saved as it goes so a crash
loses little; one left over from an earlier run is closed when the file is loaded.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import jsonfile, paths


def _clean(s) -> dict | None:
    """A session record as read from the file, or None if it isn't one."""
    if not isinstance(s, dict) or not isinstance(s.get("id"), str):
        return None
    try:
        started = float(s["started"])
        maps = []
        for m in s.get("maps") or []:
            if isinstance(m, dict):
                maps.append({"seed": int(m.get("seed") or 0), "name": str(m.get("name") or "?"),
                             "code": str(m.get("code") or ""), "level": int(m.get("level") or 0),
                             "seconds": float(m.get("seconds") or 0),
                             "first_entered": float(m.get("first_entered") or 0)})
        ended = s.get("ended")
        return {"id": s["id"], "name": str(s.get("name") or ""), "started": started,
                "ended": float(ended) if ended is not None else None,
                "updated": float(s.get("updated") or ended or started),
                "outside_seconds": float(s.get("outside_seconds") or 0), "maps": maps}
    except (KeyError, TypeError, ValueError):
        return None


class MapSessionsStore(QObject):
    changed = Signal()          # a session was added, renamed or deleted

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "map_sessions.json")
        self._sessions: list[dict] = []
        self._open: dict | None = None
        data, self._read_error = jsonfile.load(self.path, "map sessions")
        self.save_error = self._read_error
        left = None
        if data is not None:
            try:
                for s in data.get("sessions", []):
                    s = _clean(s)
                    if s is not None:
                        self._sessions.append(s)
                left = _clean(data.get("open"))
            except (AttributeError, TypeError):
                self._sessions, left = [], None
                jsonfile.set_aside(self.path)
        if left is not None:          # MultiTool didn't get to end it: it ended when last saved
            left["ended"] = left["updated"]
            self._sessions.append(left)
            self._save()

    def _save(self) -> None:
        if self._read_error:          # the file is there but unreadable: don't overwrite it
            self.save_error = self._read_error
            return
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"sessions": self._sessions, "open": self._open}, indent=1),
                           encoding="utf-8")
            tmp.replace(self.path)
            self.save_error = ""
        except OSError as e:          # locked by antivirus / a sync tool: the next save retries
            self.save_error = f"Couldn't save map sessions: {e}"

    def sessions(self) -> list[dict]:
        """Finished sessions, oldest first."""
        return list(self._sessions)

    def get(self, session_id: str) -> dict | None:
        return next((s for s in self._sessions if s["id"] == session_id), None)

    def save_open(self, session: dict | None) -> None:
        """Remember the running session (None: there is none)."""
        self._open = session
        self._save()

    def add(self, session: dict) -> None:
        """A session ended: keep it (it is no longer the open one)."""
        self._sessions.append(session)
        self._open = None
        self._save()
        self.changed.emit()

    def rename(self, session_id: str, name: str) -> None:
        s = self.get(session_id)
        name = name.strip()
        if s is not None and s["name"] != name:
            s["name"] = name
            self._save()
            self.changed.emit()

    def delete(self, session_id: str) -> None:
        s = self.get(session_id)
        if s is not None:
            self._sessions.remove(s)
            self._save()
            self.changed.emit()
