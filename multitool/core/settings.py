"""Persistent JSON settings with change notification."""
from __future__ import annotations

import copy
import json
import time
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from . import paths

DEFAULTS: dict[str, Any] = {
    "game": "poe2",
    "log_paths": {"poe1": "", "poe2": ""},   # empty = auto-detect
    # Your characters as seen in the log (level-ups, deaths).
    "log_characters": {"poe1": [], "poe2": []},
    # The shared character profiles (see core/characters.py).
    "characters": {
        "migrated": False,
        "poe1": {"current": "", "profiles": {}},
        "poe2": {"current": "", "profiles": {}},
    },
    "hotkeys": {
        "campaign_toggle": "Ctrl+Alt+G",
        "campaign_lock": "",
        "layout_toggle": "Ctrl+Alt+L",
        "regex_overlay_toggle": "Ctrl+Alt+R",
        "economy_check": "Ctrl+Alt+D",
        "economy_toggle": "",
        "builds_toggle": "Ctrl+Alt+B",
        "compare_check": "Ctrl+Alt+C",
        "compare_equip": "Ctrl+Alt+E",
        "compare_toggle": "",
        "rewards_check": "Ctrl+Alt+Q",
        "rewards_clear": "",
        "notes_toggle": "Ctrl+Alt+N",
        "maps_toggle": "Ctrl+Alt+M",
        "maps_session": "",
    },
    "campaign": {
        "geometry": None,           # [x, y, w, h]
        "opacity": 0.92,
        "locked": False,
        "hide_optional": False,
        "hide_done": False,
        "show_cues": True,
        "show_notes": True,
    },
    "layout": {                     # opacity: shares campaign.opacity
        "geometry": None,
        "locked": False,
        "show_images": True,
        "show_tips": True,
        "show_act_notes": True,
    },
    "regex": {
        "geometry": None,
        "opacity": 0.92,
        "locked": False,
        "hide_after_copy": False,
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
    "rewards": {
        "timeout": 60,              # seconds the price tags stay up (0 = until hidden)
        "hover_learn": True,        # hover + copy Ritual items not recognised yet
        "uniques": "off",           # Ritual uniques: "off" (ignored), "identify" (name only), "price" (trade site)
        "names_only": False,        # Ritual windows: name every item, price nothing
        "wanted": [],               # unique / omen names to highlight when they show up in a Ritual window
        "match_cutoff": 0.8,        # how closely OCR text must match an item name
        "save_debug": False,        # keep the last capture and its OCR text
    },
    "builds": {
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
        "tab": "gear",
    },
    "compare": {
        "show_build_items": True,   # offer the active build's gear to compare against
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
    },
    "notes": {
        "geometry": None,
        "opacity": 0.95,
        "locked": False,
        "current": "",              # id of the note shown (notes themselves are in notes.json)
        "font_size": 11,            # overlay text size, in points
    },
    "maps": {
        "geometry": None,
        "opacity": 0.92,
        "locked": False,
        "show_map_timer": True,
        "show_outside_timer": True,
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(out.get(k), dict):
            if isinstance(v, dict):
                out[k] = _merge(out[k], v)
            # else: a section of the wrong type (e.g. "hotkeys": null) keeps the defaults
        else:
            out[k] = v
    return out


READ_TRIES = 5                  # a settings file briefly locked by antivirus / a sync tool
READ_RETRY_S = 0.1
SAVE_DELAY_MS = 300             # set() calls this close together are written once


class Settings(QObject):
    changed = Signal(str)  # dotted key that changed, e.g. "hotkeys.campaign_toggle"

    def __init__(self, path=None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "settings.json")
        self.save_error = ""            # last failed save, for display; "" when fine
        self._read_only = False         # the file exists but couldn't be read: never overwrite it
        self._dirty = False             # a change waits for the save timer
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save)
        data = self._read()
        if not isinstance(data, dict):
            self._back_up_unreadable()
            data = {}
        self.data = _merge(DEFAULTS, data)
        hk = self.data["hotkeys"]
        if (hk.get("compare_check"), hk.get("compare_equip")) == ("Ctrl+Alt+E", "Ctrl+Alt+W"):
            hk["compare_check"], hk["compare_equip"] = "Ctrl+Alt+C", "Ctrl+Alt+E"   # the old defaults
        if self.data.get("game") not in paths.GAMES:
            self.data["game"] = DEFAULTS["game"]

    def _read(self):
        """The file's JSON; {} when there is no file; None when it isn't valid JSON. A file that
        stays unreadable (locked) gives {} and turns saving off, so the defaults we run on
        can't replace the user's settings."""
        for attempt in range(READ_TRIES):
            try:
                text = self.path.read_text(encoding="utf-8")
                break
            except FileNotFoundError:
                return {}
            except OSError as e:
                if attempt == READ_TRIES - 1:
                    self._read_only = True
                    self.save_error = f"Couldn't read settings ({e}); changes won't be saved."
                    return {}
                time.sleep(READ_RETRY_S)
        try:
            return json.loads(text)
        except ValueError:
            return None

    def _back_up_unreadable(self) -> None:
        """Keep a copy of a settings file we couldn't use, before the next save replaces it."""
        try:
            self.path.replace(paths.backup_name(self.path, ".bad"))
        except OSError:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        # Copies of lists and dicts, so a caller changing one can't skip set()'s save and signal.
        return copy.deepcopy(node) if isinstance(node, (dict, list)) else node

    def set(self, key: str, value: Any, save: bool = True) -> None:
        parts = key.split(".")
        node = self.data
        for part in parts[:-1]:
            if not isinstance(node.get(part), dict):
                node[part] = {}
            node = node[part]
        if node.get(parts[-1]) == value:
            return
        node[parts[-1]] = copy.deepcopy(value)
        if save:
            self._dirty = True
            self._save_timer.start()    # a slider drag or a burst of log events: one write
        self.changed.emit(key)

    def flush(self) -> bool:
        """Write now if a save is pending (call before quitting)."""
        return self.save() if self._dirty else not self.save_error

    def save(self) -> bool:
        """Write the settings file. A failure (file locked by antivirus or a sync tool) keeps the
        change in memory, records it in save_error and is retried by the next save."""
        self._save_timer.stop()
        self._dirty = False
        if self._read_only:
            return False
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            self.save_error = f"Couldn't save settings: {e}"
            self._dirty = True          # flush() at quit tries again
            return False
        self.save_error = ""
        return True

    def log_path(self, game: str | None = None) -> str:
        game = game or self.get("game")
        explicit = self.get(f"log_paths.{game}") or ""
        if explicit:
            return explicit
        found = paths.detect_log_path(game)
        return str(found) if found else ""
