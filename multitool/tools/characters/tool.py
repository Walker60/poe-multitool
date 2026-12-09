"""Characters tool: create and manage the character profiles shared by every tool."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from multitool.core.characters import MAX_LEVEL
from multitool.tools.base import Tool


class CharactersTool(Tool):
    id = "characters"
    name = "Characters"
    description = ("Your character profiles. The current character (name and level) is shared by "
                   "the campaign guide, regex presets and item compare. The game log switches it "
                   "when you play another character and updates its level on level-ups.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = ctx.characters
        self._page: QWidget | None = None
        self.store.changed.connect(self._fill)

    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel(f"<h2>{self.name}</h2><p>{self.description}</p>")
        title.setWordWrap(True)
        lay.addWidget(title)

        row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Character name")
        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, MAX_LEVEL)
        add = QPushButton("Create character")
        add.clicked.connect(self._create)
        self.name_edit.returnPressed.connect(self._create)
        row.addWidget(self.name_edit, 1)
        row.addWidget(QLabel("Level"))
        row.addWidget(self.level_spin)
        row.addWidget(add)
        lay.addLayout(row)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Name", "Class", "Level"])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self._update_buttons)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.use_btn = QPushButton("Use this character")
        self.use_btn.clicked.connect(self._use)
        self.level_edit = QSpinBox()
        self.level_edit.setRange(1, MAX_LEVEL)
        self.level_btn = QPushButton("Set level")
        self.level_btn.clicked.connect(self._set_level)
        self.del_btn = QPushButton("Delete")
        self.del_btn.clicked.connect(self._delete)
        for wdg in (self.use_btn, self.level_edit, self.level_btn, self.del_btn):
            row.addWidget(wdg)
        row.addStretch(1)
        lay.addLayout(row)
        self._page = w
        self._fill()
        return w

    def _selected(self) -> str:
        items = self.table.selectedItems()
        return self.table.item(items[0].row(), 0).data(Qt.UserRole) if items else ""

    def _fill(self):
        if self._page is None:
            return
        keep, current = self._selected(), self.store.current()
        names = self.store.names()
        self.table.setRowCount(len(names))
        for r, n in enumerate(names):
            first = QTableWidgetItem(n + ("  (current)" if n == current else ""))
            first.setData(Qt.UserRole, n)
            lvl = self.store.level(n)
            self.table.setItem(r, 0, first)
            self.table.setItem(r, 1, QTableWidgetItem(self.store.char_class(n)))
            self.table.setItem(r, 2, QTableWidgetItem(str(lvl) if lvl else "?"))
            if n == keep:
                self.table.selectRow(r)
        self._update_buttons()

    def _update_buttons(self):
        sel = self._selected()
        self.use_btn.setEnabled(bool(sel) and sel != self.store.current())
        self.level_btn.setEnabled(bool(sel))
        self.level_edit.setEnabled(bool(sel))
        self.del_btn.setEnabled(bool(sel))
        if sel:
            self.level_edit.setValue(self.store.level(sel) or 1)

    def _create(self):
        name = self.name_edit.text().strip()
        if not name:
            return
        self.store.add(name, self.level_spin.value(), make_current=True)
        self.name_edit.clear()

    def _use(self):
        sel = self._selected()
        if sel:
            self.store.set_current(sel)

    def _set_level(self):
        sel = self._selected()
        if sel:
            self.store.set_level(sel, self.level_edit.value())

    def _delete(self):
        sel = self._selected()
        if not sel:
            return
        if QMessageBox.question(self._page, "Delete character",
                                f"Delete the profile for {sel}? Progress, regex presets and saved "
                                "gear for this name are kept.") == QMessageBox.Yes:
            self.store.remove(sel)
