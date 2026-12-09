"""Presets tab: three sections.

Characters — which groups each character's overlay shows, in order.
Groups     — named groups of presets, in the order the overlay's number keys use.
Presets    — every saved regex (from a builder's "Add to presets" or the clipboard).
"""
from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton,
                               QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
                               QWidget)

from multitool.core.characters import CharacterStore

from .generators import SEARCH_LIMIT
from .presets import SLOT_KEYS, PresetStore

DEFAULT_CHAR = "default"  # the tool's character name when no profile is current


def _buttons(specs) -> tuple[QHBoxLayout, list[QPushButton]]:
    row, made = QHBoxLayout(), []
    for text, tip, slot in specs:
        b = QPushButton(text)
        b.setToolTip(tip)
        if slot is not None:
            b.clicked.connect(slot)
        row.addWidget(b)
        made.append(b)
    row.addStretch(1)
    return row, made


def _menu_button(button: QPushButton, build: Callable[[QMenu], None]):
    """Give `button` a drop-down menu that is rebuilt each time it opens."""
    menu = QMenu(button)
    menu.aboutToShow.connect(lambda: (menu.clear(), build(menu)))
    button.setMenu(menu)


def _pane(title: QLabel, body: QWidget, buttons: QHBoxLayout) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(title)
    lay.addWidget(body, 1)
    lay.addLayout(buttons)
    return w


def _list_id(lst: QListWidget) -> str | None:
    li = lst.currentItem()
    return li.data(Qt.UserRole) if li else None


def _select(lst: QListWidget, key: str | None):
    for i in range(lst.count()):
        if lst.item(i).data(Qt.UserRole) == key:
            lst.setCurrentRow(i)
            return
    if lst.currentRow() < 0 and lst.count():
        lst.setCurrentRow(0)


class PresetsPage(QWidget):
    def __init__(self, store: PresetStore, slot_modifier: Callable[[], str],
                 characters: CharacterStore | None = None):
        super().__init__()
        self.store = store
        self.slot_modifier = slot_modifier
        self.characters = characters
        self._filling = False
        # Deferred refresh: store changes can come from inside a table edit signal. A direct
        # refresh() cancels it, so it can't rebuild the table (and close an editor) afterwards.
        self._refresh_timer = QTimer(self, singleShot=True, interval=0)
        self._refresh_timer.timeout.connect(self.refresh)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self._mono = mono

        lay = QVBoxLayout(self)
        intro = QLabel("Save regexes in <b>Presets</b> (a builder's <b>Add to presets</b>, or "
                       "<b>Add from clipboard</b>), put them in <b>Groups</b>, then choose which "
                       "groups each of your <b>Characters</b> shows in the overlay. In game, click "
                       "a group to highlight it and press the modifier + the row number to paste "
                       "that regex.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:gray;")
        lay.addWidget(intro)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setStyleSheet("color:#ff8f80;")
        lay.addWidget(self.warning)

        self.sections = QTabWidget()
        self.sections.addTab(self._build_characters(), "Characters")
        self.sections.addTab(self._build_groups(), "Groups")
        self.sections.addTab(self._build_presets(), "Presets")
        lay.addWidget(self.sections, 1)

        store.changed.connect(self._schedule_refresh)
        if characters is not None:
            characters.changed.connect(self._schedule_refresh)
        self.refresh()

    # ================================================================ building
    def _build_characters(self) -> QWidget:
        split = QSplitter(Qt.Horizontal)
        self.chars = QListWidget()
        self.chars.currentRowChanged.connect(lambda _: self._fill_char_groups())
        note = QLabel("Add or rename characters in the Characters tool.")
        note.setStyleSheet("color:gray;")
        row = QHBoxLayout()
        row.addWidget(note)
        split.addWidget(_pane(QLabel("<b>Characters</b>"), self.chars, row))

        self.char_title = QLabel()
        self.char_groups = QListWidget()
        row, b = _buttons((("Add group", "Show a group in this character's overlay", None),
                           ("Remove", "Remove the group from this character's overlay "
                                      "(the group is kept)", self._char_remove),
                           ("▲", "Move up", lambda: self._char_move(-1)),
                           ("▼", "Move down", lambda: self._char_move(1))))
        _menu_button(b[0], self._char_add_menu)
        self.char_buttons = b
        split.addWidget(_pane(self.char_title, self.char_groups, row))
        split.setSizes([260, 640])
        return split

    def _build_groups(self) -> QWidget:
        split = QSplitter(Qt.Horizontal)
        self.groups = QListWidget()
        self.groups.currentRowChanged.connect(lambda _: self._fill_group_presets())
        self.groups.itemDoubleClicked.connect(lambda _: self._rename_group())
        row, _ = _buttons((("New…", "New group", self._new_group),
                           ("Rename…", "Rename group", self._rename_group),
                           ("▲", "Move up", lambda: self._move_group(-1)),
                           ("▼", "Move down", lambda: self._move_group(1)),
                           ("Delete", "Delete group (its presets are kept)", self._delete_group)))
        split.addWidget(_pane(QLabel("<b>Groups</b>"), self.groups, row))

        self.group_title = QLabel()
        self.group_table = QTableWidget(0, 2)
        self.group_table.setHorizontalHeaderLabels(["Name", "Regex"])
        self.group_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Interactive)
        self.group_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.group_table.setColumnWidth(0, 170)
        self.group_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.group_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.group_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        row, b = _buttons((("Add preset", "Add a saved preset to this group", None),
                           ("Remove", "Remove from this group (the preset is kept)",
                            self._group_remove),
                           ("▲", "Move up (lower number key)", lambda: self._group_move(-1)),
                           ("▼", "Move down (higher number key)", lambda: self._group_move(1))))
        _menu_button(b[0], self._group_add_menu)
        self.group_buttons = b
        split.addWidget(_pane(self.group_title, self.group_table, row))
        split.setSizes([260, 640])
        return split

    def _build_presets(self) -> QWidget:
        title = QLabel("<b>Presets</b> — double-click a name or regex to edit it")
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Name", "Regex", "Chars", "In groups"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)
        self.table.setColumnWidth(0, 170)
        self.table.setColumnWidth(3, 140)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.itemChanged.connect(self._cell_edited)
        row, _ = _buttons((("Add", "Add an empty regex", self._add_preset),
                           ("Add from clipboard", "Add the copied regex", self._add_clipboard),
                           ("Copy", "Copy the selected regex", self._copy_preset),
                           ("▲", "Move up", lambda: self._move_preset(-1)),
                           ("▼", "Move down", lambda: self._move_preset(1)),
                           ("Delete", "Delete the selected regex", self._delete_preset)))
        return _pane(title, self.table, row)

    # ================================================================ refresh
    def _schedule_refresh(self):
        self._refresh_timer.start()

    def _warning_text(self) -> str:
        if self.store.save_error:
            return self.store.save_error
        if self.store.backup_path:
            return (f"The presets file couldn't be read, so it was copied to "
                    f"{self.store.backup_path} before starting empty.")
        return ""

    def refresh(self):
        self._refresh_timer.stop()
        text = self._warning_text()
        self.warning.setText(text)
        self.warning.setVisible(bool(text))
        self._fill_chars()
        self._fill_groups()
        self._fill_presets()

    def _character_names(self) -> list[str]:
        names = self.characters.names() if self.characters is not None else []
        return names or [DEFAULT_CHAR]

    def _fill_chars(self):
        cur = _list_id(self.chars)
        current = self.characters.current() if self.characters is not None else ""
        self.chars.blockSignals(True)
        self.chars.clear()
        for name in self._character_names():
            n = len(self.store.overlay_groups(name))
            text = f"{name}  ({n} group{'' if n == 1 else 's'})"
            li = QListWidgetItem(text + ("  — current" if name == current else ""))
            li.setData(Qt.UserRole, name)
            self.chars.addItem(li)
        _select(self.chars, cur or current or None)
        self.chars.blockSignals(False)
        self._fill_char_groups()

    def _fill_char_groups(self):
        char = _list_id(self.chars)
        keep = _list_id(self.char_groups)
        self.char_groups.clear()
        for b in self.char_buttons:
            b.setEnabled(char is not None)
        if char is None:
            self.char_title.setText("<b>Overlay groups</b>")
            return
        self.char_title.setText(f"<b>Overlay groups for {html.escape(char)}</b> — in the "
                                f"order the overlay shows them")
        active = self.store.active_group(char)
        for g in self.store.overlay_groups(char):
            mark = "  — highlighted" if active and active["id"] == g["id"] else ""
            li = QListWidgetItem(f"{g['name']}  ({len(g['presets'])}){mark}")
            li.setData(Qt.UserRole, g["id"])
            self.char_groups.addItem(li)
        _select(self.char_groups, keep)

    def _fill_groups(self):
        cur = _list_id(self.groups)
        self.groups.blockSignals(True)
        self.groups.clear()
        for g in self.store.groups:
            li = QListWidgetItem(f"{g['name']}  ({len(g['presets'])})")
            li.setData(Qt.UserRole, g["id"])
            self.groups.addItem(li)
        _select(self.groups, cur)
        self.groups.blockSignals(False)
        self._fill_group_presets()

    def _fill_group_presets(self):
        g = self.store.group(_list_id(self.groups))
        keep = self._table_id(self.group_table)
        self.group_table.setRowCount(0)
        for b in self.group_buttons:
            b.setEnabled(g is not None)
        if not g:
            self.group_title.setText("<b>Presets in group</b> — create a group first")
            return
        mod = self.slot_modifier()
        self.group_title.setText(f"<b>Presets in “{html.escape(g['name'])}”</b> — row number = "
                                 f"{mod}+number in game (10th row is {mod}+0)")
        labels = []
        for r, p in enumerate(self.store.entries(g["id"])):
            self.group_table.insertRow(r)
            name = QTableWidgetItem(p["name"])
            name.setData(Qt.UserRole, p["id"])
            regex = QTableWidgetItem(p["regex"])
            regex.setFont(self._mono)
            regex.setToolTip(p["regex"])
            self.group_table.setItem(r, 0, name)
            self.group_table.setItem(r, 1, regex)
            labels.append(SLOT_KEYS[r] if r < len(SLOT_KEYS) else "–")
            if p["id"] == keep:
                self.group_table.selectRow(r)
        self.group_table.setVerticalHeaderLabels(labels)

    def _fill_presets(self):
        keep = self._table_id(self.table)
        self._filling = True
        self.table.setRowCount(0)
        for r, p in enumerate(self.store.presets):
            self.table.insertRow(r)
            name = QTableWidgetItem(p["name"])
            name.setData(Qt.UserRole, p["id"])
            regex = QTableWidgetItem(p["regex"])
            regex.setFont(self._mono)
            regex.setToolTip(p["regex"])
            n = len(p["regex"])
            chars = QTableWidgetItem(str(n))
            chars.setFlags(chars.flags() & ~Qt.ItemIsEditable)
            chars.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if n > SEARCH_LIMIT:
                chars.setForeground(Qt.red)
                chars.setToolTip(f"Longer than the game's {SEARCH_LIMIT}-character limit")
            used = ", ".join(g["name"] for g in self.store.groups_using(p["id"]))
            groups = QTableWidgetItem(used or "—")
            groups.setFlags(groups.flags() & ~Qt.ItemIsEditable)
            groups.setToolTip(used)
            for c, it in enumerate((name, regex, chars, groups)):
                self.table.setItem(r, c, it)
            if p["id"] == keep:
                self.table.selectRow(r)
        self._filling = False

    @staticmethod
    def _table_id(table: QTableWidget) -> str | None:
        row = table.currentRow()
        it = table.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    # ================================================================ characters
    def _char_add_menu(self, menu: QMenu):
        char = _list_id(self.chars)
        shown = {g["id"] for g in self.store.overlay_groups(char)} if char else set()
        avail = [g for g in self.store.groups if g["id"] not in shown]
        for g in avail:
            menu.addAction(f"{g['name']}  ({len(g['presets'])})".replace("&", "&&"),
                           lambda gid=g["id"]: self.store.show_group(char, gid))
        if not avail:
            menu.addAction("All groups are shown" if self.store.groups
                           else "No groups yet: make one in Groups").setEnabled(False)

    def _char_remove(self):
        char, gid = _list_id(self.chars), _list_id(self.char_groups)
        if char and gid:
            self.store.hide_group(char, gid)

    def _char_move(self, delta: int):
        char, gid = _list_id(self.chars), _list_id(self.char_groups)
        if char and gid:
            self.store.move_char_group(char, gid, delta)

    # ================================================================ groups
    def _new_group(self):
        name, ok = QInputDialog.getText(self, "New group", "Group name:",
                                        text=f"Group {len(self.store.groups) + 1}")
        if ok and name.strip():
            g = self.store.add_group(name.strip())
            self.refresh()
            _select(self.groups, g["id"])

    def _rename_group(self):
        g = self.store.group(_list_id(self.groups))
        if not g:
            return
        name, ok = QInputDialog.getText(self, "Rename group", "Group name:", text=g["name"])
        if ok and name.strip():
            self.store.rename_group(g["id"], name.strip())

    def _move_group(self, delta: int):
        gid = _list_id(self.groups)
        if gid:
            self.store.move_group(gid, delta)

    def _delete_group(self):
        g = self.store.group(_list_id(self.groups))
        if g and QMessageBox.question(
                self, "Delete group",
                f"Delete the group “{g['name']}”? Its presets are kept.\n"
                "It is also removed from every character's overlay.") == QMessageBox.Yes:
            self.store.remove_group(g["id"])

    def _group_add_menu(self, menu: QMenu):
        g = self.store.group(_list_id(self.groups))
        if not g:
            return
        avail = [p for p in self.store.presets if p["id"] not in g["presets"]]
        for p in avail:
            a = menu.addAction((p["name"] or "(unnamed)").replace("&", "&&"),
                               lambda pid=p["id"], gid=g["id"]: self.store.add_to_group(gid, pid))
            a.setToolTip(p["regex"])
        menu.setToolTipsVisible(True)
        if not avail:
            menu.addAction("All presets are in this group" if self.store.presets
                           else "No presets yet: add one in Presets").setEnabled(False)

    def _group_remove(self):
        gid, pid = _list_id(self.groups), self._table_id(self.group_table)
        if gid and pid:
            self.store.remove_from_group(gid, pid)

    def _group_move(self, delta: int):
        gid, pid = _list_id(self.groups), self._table_id(self.group_table)
        if gid and pid:
            self.store.move_in_group(gid, pid, delta)

    # ================================================================ presets
    def _add(self, name: str, regex: str, edit_name: bool):
        self.store.add_preset(name, regex)
        self.refresh()
        row = len(self.store.presets) - 1
        self.table.selectRow(row)
        if edit_name:
            self.table.editItem(self.table.item(row, 0))

    def _add_preset(self):
        self._add("New regex", "", edit_name=True)

    def _add_clipboard(self):
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            QMessageBox.information(self, "Presets", "The clipboard is empty. Copy a regex from a "
                                                     "builder tab first.")
            return
        name, ok = QInputDialog.getText(self, "Add regex", "Name for this regex:")
        if ok:
            self._add(name.strip() or "Regex", text, edit_name=False)

    def _cell_edited(self, item: QTableWidgetItem):
        if self._filling:
            return
        id_item = self.table.item(item.row(), 0)
        field = {0: "name", 1: "regex"}.get(item.column())
        if id_item and field:
            self.store.update_preset(id_item.data(Qt.UserRole), **{field: item.text().strip()})

    def _copy_preset(self):
        p = self.store.preset(self._table_id(self.table))
        if p:
            QGuiApplication.clipboard().setText(p["regex"])

    def _move_preset(self, delta: int):
        pid = self._table_id(self.table)
        if pid:
            self.store.move_preset(pid, delta)

    def _delete_preset(self):
        p = self.store.preset(self._table_id(self.table))
        if not p:
            return
        used = self.store.groups_using(p["id"])
        if used and QMessageBox.question(
                self, "Delete preset",
                f"“{p['name']}” is in {len(used)} group(s): "
                f"{', '.join(g['name'] for g in used)}.\nDelete it from all of them?"
        ) != QMessageBox.Yes:
            return
        self.store.remove_preset(p["id"])
