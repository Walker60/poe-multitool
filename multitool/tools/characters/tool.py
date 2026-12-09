"""Characters tool: create and manage the character profiles shared by every tool."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QSpinBox, QStyledItemDelegate,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from multitool.core.characters import MAX_LEVEL
from multitool.tools.base import Tool


NO_CLASS = "(none)"
_POE1_CLASSES = [
    "Marauder", "Duelist", "Ranger", "Shadow", "Witch", "Templar", "Scion",
    "Juggernaut", "Berserker", "Chieftain", "Slayer", "Gladiator", "Champion", "Deadeye", "Raider",
    "Pathfinder", "Assassin", "Saboteur", "Trickster", "Necromancer", "Elementalist", "Occultist",
    "Inquisitor", "Hierophant", "Guardian", "Ascendant"]
_POE2_CLASSES = [
    "Warrior", "Monk", "Mercenary", "Ranger", "Witch", "Sorceress", "Huntress", "Druid",
    "Titan", "Warbringer", "Smith of Kitava", "Invoker", "Acolyte of Chayula", "Witchhunter",
    "Gemling Legionnaire", "Tactician", "Deadeye", "Pathfinder", "Infernalist", "Blood Mage", "Lich",
    "Stormweaver", "Chronomancer", "Disciple of Varashta", "Ritualist", "Amazon", "Oracle", "Shaman"]
CLASSES = {"poe1": _POE1_CLASSES, "poe2": _POE2_CLASSES}


class _CellDelegate(QStyledItemDelegate):
    """Edits the Class (dropdown) and Level (number) cells and saves the moment they change."""

    def __init__(self, tool: "CharactersTool", column: int):
        super().__init__(tool.table)
        self.tool, self.column = tool, column

    def _name(self, index) -> str:
        return index.siblingAtColumn(0).data(Qt.UserRole)

    def createEditor(self, parent, option, index):
        name, store = self._name(index), self.tool.store
        if self.column == 1:
            box = QComboBox(parent)
            current = store.char_class(name)
            options = list(CLASSES.get(self.tool.settings.get("game"), []))
            if current and current not in options:
                options.append(current)
            box.addItems([NO_CLASS] + sorted(options, key=str.lower))
            box.setCurrentText(current or NO_CLASS)
            # Picking an entry saves and closes; the popup opens straight away on the click.
            box.activated.connect(lambda _=0, b=box: self._finish(b))
            QTimer.singleShot(0, box.showPopup)
            return box
        spin = QSpinBox(parent)
        spin.setRange(1, MAX_LEVEL)
        spin.setValue(store.level(name) or 1)
        spin.selectAll()
        return spin

    def _finish(self, editor):
        self.commitData.emit(editor)
        self.closeEditor.emit(editor)

    def setEditorData(self, editor, index):
        pass                                    # createEditor already filled it in

    def setModelData(self, editor, model, index):
        name, store = self._name(index), self.tool.store
        if self.column == 1:
            text = editor.currentText()
            store.set_class(name, "" if text == NO_CLASS else text)
        else:
            store.set_level(name, editor.value())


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
        self.store.changed.connect(self._schedule_fill)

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
        self.table.setEditTriggers(QAbstractItemView.CurrentChanged | QAbstractItemView.SelectedClicked
                                   | QAbstractItemView.DoubleClicked)
        for col in (1, 2):
            d = _CellDelegate(self, col)
            d.closeEditor.connect(lambda *_: self._schedule_fill())
            self.table.setItemDelegateForColumn(col, d)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.itemSelectionChanged.connect(self._update_buttons)
        lay.addWidget(self.table, 1)

        row = QHBoxLayout()
        self.use_btn = QPushButton("Use this character")
        self.use_btn.clicked.connect(self._use)
        self.del_btn = QPushButton("Delete")
        self.del_btn.clicked.connect(self._delete)
        for wdg in (self.use_btn, self.del_btn):
            row.addWidget(wdg)
        row.addStretch(1)
        lay.addLayout(row)
        self._page = w
        self._fill()
        return w

    def _selected(self) -> str:
        items = self.table.selectedItems()
        return self.table.item(items[0].row(), 0).data(Qt.UserRole) if items else ""

    def _schedule_fill(self):
        if self._page is not None:
            QTimer.singleShot(0, self._fill)    # not while a cell editor is closing

    def _fill(self):
        if self._page is None or self.table.state() == QAbstractItemView.EditingState:
            return                              # the editor's close schedules another fill
        keep, current = self._selected(), self.store.current()
        names = self.store.names()
        self.table.setRowCount(len(names))
        for r, n in enumerate(names):
            first = QTableWidgetItem(n + ("  (current)" if n == current else ""))
            first.setData(Qt.UserRole, n)
            first.setFlags(first.flags() & ~Qt.ItemIsEditable)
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
        self.del_btn.setEnabled(bool(sel))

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

    def _delete(self):
        sel = self._selected()
        if not sel:
            return
        if QMessageBox.question(self._page, "Delete character",
                                f"Delete the profile for {sel}? Progress, regex presets and saved "
                                "gear for this name are kept.") == QMessageBox.Yes:
            self.store.remove(sel)
