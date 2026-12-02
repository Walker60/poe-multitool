"""Saved builds: a JSON file in the app data folder plus which one the overlay shows."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import paths


class BuildStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "builds.json")
        self.builds: list[dict] = []
        self.active_slug = ""
        self.variants: dict[str, str] = {}      # slug -> variant id last shown
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.builds = [b for b in data.get("builds", [])
                           if isinstance(b, dict) and b.get("slug") and b.get("variants")]
            self.active_slug = data.get("active", "")
            self.variants = {k: v for k, v in data.get("variants", {}).items() if isinstance(v, str)}
        except (OSError, ValueError, AttributeError):
            pass
        if self.active_slug not in {b["slug"] for b in self.builds}:
            self.active_slug = self.builds[0]["slug"] if self.builds else ""

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"builds": self.builds, "active": self.active_slug,
                                   "variants": self.variants}), encoding="utf-8")
        tmp.replace(self.path)
        self.changed.emit()

    def get(self, slug: str) -> dict | None:
        return next((b for b in self.builds if b["slug"] == slug), None)

    def active(self) -> dict | None:
        return self.get(self.active_slug)

    def add(self, build: dict, activate: bool = True):
        """Add a build, or replace the saved copy with the same slug (keeps its list position)."""
        for i, b in enumerate(self.builds):
            if b["slug"] == build["slug"]:
                self.builds[i] = build
                break
        else:
            self.builds.insert(0, build)
        if activate or not self.active_slug:
            self.active_slug = build["slug"]
        self._save()

    def remove(self, slug: str):
        self.builds = [b for b in self.builds if b["slug"] != slug]
        self.variants.pop(slug, None)
        if self.active_slug == slug:
            self.active_slug = self.builds[0]["slug"] if self.builds else ""
        self._save()

    def set_active(self, slug: str):
        if slug != self.active_slug and self.get(slug):
            self.active_slug = slug
            self._save()

    def variant_index(self, build: dict) -> int:
        vid = self.variants.get(build["slug"])
        return next((i for i, v in enumerate(build["variants"]) if v["id"] == vid), 0)

    def set_variant(self, build: dict, index: int):
        vid = build["variants"][index]["id"]
        if self.variants.get(build["slug"]) != vid:
            self.variants[build["slug"]] = vid
            self._save()
