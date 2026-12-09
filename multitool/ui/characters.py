"""Shared character-profile UI: the create dialog, the overlay menu and the header picker."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QWidget)

from multitool.core.characters import MAX_LEVEL, CharacterStore


def ask_new_character(parent: QWidget | None, store: CharacterStore, make_current: bool = True) -> str:
    """Ask for a name and level and create the profile. Returns the name, "" if cancelled.
    Stays above the always-on-top overlays, like ask_text."""
    dlg = QDialog(parent)
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    dlg.setWindowTitle("New character")
    form = QFormLayout(dlg)
    name = QLineEdit()
    level = QSpinBox()
    level.setRange(1, MAX_LEVEL)
    form.addRow("Name", name)
    form.addRow("Level", level)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.accepted.connect(dlg.accept)
    buttons.rejected.connect(dlg.reject)
    form.addRow(buttons)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    result = ""
    if dlg.exec() == QDialog.Accepted and name.text().strip():
        result = name.text().strip()
        store.add(result, level.value(), make_current=make_current)
    dlg.deleteLater()
    return result


def label(store: CharacterStore, name: str) -> str:
    lvl = store.level(name)
    return f"{name}  (level {lvl})" if lvl else name


def add_character_menu(menu, store: CharacterStore, parent: QWidget | None = None):
    """A "Character" submenu: pick the current character or create one."""
    sub = menu.addMenu("Character")
    group = QActionGroup(sub)
    current = store.current()
    for name in store.names():
        a = sub.addAction(label(store, name).replace("&", "&&"))
        a.setCheckable(True)
        a.setChecked(name == current)
        a.triggered.connect(lambda _=False, n=name: store.set_current(n))
        group.addAction(a)
    if store.names():
        sub.addSeparator()
    sub.addAction("New character…", lambda: ask_new_character(parent, store))
    return sub


class CharacterPicker(QWidget):
    """Combo box of the profiles with a New button; sits in the main window's header."""

    def __init__(self, store: CharacterStore, parent: QWidget | None = None):
        super().__init__(parent)
        self.store = store
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(QLabel("Character:"))
        self.combo = QComboBox()
        self.combo.setMinimumWidth(190)
        self.combo.activated.connect(self._picked)
        lay.addWidget(self.combo)
        new = QPushButton("New…")
        new.clicked.connect(lambda: ask_new_character(self.window(), store))
        lay.addWidget(new)
        store.changed.connect(self.refresh)
        self.refresh()

    def _picked(self, index: int):
        name = self.combo.itemData(index)
        if name:
            self.store.set_current(name)

    def refresh(self):
        current = self.store.current()
        self.combo.blockSignals(True)
        self.combo.clear()
        if not current:
            self.combo.addItem("(no character)" if not self.store.names() else "(none selected)", "")
        for n in self.store.names():
            self.combo.addItem(label(self.store, n), n)
        i = self.combo.findData(current)
        self.combo.setCurrentIndex(max(i, 0))
        self.combo.blockSignals(False)
