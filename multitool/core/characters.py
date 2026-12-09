"""The character profiles every tool shares: a name and level per game, and which one is current."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from .settings import Settings

MAX_LEVEL = 100


class CharacterStore(QObject):
    """Profiles live in settings under `characters.<game>`: {"current": name, "profiles": {name:
    {"level": int, "class": str}}}. Level 0 means unknown. `changed` fires on any change to the
    profiles, the current character, or the game (which swaps the list)."""

    changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self._migrate()
        settings.changed.connect(self._on_setting)

    def _on_setting(self, key: str):
        if key == "game" or key.startswith("characters."):
            self.changed.emit()

    # ----- reading -----
    def _section(self) -> dict:
        sec = self.settings.get(f"characters.{self.settings.get('game')}")
        if not isinstance(sec, dict):
            sec = {}
        profiles = sec.get("profiles")
        return {"current": sec.get("current") or "",
                "profiles": profiles if isinstance(profiles, dict) else {}}

    def names(self) -> list[str]:
        return sorted(self._section()["profiles"], key=str.lower)

    def current(self) -> str:
        """The current character's name, "" when there is none."""
        sec = self._section()
        return sec["current"] if sec["current"] in sec["profiles"] else ""

    def level(self, name: str) -> int:
        return self._profile(name).get("level", 0)

    def char_class(self, name: str) -> str:
        return self._profile(name).get("class", "")

    def _profile(self, name: str) -> dict:
        p = self._section()["profiles"].get(name)
        if not isinstance(p, dict):
            return {}
        lvl = p.get("level")
        return {"level": lvl if isinstance(lvl, int) and 0 <= lvl <= MAX_LEVEL else 0,
                "class": p.get("class") if isinstance(p.get("class"), str) else ""}

    # ----- changing -----
    def _write(self, sec: dict) -> None:
        self.settings.set(f"characters.{self.settings.get('game')}", sec)

    def add(self, name: str, level: int = 0, cls: str = "", make_current: bool = False) -> bool:
        """Create a profile, or update the level / class of an existing one (0 and "" keep what
        is there). Returns False for an empty name."""
        name = (name or "").strip()
        if not name:
            return False
        sec = self._section()
        old = self._profile(name)
        level = max(0, min(MAX_LEVEL, int(level or 0)))
        sec["profiles"][name] = {"level": level or old.get("level", 0),
                                 "class": cls or old.get("class", "")}
        if make_current:
            sec["current"] = name
        self._write(sec)
        return True

    def update(self, name: str, level: int = 0, cls: str = "") -> None:
        """Change an existing profile's level and / or class; unknown names are ignored."""
        if name in self._section()["profiles"]:
            self.add(name, level, cls)

    def set_level(self, name: str, level: int) -> None:
        """Set an existing profile's level exactly (add() ignores 0 to keep what is known)."""
        sec = self._section()
        if name in sec["profiles"]:
            sec["profiles"][name] = {**self._profile(name), "level": max(0, min(MAX_LEVEL, level))}
            self._write(sec)

    def set_class(self, name: str, cls: str) -> None:
        """Set an existing profile's class exactly ("" clears it)."""
        sec = self._section()
        if name in sec["profiles"]:
            sec["profiles"][name] = {**self._profile(name), "class": cls}
            self._write(sec)

    def set_current(self, name: str) -> None:
        """Make `name` current, creating its profile if it doesn't exist yet."""
        name = (name or "").strip()
        if not name:
            return
        if name not in self._section()["profiles"]:
            self.add(name, make_current=True)
            return
        sec = self._section()
        sec["current"] = name
        self._write(sec)

    def remove(self, name: str) -> None:
        sec = self._section()
        if name not in sec["profiles"]:
            return
        del sec["profiles"][name]
        if sec["current"] == name:
            sec["current"] = ""
        self._write(sec)

    # ----- log events -----
    def on_character_changed(self, name: str, cls: str, level: int, _backfill: bool = False) -> None:
        """The game log says `name` is being played: add its profile and switch to it."""
        self.add(name, level, cls, make_current=True)

    def on_level_up(self, name: str, cls: str, level: int, _backfill: bool = False) -> None:
        """A level-up line for the current character updates its level."""
        if name and name == self.current() and level != self.level(name):
            self.add(name, level, cls)

    # ----- migration -----
    def _migrate(self) -> None:
        """Fold the old per-tool character settings and the log's character list into profiles."""
        s = self.settings
        if s.get("characters.migrated"):
            return
        for game in ("poe1", "poe2"):
            names = s.get(f"log_characters.{game}")
            profiles = dict(s.get(f"characters.{game}.profiles") or {})
            for n in names if isinstance(names, list) else []:
                if isinstance(n, str) and n.strip():
                    profiles.setdefault(n.strip(), {"level": 0, "class": ""})
            s.set(f"characters.{game}.profiles", profiles, save=False)
        game = s.get("game")
        for key in ("campaign.profile", "regex.character", "compare.character"):
            name = s.get(key)
            if isinstance(name, str) and name.strip():
                name = name.strip()
                profiles = s.get(f"characters.{game}.profiles")
                profiles.setdefault(name, {"level": 0, "class": ""})
                s.set(f"characters.{game}.profiles", profiles, save=False)
                if not s.get(f"characters.{game}.current"):
                    s.set(f"characters.{game}.current", name, save=False)
        s.set("characters.migrated", True)
