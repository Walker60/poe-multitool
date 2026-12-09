"""Item Compare tool: hover an item, press the hotkey, see what changes against what you wear."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from multitool.core import sendkeys
from multitool.core.itemcopy import ItemCopier
from multitool.tools.base import HotkeyAction, Tool
from multitool.ui.overlay import ask_text

from .overlay import CompareOverlay
from .stats import ItemStats, read_item
from .store import GearStore

NOT_AN_ITEM = "That doesn't look like a Path of Exile item."


class CompareTool(Tool):
    id = "compare"
    name = "Item Compare"
    description = ("Hover an item in game and press the hotkey to see how its stats differ from the "
                   "item you have equipped in that slot, including the DPS change for weapons.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = GearStore()
        self.char_name = ""
        self.copier = ItemCopier()
        self.overlay = CompareOverlay(self)
        self.store.changed.connect(self._on_store_changed)
        self.settings.changed.connect(self._on_setting)
        ctx.log.character_changed.connect(self._on_character)
        self._page: QWidget | None = None

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("compare_check", "Compare hovered item with equipped", self._hotkey_compare),
                HotkeyAction("compare_equip", "Save hovered item as equipped", self._hotkey_equip),
                HotkeyAction("compare_toggle", "Show / hide compare overlay", self.overlay.toggle_visible)]

    def _on_setting(self, key: str):
        if key == "compare.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key == "compare.character":
            self.overlay.refresh()
            self._fill_tree()
        elif key in ("hotkeys.compare_check", "hotkeys.compare_equip"):
            self._update_hint()

    def _on_store_changed(self):
        self.overlay.refresh()
        self._fill_tree()

    # ----- character -----
    def _on_character(self, char: str, _cls: str, _level: int, _backfill: bool):
        if char != self.char_name:
            self.char_name = char
            if not self.settings.get("compare.character"):
                self.overlay.refresh()
                self._fill_tree()

    def character(self) -> str:
        return self.settings.get("compare.character") or self.char_name or "default"

    def known_characters(self) -> list[str]:
        names = set(self.store.known_characters())
        if self.char_name:
            names.add(self.char_name)
        return sorted(names)

    def set_character(self, name: str):
        self.settings.set("compare.character", name)

    def new_character(self, parent: QWidget | None = None):
        """Ask for a name, add the character and make it the one gear is saved to."""
        name, ok = ask_text(parent or self._page, "New character", "Character name:")
        name = name.strip()
        if not ok or not name:
            return
        self.store.add_character(name)             # an existing name just switches to it
        self.set_character(name)

    def compare_hotkey(self) -> str:
        return self.settings.get("hotkeys.compare_check") or "the compare hotkey"

    def equip_hotkey(self) -> str:
        return self.settings.get("hotkeys.compare_equip") or "the “save as equipped” hotkey"

    def usage_text(self) -> str:
        return (f"Hover an item in game and press {self.compare_hotkey()} to compare it with what you "
                f"wear. First save your gear: hover each item you have equipped and press "
                f"{self.equip_hotkey()}.")

    # ----- hotkeys -----
    def _hotkey_compare(self):
        QTimer.singleShot(30, lambda: self._copy(self._compare_text))   # leave the hotkey handler first

    def _hotkey_equip(self):
        QTimer.singleShot(30, lambda: self._copy(self._equip_text))

    def _copy(self, on_text):
        if not sendkeys.game_is_foreground():
            self.overlay.toggle_visible()          # not in game: just show/hide the last result
            return
        self.copier.copy(on_text, lambda msg: self.overlay.show_message(msg, error=True))

    def _compare_text(self, text: str):
        item = read_item(text)
        if item is None:
            self.overlay.show_message(NOT_AN_ITEM, error=True)
        else:
            self.overlay.show_item(item)

    def _equip_text(self, text: str):
        item = read_item(text)
        if item is None:
            self.overlay.show_message(NOT_AN_ITEM, error=True)
            return
        self.equip(item)
        self.overlay.present()

    def equip(self, item: ItemStats, replace: int | None = None):
        _, label, count = item.slot
        index = self.store.equip(self.character(), item, replace)
        which = f" ({label.lower()} {index + 1} of {count})" if count > 1 else ""
        self.overlay.flash(f"Saved {item.name} as your equipped {label.lower()}{which}.")

    # ----- main window page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        desc = QLabel(self.description)
        desc.setWordWrap(True)
        lay.addWidget(desc)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)

        box = QGroupBox("Saved equipped gear")
        bl = QVBoxLayout(box)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Slot", "Item", "Class"])
        self.tree.setRootIsDecorated(True)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        bl.addWidget(self.tree)
        row = QHBoxLayout()
        self.remove_btn = QPushButton("Remove selected")
        self.remove_btn.clicked.connect(self._remove_selected)
        self.clear_btn = QPushButton("Delete character")
        self.clear_btn.clicked.connect(self._clear_selected)
        self.use_btn = QPushButton("Use this character")
        self.use_btn.setToolTip("Save and compare gear for this character instead of following the game log.")
        self.use_btn.clicked.connect(self._use_selected)
        new_btn = QPushButton("New character…")
        new_btn.clicked.connect(lambda: self.new_character())
        row.addWidget(new_btn)
        row.addWidget(self.use_btn)
        row.addWidget(self.remove_btn)
        row.addWidget(self.clear_btn)
        row.addStretch(1)
        bl.addLayout(row)
        lay.addWidget(box, 1)
        self._page = w
        self._update_hint()
        self._fill_tree()
        return w

    def _update_hint(self):
        if self._page is None:
            return
        self.hint.setText(
            f"<b>1. Save what you wear:</b> open your character panel, hover each equipped item and "
            f"press <b>{self.equip_hotkey()}</b>. Gear is saved per character (from the game log). Two rings "
            "and three charms are kept; saving another replaces the oldest.<br>"
            f"<b>2. Compare:</b> hover any item and press <b>{self.compare_hotkey()}</b>. The overlay shows "
            "what changes if you swap it in: <span style='color:#2e9b48'>gains</span> and "
            "<span style='color:#c62828'>losses</span> in modifiers and base stats, and the DPS difference "
            "for weapons (from their damage and attack speed, including local mods and quality).<br>"
            "After you equip it, click <b>Set as equipped</b> in the overlay so later comparisons use it.")

    def _fill_tree(self):
        if self._page is None:
            return
        self.tree.clear()
        current = self.character()
        for char in sorted(set(self.store.known_characters()) | {current}):
            gear = self.store.all_equipped(char)
            top = QTreeWidgetItem([char + ("  (current)" if char == current else ""),
                                   f"{len(gear)} item{'s' if len(gear) != 1 else ''}", ""])
            top.setData(0, Qt.UserRole, (char, None, None))
            for slot, index, item in sorted(gear, key=lambda g: (g[2].slot[1], g[1])):
                label = item.slot[1] + (f" {index + 1}" if item.slot[2] > 1 else "")
                child = QTreeWidgetItem([label, item.name, item.item_class])
                child.setData(0, Qt.UserRole, (char, slot, index))
                child.setToolTip(1, item.text)
                top.addChild(child)
            self.tree.addTopLevelItem(top)
            top.setExpanded(char == current)
        for col in range(3):
            self.tree.resizeColumnToContents(col)
        self._update_buttons()

    def _selected(self):
        items = self.tree.selectedItems()
        return items[0].data(0, Qt.UserRole) if items else None

    def _update_buttons(self):
        sel = self._selected()
        self.remove_btn.setEnabled(bool(sel and sel[1] is not None))
        self.clear_btn.setEnabled(bool(sel))
        self.use_btn.setEnabled(bool(sel and sel[0] != self.character()))

    def _use_selected(self):
        sel = self._selected()
        if sel:
            self.set_character(sel[0])

    def _remove_selected(self):
        sel = self._selected()
        if sel and sel[1] is not None:
            self.store.remove(*sel)

    def _clear_selected(self):
        sel = self._selected()
        if not sel:
            return
        char = sel[0]
        if QMessageBox.question(self._page, "Delete character",
                                f"Delete {char} and all the gear saved for them?") != QMessageBox.Yes:
            return
        if self.settings.get("compare.character") == char:
            self.set_character("")                 # back to following the game log
        self.store.clear(char)

    def settings_widget(self) -> QWidget | None:
        box = QGroupBox("Item compare")
        form = QFormLayout(box)
        form.addRow("Overlay opacity", self.opacity_slider("compare", 0.95))
        return box
