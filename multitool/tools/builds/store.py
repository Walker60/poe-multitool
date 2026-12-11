"""Saved builds: a JSON file in the app data folder plus which one the overlay shows."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import jsonfile, paths


_BUILD_DEFAULTS = {"url": "", "name": "", "author": "", "class": "", "ascendancy": "", "tags": [],
                   "updated": "", "fetched": 0, "overview": [], "pob": ""}
_VARIANT_DEFAULTS = {"id": "", "title": "Build", "description": [], "gear": [], "gems": [],
                     "passives": {"points": 0, "notables": [], "ascendancy": [], "jewels": 0},
                     "notes": {"equipment": [], "gems": [], "tree": []}}
_GEAR_DEFAULTS = {"slot": "", "label": "", "name": "", "unique": False, "icon": "", "mods": [],
                  "stats": [], "level": "", "runes": []}
_GEM_DEFAULTS = {"name": "", "level": 0, "icon": "", "supports": []}
_NODE_DEFAULTS = {"name": "", "kind": "", "icon": ""}


def _with_defaults(d: dict, defaults: dict) -> dict:
    """Fill keys a damaged or hand-edited file lacks (or has with the wrong type)."""
    out = dict(d)
    for k, v in defaults.items():
        cur = out.get(k)
        if cur is None or (isinstance(v, (list, dict)) and not isinstance(cur, type(v))):
            out[k] = json.loads(json.dumps(v))      # a fresh copy of the default
    return out


def _list_of(items, defaults: dict) -> list[dict]:
    return [_with_defaults(i, defaults) for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _normalize_variant(v: dict) -> dict:
    v = _with_defaults(v, _VARIANT_DEFAULTS)
    v["gear"] = _list_of(v["gear"], _GEAR_DEFAULTS)
    v["gems"] = [dict(g, supports=_list_of(g["supports"], {"name": "", "icon": ""}))
                 for g in _list_of(v["gems"], _GEM_DEFAULTS)]
    pas = _with_defaults(v["passives"], _VARIANT_DEFAULTS["passives"])
    pas["notables"] = _list_of(pas["notables"], _NODE_DEFAULTS)
    pas["ascendancy"] = _list_of(pas["ascendancy"], _NODE_DEFAULTS)
    v["passives"] = pas
    v["notes"] = _with_defaults(v["notes"], _VARIANT_DEFAULTS["notes"])
    return v


def normalize_build(b) -> dict | None:
    """A saved build the overlay can render, or None if it is unusable."""
    if not isinstance(b, dict) or not isinstance(b.get("slug"), str) or not b["slug"]:
        return None
    variants = [_normalize_variant(v) for v in b.get("variants") or []
                if isinstance(v, dict)] if isinstance(b.get("variants"), list) else []
    if not variants:
        return None
    out = _with_defaults(b, _BUILD_DEFAULTS)
    out["variants"] = variants
    return out


class BuildStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "builds.json")
        self.builds: list[dict] = []
        self.active_slug = ""
        self.variants: dict[str, str] = {}      # slug -> variant id last shown
        data, self._read_error = jsonfile.load(self.path, "builds")
        self.save_error = self._read_error      # last failed save, "" when the file is current
        if data is not None:
            try:
                self.builds = [b for b in map(normalize_build, data.get("builds", [])) if b]
                active = data.get("active", "")
                self.active_slug = active if isinstance(active, str) else ""
                self.variants = {k: v for k, v in data.get("variants", {}).items() if isinstance(v, str)}
            except (AttributeError, TypeError):
                self.builds, self.active_slug, self.variants = [], "", {}
                jsonfile.set_aside(self.path)
        if self.active_slug not in {b["slug"] for b in self.builds}:
            self.active_slug = self.builds[0]["slug"] if self.builds else ""

    def _save(self):
        if self._read_error:        # the file is there but unreadable: don't overwrite it
            self.save_error = self._read_error
            self.changed.emit()
            return
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"builds": self.builds, "active": self.active_slug,
                                       "variants": self.variants}), encoding="utf-8")
            tmp.replace(self.path)
            self.save_error = ""
        except OSError as e:        # disk full / file locked: keep the change in memory
            self.save_error = f"Couldn't save builds ({e.strerror or e})."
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
