"""In-game notes overlay: an always-on-top window you can type notes into."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QMessageBox, QSizeGrip, QToolButton,
                               QVBoxLayout)

from multitool.ui.overlay import DragHeader, OverlayWindow, ask_text, clear_menu

from .editor import NoteEditor

if TYPE_CHECKING:
    from .tool import NotesTool

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 14px; font-weight: 600; color: #f2d27a; }
#Footer { color: #8a8f98; font-size: 11px; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QToolButton:checked { background: #3a3f47; border-radius: 4px; color: #f2d27a; }
QToolButton#Fmt { min-width: 16px; font-size: 13px; }
QToolButton::menu-button { border: none; width: 12px; }
QTextEdit { background: #101215; color: #e6e9ee; border: 1px solid #2a2f37; border-radius: 4px;
            selection-background-color: #4a5260; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
QMenu::item:disabled { color: #6b7079; }
"""


def confirm(parent, title: str, text: str) -> bool:
    """A Yes/No box that stays above the always-on-top overlays."""
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.No, parent)
    box.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    box.show()
    box.raise_()
    box.activateWindow()
    ok = box.exec() == QMessageBox.Yes
    box.deleteLater()
    return ok


class NotesOverlay(OverlayWindow):
    def __init__(self, tool: "NotesTool"):
        # Accepts focus so you can type: the game keeps focus until you click into the notes.
        super().__init__(tool.settings, "notes", "Notes", min_size=(220, 160),
                         default_geometry=("left", 40, 160, 340, 420), default_opacity=0.95,
                         style=STYLE, accept_focus=True)
        self.tool = tool
        self.store = tool.store

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = DragHeader(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.title = QLabel(objectName="Title")
        h.addWidget(self.title, 1)
        self.menu_btn = self._btn("☰", "Notes and options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.lock_btn.setCheckable(True)
        close = self._btn("✕", "Hide (Esc, or the hotkey)", self.hide)
        for b in (self.menu_btn, self.lock_btn, close):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        self.editor = NoteEditor(self.store)
        self.editor.edit.escape_pressed.connect(self.hide)
        root.addWidget(self.editor, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.footer = QLabel(objectName="Footer")
        foot.addWidget(self.footer, 1)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self.finish_setup()
        self.editor.set_font_size(tool.font_size())
        self.store.changed.connect(self.refresh)
        self.refresh()

    # ----- which note -----
    def refresh(self):
        note_id = self.tool.current_note()
        if note_id != self.editor.note_id:
            self.editor.load(note_id)
        self.title.setText(self.store.title(note_id))
        self.footer_idle()

    def footer_idle(self):
        if self.footer is not None:
            self.footer.setText(self.store.save_error)

    def hideEvent(self, e):
        self.editor.save()
        super().hideEvent(e)

    def present_focused(self):
        """Show the notes ready to type into."""
        self.present()
        self.activateWindow()
        self.editor.edit.setFocus()

    def toggle_focused(self):
        if self.isVisible() and self.isActiveWindow():
            self.hide()
        else:
            self.present_focused()

    # ----- menu -----
    def _build_menu(self):
        clear_menu(self.menu)
        current = self.tool.current_note()
        group = QActionGroup(self.menu)
        for note_id in self.store.ids():
            a = self.menu.addAction(self.store.title(note_id))
            a.setCheckable(True)
            a.setChecked(note_id == current)
            a.setActionGroup(group)
            a.triggered.connect(lambda _=False, n=note_id: self.tool.set_current_note(n))
        self.menu.addSeparator()
        self.menu.addAction("New note…", self._new)
        self.menu.addAction("Rename note…", self._rename)
        delete = self.menu.addAction("Delete note…", self._delete)
        delete.setEnabled(len(self.store.ids()) > 1)
        self.menu.addSeparator()
        size = self.tool.font_size()
        bigger = self.menu.addAction("Larger text", lambda: self.tool.set_font_size(size + 1))
        smaller = self.menu.addAction("Smaller text", lambda: self.tool.set_font_size(size - 1))
        bigger.setEnabled(size < self.tool.MAX_FONT)
        smaller.setEnabled(size > self.tool.MIN_FONT)
        self.add_opacity_slider(self.menu)

    def _new(self):
        title, ok = ask_text(self, "New note", "Name:")
        if ok:
            self.tool.set_current_note(self.store.add(title))
            self.present_focused()

    def _rename(self):
        note_id = self.tool.current_note()
        title, ok = ask_text(self, "Rename note", "Name:", self.store.title(note_id))
        if ok:
            self.store.rename(note_id, title)

    def _delete(self):
        note_id = self.tool.current_note()
        if confirm(self, "Delete note", f"Delete the note “{self.store.title(note_id)}”?"):
            self.tool.delete_note(note_id)
