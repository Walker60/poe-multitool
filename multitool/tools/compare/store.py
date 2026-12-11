"""The items each character has equipped, saved from their copied text.

Stored in compare_gear.json in the app data folder:
  {"characters": {"<name>": {"<slot key>": ["<item text>", ...]}}}
A slot holds as many items as you wear there (two rings); saving one more drops the oldest.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import jsonfile, paths

from .stats import ItemStats, read_item


class GearStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "compare_gear.json")
        self.characters: dict[str, dict[str, list[str]]] = {}
        self._parsed: dict[str, ItemStats | None] = {}     # item text -> parsed item
        data, self._read_error = jsonfile.load(self.path, "saved gear")
        self.save_error = self._read_error                  # last failed save, "" when current
        if data is not None:
            try:
                for char, slots in data.get("characters", {}).items():
                    if isinstance(slots, dict):
                        self.characters[char] = {k: [t for t in v if isinstance(t, str)]
                                                 for k, v in slots.items() if isinstance(v, list)}
            except (AttributeError, TypeError):
                self.characters = {}
                jsonfile.set_aside(self.path)

    def _save(self):
        if self._read_error:        # the file is there but unreadable: don't overwrite it
            self.save_error = self._read_error
        else:
            tmp = self.path.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps({"characters": self.characters}, indent=2), encoding="utf-8")
                tmp.replace(self.path)
                self.save_error = ""
            except OSError as e:    # disk full / file locked: keep the change in memory
                self.save_error = f"Couldn't save gear ({e.strerror or e})."
        self.changed.emit()

    def known_characters(self) -> list[str]:
        return sorted(self.characters)

    def add_character(self, name: str) -> bool:
        """Start an empty gear list for a new character. False if the name is blank or taken."""
        name = name.strip()
        if not name or name in self.characters:
            return False
        self.characters[name] = {}
        self._save()
        return True

    def _read(self, text: str) -> ItemStats | None:
        if text not in self._parsed:
            self._parsed[text] = read_item(text)
        return self._parsed[text]

    def equipped_indexed(self, char: str, slot: str) -> list[tuple[int, ItemStats]]:
        """(index in the saved slot list, item) for the saved items that still parse. The index
        is what remove() and equip(replace=...) take, even if an item before it is skipped."""
        texts = self.characters.get(char, {}).get(slot, [])
        return [(i, item) for i, t in enumerate(texts) if (item := self._read(t)) is not None]

    def equipped(self, char: str, slot: str) -> list[ItemStats]:
        return [item for _, item in self.equipped_indexed(char, slot)]

    def all_equipped(self, char: str) -> list[tuple[str, int, ItemStats]]:
        """(slot key, index in slot, item) for everything saved for a character."""
        return [(slot, i, item) for slot in self.characters.get(char, {})
                for i, item in self.equipped_indexed(char, slot)]

    def equip(self, char: str, item: ItemStats, replace: int | None = None) -> int:
        """Save `item` as worn. `replace` picks which of several (rings) it replaces; by default
        the oldest goes once the slot is full. Returns the item's index in the slot."""
        slot, _, count = item.slot
        texts = self.characters.setdefault(char, {}).setdefault(slot, [])
        if item.text in texts:
            return texts.index(item.text)
        if replace is not None and 0 <= replace < len(texts):
            texts[replace] = item.text
            index = replace
        else:
            texts.append(item.text)
            del texts[:-count]
            index = len(texts) - 1
        self._save()
        return index

    def remove(self, char: str, slot: str, index: int):
        texts = self.characters.get(char, {}).get(slot, [])
        if 0 <= index < len(texts):
            del texts[index]
            self._save()

    def clear(self, char: str):
        if self.characters.pop(char, None) is not None:
            self._save()
