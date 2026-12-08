"""Preset groups of named regexes, and which groups each character shows in the overlay.

Stored in regex_presets.json in the app data folder:
  {"groups": [{"id", "name", "entries": [{"id", "name", "regex"}]}],
   "characters": {"<name>": {"groups": [group ids], "active": group id | null}}}
"""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import paths

SLOT_KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"]  # entry n -> modifier + key


def _new_id() -> str:
    return uuid.uuid4().hex


def _clean_group(g: dict) -> dict:
    g["name"] = str(g.get("name") or "Group")
    entries = g.get("entries") if isinstance(g.get("entries"), list) else []
    g["entries"] = [{"id": str(e.get("id") or _new_id()), "name": str(e.get("name") or ""),
                     "regex": str(e.get("regex") or "")}
                    for e in entries if isinstance(e, dict)]
    return g


def _clean_char(c: dict) -> dict:
    groups = c.get("groups") if isinstance(c.get("groups"), list) else []
    return {"groups": [x for x in groups if isinstance(x, str)],
            "active": c.get("active") if isinstance(c.get("active"), str) else None}


class PresetStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "regex_presets.json")
        self.groups: list[dict] = []
        self.characters: dict[str, dict] = {}
        self.backup_path: Path | None = None  # set when an unreadable file was copied aside
        self.save_error = ""                   # last failed save, "" when the file is current
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return  # no file yet
        try:
            data = json.loads(text)
            self.groups = [_clean_group(g) for g in data.get("groups", [])
                           if isinstance(g, dict) and isinstance(g.get("id"), str)]
            self.characters = {k: _clean_char(v) for k, v in data.get("characters", {}).items()
                               if isinstance(v, dict)}
        except (ValueError, AttributeError, TypeError):
            # Keep the unreadable file: the next save would otherwise overwrite it.
            self.backup_path = self.path.with_name(self.path.name + ".bak")
            try:
                shutil.copy2(self.path, self.backup_path)
            except OSError:
                self.backup_path = None

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"groups": self.groups, "characters": self.characters},
                                      indent=2), encoding="utf-8")
            tmp.replace(self.path)
            self.save_error = ""
        except OSError as e:  # e.g. the file is locked; keep the change in memory
            self.save_error = f"Couldn't save presets: {e}"
        self.changed.emit()

    @staticmethod
    def _move(items: list, idx: int | None, delta: int) -> bool:
        if idx is None:
            return False
        new = max(0, min(len(items) - 1, idx + delta))
        if new == idx:
            return False
        items.insert(new, items.pop(idx))
        return True

    # ----- groups -----
    def group(self, gid: str | None) -> dict | None:
        return next((g for g in self.groups if g["id"] == gid), None)

    def add_group(self, name: str) -> dict:
        g = {"id": _new_id(), "name": name, "entries": []}
        self.groups.append(g)
        self._save()
        return g

    def rename_group(self, gid: str, name: str) -> None:
        g = self.group(gid)
        if g:
            g["name"] = name
            self._save()

    def remove_group(self, gid: str) -> None:
        self.groups = [g for g in self.groups if g["id"] != gid]
        for c in self.characters.values():
            c["groups"] = [x for x in c.get("groups", []) if x != gid]
            if c.get("active") == gid:
                c["active"] = None
        self._save()

    def move_group(self, gid: str, delta: int) -> None:
        idx = next((n for n, g in enumerate(self.groups) if g["id"] == gid), None)
        if self._move(self.groups, idx, delta):
            self._save()

    # ----- entries -----
    def add_entry(self, gid: str, name: str, regex: str) -> dict | None:
        g = self.group(gid)
        if not g:
            return None
        e = {"id": _new_id(), "name": name, "regex": regex}
        g["entries"].append(e)
        self._save()
        return e

    def update_entry(self, gid: str, eid: str, **fields) -> None:
        g = self.group(gid)
        e = next((e for e in g["entries"] if e["id"] == eid), None) if g else None
        if e and any(e.get(k) != v for k, v in fields.items()):
            e.update({k: v for k, v in fields.items() if k in ("name", "regex")})
            self._save()

    def remove_entry(self, gid: str, eid: str) -> None:
        g = self.group(gid)
        if g:
            g["entries"] = [e for e in g["entries"] if e["id"] != eid]
            self._save()

    def move_entry(self, gid: str, eid: str, delta: int) -> None:
        g = self.group(gid)
        if not g:
            return
        idx = next((n for n, e in enumerate(g["entries"]) if e["id"] == eid), None)
        if self._move(g["entries"], idx, delta):
            self._save()

    # ----- per-character overlay -----
    def _char(self, char: str) -> dict:
        c = self.characters.get(char) or {}
        c.setdefault("groups", [])
        c.setdefault("active", None)
        return c

    def overlay_groups(self, char: str) -> list[dict]:
        ids = self._char(char)["groups"]
        return [g for g in (self.group(i) for i in ids) if g]

    def active_group(self, char: str) -> dict | None:
        c = self._char(char)
        return self.group(c["active"]) if c["active"] in c["groups"] else None

    def show_group(self, char: str, gid: str) -> None:
        c = self._char(char)
        if gid not in c["groups"] and self.group(gid):
            c["groups"].append(gid)
            if c["active"] is None:
                c["active"] = gid
            self.characters[char] = c
            self._save()

    def hide_group(self, char: str, gid: str) -> None:
        c = self._char(char)
        if gid in c["groups"]:
            c["groups"].remove(gid)
            if c["active"] == gid:
                c["active"] = None
            self.characters[char] = c
            self._save()

    def set_active(self, char: str, gid: str | None) -> None:
        c = self._char(char)
        if gid is not None and gid not in c["groups"]:
            return
        if c["active"] != gid:
            c["active"] = gid
            self.characters[char] = c
            self._save()

    def known_characters(self) -> list[str]:
        return sorted(self.characters)
