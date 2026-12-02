"""Per-profile campaign progress (checked step ids + cursor)."""
from __future__ import annotations

import json
import re

from multitool.core import paths


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_\-]+", "_", name).strip("_") or "default"


class Progress:
    def __init__(self, game: str, profile: str):
        self.game = game
        self.profile = profile or "default"
        self.done: set[str] = set()
        self.cursor = 0
        self.load()

    @property
    def path(self):
        d = paths.app_data_dir() / "progress" / self.game
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{_safe(self.profile)}.json"

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.done = set(data.get("done", []))
            self.cursor = int(data.get("cursor", 0))
        except (OSError, ValueError, TypeError):
            self.done, self.cursor = set(), 0

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"done": sorted(self.done), "cursor": self.cursor}), encoding="utf-8")
        tmp.replace(self.path)

    def is_done(self, step_id: str) -> bool:
        return step_id in self.done

    def set_done(self, step_id: str, done: bool) -> None:
        (self.done.add if done else self.done.discard)(step_id)
        self.save()

    def reset(self) -> None:
        self.done.clear()
        self.cursor = 0
        self.save()

    @staticmethod
    def profiles(game: str) -> list[str]:
        d = paths.app_data_dir() / "progress" / game
        return sorted(p.stem for p in d.glob("*.json")) if d.exists() else []
