"""Notes tool: an in-game overlay to type notes into, with bulleted, numbered and icon lists."""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                               QPushButton, QSplitter, QVBoxLayout, QWidget)

from multitool.tools.base import HotkeyAction, Tool

from .editor import NoteEditor
from .overlay import NotesOverlay
from .store import NotesStore


class NotesTool(Tool):
    id = "notes"
    name = "Notes"
    description = ("Notes you can keep open over the game: press the hotkey, type, and press Esc to "
                   "go back to playing. Lists can use bullets, numbers or icons (★ ➤ ✔ ⚠ ☐ …).")
    MIN_FONT, MAX_FONT = 7, 24

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = NotesStore()
        self.store.ensure_one()
        self._page: QWidget | None = None
        self.overlay = NotesOverlay(self)
        self.settings.changed.connect(self._on_setting)
        self.store.changed.connect(self._fill_list)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("notes_toggle", "Show / hide notes overlay", self.overlay.toggle_focused)]

    def shutdown(self):
        self.overlay.editor.save()
        if self._page is not None:
            self.page_editor.save()

    def _on_setting(self, key: str):
        if key == "notes.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key == "notes.current":
            self.overlay.refresh()
            self._show_current()
        elif key == "notes.font_size":
            self.overlay.editor.set_font_size(self.font_size())
        elif key == "hotkeys.notes_toggle":
            self._update_hint()

    # ----- current note and font -----
    def current_note(self) -> str:
        note_id = self.settings.get("notes.current") or ""
        return note_id if self.store.get(note_id) else self.store.ensure_one()

    def set_current_note(self, note_id: str):
        self.settings.set("notes.current", note_id)
        self.overlay.refresh()          # also when the id is unchanged but its note was replaced

    def delete_note(self, note_id: str):
        self.store.delete(note_id)
        self.set_current_note(self.store.ensure_one())
        self._show_current()

    def font_size(self) -> int:
        try:
            size = int(self.settings.get("notes.font_size", 11))
        except (TypeError, ValueError):
            size = 11
        return max(self.MIN_FONT, min(self.MAX_FONT, size))

    def set_font_size(self, size: int):
        self.settings.set("notes.font_size", max(self.MIN_FONT, min(self.MAX_FONT, size)))

    def hotkey(self) -> str:
        return self.settings.get("hotkeys.notes_toggle") or "the notes hotkey (set it in Settings)"

    # ----- main window page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)

        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.note_list = QListWidget()
        self.note_list.setDragDropMode(QListWidget.InternalMove)
        self.note_list.currentItemChanged.connect(self._list_picked)
        self.note_list.model().rowsMoved.connect(self._list_reordered)
        self.note_list.itemDoubleClicked.connect(lambda _: self._rename())
        ll.addWidget(self.note_list, 1)
        row = QHBoxLayout()
        for text, slot in (("New", self._new), ("Rename", self._rename), ("Delete", self._delete)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
            if text == "Delete":
                self.delete_btn = b
        ll.addLayout(row)
        split.addWidget(left)

        self.page_editor = NoteEditor(self.store)
        self.page_editor.set_font_size(11)
        split.addWidget(self.page_editor)
        split.setStretchFactor(1, 1)
        split.setSizes([200, 600])
        lay.addWidget(split, 1)

        show = QPushButton("Show overlay")
        show.clicked.connect(self.overlay.present_focused)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(show)
        lay.addLayout(bottom)

        self._page = w
        self._update_hint()
        self._fill_list()
        return w

    def _update_hint(self):
        if self._page is None:
            return
        self.hint.setText(
            f"Press <b>{self.hotkey()}</b> in game to open your notes over it, type, and press <b>Esc</b> "
            "to go back to the game. The notes are saved as you type, and the overlay and this page show the "
            "same notes.<br>"
            "<b>Lists:</b> <b>•</b> bullets, <b>1.</b> numbers (the arrow picks 1, a, A, i or I), and the "
            "<b>★</b> button for icon bullets (the arrow picks ★ ➤ ✔ ✘ ⚠ ◆ ♥ → ⚑ or a ☐ checkbox, which "
            "ticks when clicked). Typing <b>- </b>, <b>1. </b> or <b>[] </b> at the start of a line starts "
            "one. <b>Enter</b> adds an item, Enter on an empty item ends the list, <b>Tab</b> / "
            "<b>Shift+Tab</b> nest an item.")

    def _fill_list(self):
        if self._page is None:
            return
        self.note_list.blockSignals(True)
        self.note_list.clear()
        for note_id in self.store.ids():
            item = QListWidgetItem(self.store.title(note_id))
            item.setData(Qt.UserRole, note_id)
            self.note_list.addItem(item)
        self.note_list.blockSignals(False)
        self.delete_btn.setEnabled(self.note_list.count() > 1)
        self._show_current()

    def _show_current(self):
        if self._page is None:
            return
        current = self.current_note()
        for i in range(self.note_list.count()):
            if self.note_list.item(i).data(Qt.UserRole) == current:
                self.note_list.blockSignals(True)
                self.note_list.setCurrentRow(i)
                self.note_list.blockSignals(False)
        if self.page_editor.note_id != current:
            self.page_editor.load(current)

    def _list_picked(self, item, _prev=None):
        if item is not None:
            self.set_current_note(item.data(Qt.UserRole))

    def _list_reordered(self, *_):
        order = [self.note_list.item(i).data(Qt.UserRole) for i in range(self.note_list.count())]
        QTimer.singleShot(0, lambda: self.store.reorder(order))    # not while the drop is running

    def _new(self):
        title, ok = QInputDialog.getText(self._page, "New note", "Name:")
        if ok:
            self.set_current_note(self.store.add(title))

    def _rename(self):
        note_id = self.current_note()
        title, ok = QInputDialog.getText(self._page, "Rename note", "Name:", text=self.store.title(note_id))
        if ok:
            self.store.rename(note_id, title)

    def _delete(self):
        note_id = self.current_note()
        if len(self.store.ids()) > 1 and QMessageBox.question(
                self._page, "Delete note", f"Delete the note “{self.store.title(note_id)}”?") == QMessageBox.Yes:
            self.delete_note(note_id)
