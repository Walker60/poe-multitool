"""Per-profile campaign progress (checked step ids + cursor).

Each profile is one JSON file. The file name is a sanitised form of the profile (character)
name, and the original name is stored inside, so the menu shows real names and two names
that sanitise alike (e.g. "A.B" and "A_B") get separate files.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from multitool.core import jsonfile, paths


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "default"


def _read(p: Path) -> dict | None:
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class Progress:
    def __init__(self, game: str, profile: str):
        self.game = game
        self.profile = profile or "default"
        self.done: set[str] = set()
        self.cursor = 0
        self._read_error = ""
        self.save_error = ""           # last failed save, "" when the file is current
        self.load()

    @staticmethod
    def _dir(game: str) -> Path:
        return paths.app_data_dir() / "progress" / game

    @property
    def path(self) -> Path:
        base = self._dir(self.game) / f"{_safe(self.profile)}.json"
        other = (_read(base) or {}).get("name") if base.exists() else None
        if isinstance(other, str) and other and other != self.profile:
            # Another name sanitises to the same file: give this one its own.
            h = hashlib.sha1(self.profile.encode("utf-8")).hexdigest()[:8]
            return base.with_name(f"{base.stem}-{h}.json")
        return base

    def load(self) -> None:
        p = self.path
        data, self._read_error = jsonfile.load(p, f"campaign progress for {self.profile}")
        self.save_error = self._read_error
        if data is not None and not isinstance(data, dict):
            jsonfile.set_aside(p)
        data = data if isinstance(data, dict) else {}
        done = data.get("done", [])
        self.done = {d for d in done if isinstance(d, str)} if isinstance(done, list) else set()
        try:
            self.cursor = max(0, int(data.get("cursor", 0)))
        except (TypeError, ValueError):
            self.cursor = 0

    def save(self) -> None:
        if self._read_error:           # the file is there but unreadable: don't overwrite it
            self.save_error = self._read_error
            return
        p = self.path
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps({"name": self.profile, "done": sorted(self.done),
                                       "cursor": self.cursor}), encoding="utf-8")
            tmp.replace(p)
            self.save_error = ""
        except OSError as e:           # disk full / file locked: keep the change in memory
            self.save_error = f"Couldn't save campaign progress ({e.strerror or e})."

    def is_done(self, step_id: str) -> bool:
        return step_id in self.done

    def set_done(self, step_id: str, done: bool) -> None:
        (self.done.add if done else self.done.discard)(step_id)
        self.save()

    def reset(self) -> None:
        self.done.clear()
        self.cursor = 0
        self.save()

