"""The items each character has equipped, saved from their copied text.

Stored in compare_gear.json in the app data folder:
  {"characters": {"<name>": {"<slot key>": ["<item text>", ...]}}}
A slot holds as many items as you wear there (two rings); saving one more drops the oldest.
"""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import paths

from .stats import ItemStats, read_item


class GearStore(QObject):
    changed = Signal()

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "compare_gear.json")
        self.characters: dict[str, dict[str, list[str]]] = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            for char, slots in data.get("characters", {}).items():
                if isinstance(slots, dict):
                    self.characters[char] = {k: [t for t in v if isinstance(t, str)]
                                             for k, v in slots.items() if isinstance(v, list)}
        except (OSError, ValueError, AttributeError):
            pass

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"characters": self.characters}, indent=2), encoding="utf-8")
        tmp.replace(self.path)
        self.changed.emit()

    def known_characters(self) -> list[str]:
        return sorted(c for c, slots in self.characters.items() if any(slots.values()))

    def equipped(self, char: str, slot: str) -> list[ItemStats]:
        out = []
        for text in self.characters.get(char, {}).get(slot, []):
            item = read_item(text)
            if item is not None:
                out.append(item)
        return out

    def all_equipped(self, char: str) -> list[tuple[str, int, ItemStats]]:
        """(slot key, index in slot, item) for everything saved for a character."""
        out = []
        for slot, texts in self.characters.get(char, {}).items():
            for i, text in enumerate(texts):
                item = read_item(text)
                if item is not None:
                    out.append((slot, i, item))
        return out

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
