"""Persistent JSON settings with change notification."""
from __future__ import annotations

import copy
import json
from typing import Any

from PySide6.QtCore import QObject, Signal

from . import paths

DEFAULTS: dict[str, Any] = {
    "game": "poe2",
    "log_paths": {"poe1": "", "poe2": ""},   # empty = auto-detect
    "hotkeys": {
        "campaign_toggle": "Ctrl+Alt+G",
        "campaign_lock": "",
        "layout_toggle": "Ctrl+Alt+L",
        "regex_overlay_toggle": "Ctrl+Alt+R",
        "economy_check": "Ctrl+Alt+D",
        "economy_toggle": "",
        "builds_toggle": "Ctrl+Alt+B",
        "compare_check": "Ctrl+Alt+E",
        "compare_equip": "Ctrl+Alt+W",
        "compare_toggle": "",
    },
    "campaign": {
        "geometry": None,           # [x, y, w, h]
        "opacity": 0.92,
        "locked": False,
        "hide_optional": False,
        "hide_done": False,
        "show_cues": True,
        "show_notes": True,
        "profile": "",              # "" = follow character from log
    },
    "layout": {
        "geometry": None,
        "opacity": 0.92,
        "locked": False,
        "show_images": True,
        "show_tips": True,
    },
    "regex": {
        "geometry": None,
        "opacity": 0.92,
        "locked": False,
        "hide_after_copy": False,
        "character": "",            # "" = follow character from log
        "slot_paste": True,         # modifier + 1..0 pastes from the highlighted group
        "slot_modifier": "Shift",
        "focus_search": True,       # send Ctrl+F before Ctrl+V
    },
    "economy": {
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
        "league": "",               # "" = first current league the trade site lists
        "online_only": True,
        "min_percent": 90,          # default minimum = this % of the item's roll
        "result_count": 20,
    },
    "builds": {
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
        "tab": "gear",
    },
    "compare": {
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
        "character": "",            # "" = follow character from log
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings(QObject):
    changed = Signal(str)  # dotted key that changed, e.g. "hotkeys.campaign_toggle"

    def __init__(self, path=None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "settings.json")
        data = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        self.data = _merge(DEFAULTS, data if isinstance(data, dict) else {})

    def get(self, key: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, key: str, value: Any, save: bool = True) -> None:
        parts = key.split(".")
        node = self.data
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        if node.get(parts[-1]) == value:
            return
        node[parts[-1]] = value
        if save:
            self.save()
        self.changed.emit(key)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def log_path(self, game: str | None = None) -> str:
        game = game or self.get("game")
        explicit = self.get(f"log_paths.{game}") or ""
        if explicit:
            return explicit
        found = paths.detect_log_path(game)
        return str(found) if found else ""
