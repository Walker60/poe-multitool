"""Presets tab: named groups of named regexes, in the order the overlay's number keys use."""
from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .generators import SEARCH_LIMIT
from .presets import SLOT_KEYS, PresetStore


class PresetsPage(QWidget):
    def __init__(self, store: PresetStore, slot_modifier: Callable[[], str]):
        super().__init__()
        self.store = store
        self.slot_modifier = slot_modifier
        self._filling = False
        # Deferred refresh: store changes can come from inside a table edit signal. A direct
        # refresh() cancels it, so it can't rebuild the table (and close an editor) afterwards.
        self._refresh_timer = QTimer(self, singleShot=True, interval=0)
        self._refresh_timer.timeout.connect(self.refresh)

        lay = QVBoxLayout(self)
        intro = QLabel("Make groups of regexes here (copy one from a builder tab, then "
                       "<b>Add from clipboard</b>). In game, add groups to the overlay, click a "
                       "group to highlight it, and press the modifier + the row number to paste "
                       "that regex.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:gray;")
        lay.addWidget(intro)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setStyleSheet("color:#ff8f80;")
        lay.addWidget(self.warning)

        split = QSplitter(Qt.Horizontal)
        lay.addWidget(split, 1)

        # groups
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("<b>Preset groups</b>"))
        self.groups = QListWidget()
        self.groups.currentRowChanged.connect(lambda _: self._fill_entries())
        self.groups.itemDoubleClicked.connect(lambda _: self._rename_group())
        ll.addWidget(self.groups, 1)
        gb = QHBoxLayout()
        for text, tip, slot in (("New…", "New group", self._new_group),
                                ("Rename…", "Rename group", self._rename_group),
                                ("▲", "Move up", lambda: self._move_group(-1)),
                                ("▼", "Move down", lambda: self._move_group(1)),
                                ("Delete", "Delete group", self._delete_group)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            gb.addWidget(b)
        ll.addLayout(gb)
        split.addWidget(left)

        # entries
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.entries_title = QLabel()
        rl.addWidget(self.entries_title)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Regex", "Chars"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(0, 170)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self._mono = mono
        self.table.itemChanged.connect(self._cell_edited)
        rl.addWidget(self.table, 1)
        eb = QHBoxLayout()
        for text, tip, slot in (("Add", "Add an empty regex", self._add_entry),
                                ("Add from clipboard", "Add the copied regex", self._add_clipboard),
                                ("Copy", "Copy the selected regex", self._copy_entry),
                                ("▲", "Move up (lower number key)", lambda: self._move_entry(-1)),
                                ("▼", "Move down (higher number key)", lambda: self._move_entry(1)),
                                ("Delete", "Delete the selected regex", self._delete_entry)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            eb.addWidget(b)
        eb.addStretch(1)
        rl.addLayout(eb)
        self.entry_buttons = right
        split.addWidget(right)
        split.setSizes([260, 640])

        store.changed.connect(self._schedule_refresh)
        self.refresh()

    # ----- refresh -----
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
        cur = self._group_id()
        self.groups.blockSignals(True)
        self.groups.clear()
        for g in self.store.groups:
            n = len(g["entries"])
            li = QListWidgetItem(f"{g['name']}  ({n})")
            li.setData(Qt.UserRole, g["id"])
            self.groups.addItem(li)
            if g["id"] == cur:
                self.groups.setCurrentItem(li)
        if self.groups.currentRow() < 0 and self.groups.count():
            self.groups.setCurrentRow(0)
        self.groups.blockSignals(False)
        self._fill_entries()

    def _group_id(self) -> str | None:
        li = self.groups.currentItem()
        return li.data(Qt.UserRole) if li else None

    def _entry_id(self) -> str | None:
        row = self.table.currentRow()
        it = self.table.item(row, 0) if row >= 0 else None
        return it.data(Qt.UserRole) if it else None

    def _fill_entries(self):
        g = self.store.group(self._group_id())
        keep = self._entry_id()
        self._filling = True
        self.table.setRowCount(0)
        self.entry_buttons.setEnabled(g is not None)
        mod = self.slot_modifier()
        if not g:
            self.entries_title.setText("<b>Regexes</b> — create a group first")
            self._filling = False
            return
        self.entries_title.setText(f"<b>Regexes in “{html.escape(g['name'])}”</b> — row number = "
                                   f"{mod}+number in game (10th row is {mod}+0)")
        labels = []
        for r, e in enumerate(g["entries"]):
            self.table.insertRow(r)
            name = QTableWidgetItem(e["name"])
            name.setData(Qt.UserRole, e["id"])
            regex = QTableWidgetItem(e["regex"])
            regex.setFont(self._mono)
            regex.setToolTip(e["regex"])
            n = len(e["regex"])
            chars = QTableWidgetItem(str(n))
            chars.setFlags(chars.flags() & ~Qt.ItemIsEditable)
            chars.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if n > SEARCH_LIMIT:
                chars.setForeground(Qt.red)
                chars.setToolTip(f"Longer than the game's {SEARCH_LIMIT}-character limit")
            for c, it in enumerate((name, regex, chars)):
                self.table.setItem(r, c, it)
            labels.append(SLOT_KEYS[r] if r < len(SLOT_KEYS) else "–")
            if e["id"] == keep:
                self.table.selectRow(r)
        self.table.setVerticalHeaderLabels(labels)
        self._filling = False

    # ----- groups -----
    def _new_group(self):
        name, ok = QInputDialog.getText(self, "New preset group", "Group name:",
                                        text=f"Group {len(self.store.groups) + 1}")
        if ok and name.strip():
            g = self.store.add_group(name.strip())
            self.refresh()
            self._select_group(g["id"])

    def _select_group(self, gid: str):
        for i in range(self.groups.count()):
            if self.groups.item(i).data(Qt.UserRole) == gid:
                self.groups.setCurrentRow(i)

    def _rename_group(self):
        g = self.store.group(self._group_id())
        if not g:
            return
        name, ok = QInputDialog.getText(self, "Rename group", "Group name:", text=g["name"])
        if ok and name.strip():
            self.store.rename_group(g["id"], name.strip())

    def _move_group(self, delta: int):
        gid = self._group_id()
        if gid:
            self.store.move_group(gid, delta)

    def _delete_group(self):
        g = self.store.group(self._group_id())
        if g and QMessageBox.question(
                self, "Delete group",
                f"Delete “{g['name']}” and its {len(g['entries'])} regexes?\n"
                "It is also removed from every character's overlay.") == QMessageBox.Yes:
            self.store.remove_group(g["id"])

    # ----- entries -----
    def _add(self, name: str, regex: str, edit_name: bool):
        gid = self._group_id()
        if not gid:
            QMessageBox.information(self, "Presets", "Create a group first.")
            return
        e = self.store.add_entry(gid, name, regex)
        self.refresh()
        row = len(self.store.group(gid)["entries"]) - 1
        self.table.selectRow(row)
        if e and edit_name:
            self.table.editItem(self.table.item(row, 0))

    def _add_entry(self):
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
        gid = self._group_id()
        eid_item = self.table.item(item.row(), 0)
        if not gid or not eid_item:
            return
        field = {0: "name", 1: "regex"}.get(item.column())
        if field:
            self.store.update_entry(gid, eid_item.data(Qt.UserRole), **{field: item.text().strip()})

    def _copy_entry(self):
        row = self.table.currentRow()
        if row >= 0 and self.table.item(row, 1):
            QGuiApplication.clipboard().setText(self.table.item(row, 1).text())

    def _move_entry(self, delta: int):
        gid, eid = self._group_id(), self._entry_id()
        if gid and eid:
            self.store.move_entry(gid, eid, delta)

    def _delete_entry(self):
        gid, eid = self._group_id(), self._entry_id()
        if gid and eid:
            self.store.remove_entry(gid, eid)
