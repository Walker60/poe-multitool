"""Saved regexes (presets), groups of presets, and which groups each character shows in the overlay.

Stored in regex_presets.json in the app data folder:
  {"presets": [{"id", "name", "regex"}],
   "groups": [{"id", "name", "presets": [preset ids, in number-key order]}],
   "characters": {"<name>": {"groups": [group ids], "active": group id | null}}}

Older files kept the regexes inside each group ("entries"); they are moved into the preset
list when the file is read.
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


def _clean_preset(p: dict, taken: set[str]) -> dict:
    pid = p.get("id") if isinstance(p.get("id"), str) and p.get("id") else _new_id()
    if pid in taken:
        pid = _new_id()
    taken.add(pid)
    return {"id": pid, "name": str(p.get("name") or ""), "regex": str(p.get("regex") or "")}


def _ids(keys: str | list[str]) -> list[str]:
    return [keys] if isinstance(keys, str) else list(keys)


def _pairs(keys: str | list[str], froms) -> list[tuple[str, str | None]]:
    """Each key with the place it came from: `froms` is one for all, or a list matching `keys`."""
    keys = _ids(keys)
    return list(zip(keys, froms if isinstance(froms, list) else [froms] * len(keys)))


def _clean_char(c: dict) -> dict:
    groups = c.get("groups") if isinstance(c.get("groups"), list) else []
    return {"groups": [x for x in groups if isinstance(x, str)],
            "active": c.get("active") if isinstance(c.get("active"), str) else None}


class PresetStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "regex_presets.json")
        self.presets: list[dict] = []
        self.groups: list[dict] = []
        self.characters: dict[str, dict] = {}
        self.backup_path: Path | None = None  # set when an unreadable file was copied aside
        self.save_error = ""                   # last failed save, "" when the file is current
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return  # no file yet
        try:
            self._load(json.loads(text))
        except (ValueError, AttributeError, TypeError):
            # Keep the unreadable file: the next save would otherwise overwrite it.
            self.presets, self.groups, self.characters = [], [], {}
            self.backup_path = self.path.with_name(self.path.name + ".bak")
            try:
                shutil.copy2(self.path, self.backup_path)
            except OSError:
                self.backup_path = None

    def _load(self, data: dict):
        taken: set[str] = set()
        raw = data.get("presets")
        self.presets = [_clean_preset(p, taken) for p in (raw if isinstance(raw, list) else [])
                        if isinstance(p, dict)]
        for g in data.get("groups", []):
            if not isinstance(g, dict) or not isinstance(g.get("id"), str):
                continue
            ids = g.get("presets") if isinstance(g.get("presets"), list) else []
            ids = [x for x in ids if isinstance(x, str)]
            entries = g.get("entries")
            if isinstance(entries, list):  # old format: the group owned its regexes
                for e in entries:
                    if isinstance(e, dict):
                        p = _clean_preset(e, taken)
                        self.presets.append(p)
                        ids.append(p["id"])
            known = {p["id"] for p in self.presets}
            self.groups.append({"id": g["id"], "name": str(g.get("name") or "Group"),
                                "presets": list(dict.fromkeys(x for x in ids if x in known))})
        chars = data.get("characters", {})
        self.characters = {k: _clean_char(v) for k, v in chars.items() if isinstance(v, dict)}

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"presets": self.presets, "groups": self.groups,
                                       "characters": self.characters}, indent=2),
                           encoding="utf-8")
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

    @staticmethod
    def _place(items: list, values: list, index: int) -> bool:
        """Put `values`, in order, before what is now at `index` (len = the end), moving any
        that are already in `items`. Returns whether anything changed."""
        before = list(items)
        anchor = next((x for x in items[max(0, index):] if x not in values), None)
        rest = [x for x in items if x not in values]
        at = rest.index(anchor) if anchor is not None else len(rest)
        items[:] = rest[:at] + list(values) + rest[at:]
        return items != before

    # ----- presets (the saved regexes) -----
    def preset(self, pid: str | None) -> dict | None:
        return next((p for p in self.presets if p["id"] == pid), None)

    def add_preset(self, name: str, regex: str) -> dict:
        p = {"id": _new_id(), "name": name, "regex": regex}
        self.presets.append(p)
        self._save()
        return p

    def update_preset(self, pid: str, **fields) -> None:
        p = self.preset(pid)
        fields = {k: v for k, v in fields.items() if k in ("name", "regex")}
        if p and any(p.get(k) != v for k, v in fields.items()):
            p.update(fields)
            self._save()

    def remove_preset(self, pid: str | list[str]) -> None:
        """Delete one preset, or several, from the library and from every group."""
        gone = set(_ids(pid))
        self.presets = [p for p in self.presets if p["id"] not in gone]
        for g in self.groups:
            g["presets"] = [x for x in g["presets"] if x not in gone]
        self._save()

    def move_preset(self, pid: str, delta: int) -> None:
        idx = next((n for n, p in enumerate(self.presets) if p["id"] == pid), None)
        if self._move(self.presets, idx, delta):
            self._save()

    def place_preset(self, pid: str | list[str], index: int) -> None:
        """Move presets so they sit before the preset now at `index` (len = the end)."""
        moving = [p for p in map(self.preset, _ids(pid)) if p]
        if moving and self._place(self.presets, moving, index):
            self._save()

    def groups_using(self, pid: str) -> list[dict]:
        return [g for g in self.groups if pid in g["presets"]]

    # ----- groups -----
    def group(self, gid: str | None) -> dict | None:
        return next((g for g in self.groups if g["id"] == gid), None)

    def entries(self, gid: str | None) -> list[dict]:
        """The group's presets in number-key order."""
        g = self.group(gid)
        return [p for p in (self.preset(x) for x in g["presets"]) if p] if g else []

    def add_group(self, name: str) -> dict:
        g = {"id": _new_id(), "name": name, "presets": []}
        self.groups.append(g)
        self._save()
        return g

    def rename_group(self, gid: str, name: str) -> None:
        g = self.group(gid)
        if g:
            g["name"] = name
            self._save()

    def remove_group(self, gid: str | list[str]) -> None:
        """Delete one group, or several (their presets are kept), and hide them everywhere."""
        gone = set(_ids(gid))
        self.groups = [g for g in self.groups if g["id"] not in gone]
        for c in self.characters.values():
            c["groups"] = [x for x in c.get("groups", []) if x not in gone]
            if c.get("active") in gone:
                c["active"] = None
        self._save()

    def move_group(self, gid: str, delta: int) -> None:
        idx = next((n for n, g in enumerate(self.groups) if g["id"] == gid), None)
        if self._move(self.groups, idx, delta):
            self._save()

    def place_group(self, gid: str | list[str], index: int) -> None:
        moving = [g for g in map(self.group, _ids(gid)) if g]
        if moving and self._place(self.groups, moving, index):
            self._save()

    def place_in_group(self, gid: str, pid: str | list[str], index: int,
                       from_gid: str | list | None = None) -> None:
        """Put presets into a group before its preset at `index`. `from_gid` is the group each
        came from (one for all, or one per preset; None = the library): a preset from another
        group moves out of it, and one from the library that is already in the group is left."""
        g = self.group(gid)
        if not g:
            return
        changed, moving = False, []
        for p, src in _pairs(pid, from_gid):
            sg = self.group(src)
            if not self.preset(p):
                continue
            if sg is not None and sg is not g:
                if p in sg["presets"]:
                    sg["presets"].remove(p)
                    changed = True
                if p in g["presets"]:
                    continue
            elif sg is None and p in g["presets"]:
                continue
            moving.append(p)
        if moving and self._place(g["presets"], moving, index):
            changed = True
        if changed:
            self._save()

    def add_to_group(self, gid: str, pid: str) -> None:
        g = self.group(gid)
        if g and self.preset(pid) and pid not in g["presets"]:
            g["presets"].append(pid)
            self._save()

    def remove_from_group(self, gid: str, pid: str | list[str]) -> None:
        g = self.group(gid)
        gone = set(_ids(pid)) & set(g["presets"]) if g else set()
        if gone:
            g["presets"] = [x for x in g["presets"] if x not in gone]
            self._save()

    def move_in_group(self, gid: str, pid: str, delta: int) -> None:
        g = self.group(gid)
        if g and pid in g["presets"] and self._move(g["presets"], g["presets"].index(pid), delta):
            self._save()

    def add_entry(self, gid: str, name: str, regex: str) -> dict | None:
        """Save a new preset and put it at the end of the group."""
        if not self.group(gid):
            return None
        p = {"id": _new_id(), "name": name, "regex": regex}
        self.presets.append(p)
        self.group(gid)["presets"].append(p["id"])
        self._save()
        return p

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

    def hide_group(self, char: str, gid: str | list[str]) -> None:
        c = self._char(char)
        gone = set(_ids(gid)) & set(c["groups"])
        if gone:
            c["groups"] = [x for x in c["groups"] if x not in gone]
            if c["active"] in gone:
                c["active"] = None
            self.characters[char] = c
            self._save()

    def move_char_group(self, char: str, gid: str, delta: int) -> None:
        c = self._char(char)
        if gid in c["groups"] and self._move(c["groups"], c["groups"].index(gid), delta):
            self.characters[char] = c
            self._save()

    def place_char_group(self, char: str, gid: str | list[str], index: int,
                         from_char: str | list | None = None) -> None:
        """Show groups in a character's overlay before its group at `index`. `from_char` is the
        character each came from (one for all, or one per group; None = the group list): a group
        from another character moves out of it, and one already shown is left where it is."""
        c = self._char(char)
        changed, moving = False, []
        for g, src in _pairs(gid, from_char):
            if not self.group(g):
                continue
            if src is not None and src != char:
                s = self._char(src)
                if g in s["groups"]:
                    s["groups"].remove(g)
                    if s["active"] == g:
                        s["active"] = None
                    self.characters[src] = s
                    changed = True
            if src != char and g in c["groups"]:
                continue
            moving.append(g)
        added = [g for g in moving if g not in c["groups"]]
        if moving and self._place(c["groups"], moving, index):
            changed = True
            if c["active"] is None and added:
                c["active"] = added[0]
        if changed:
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
