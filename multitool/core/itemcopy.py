"""Copy the item under the game's mouse cursor (Ctrl+Alt+C) and hand its text back."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QObject, QTimer
from PySide6.QtGui import QGuiApplication

from . import sendkeys

POLL_MS = 40
MAX_POLLS = 20          # ~0.8 s for the game to fill the clipboard

NOT_SENT = "Couldn't send keys to the game."
NOTHING_COPIED = "No item copied. Hover an item in game and try again."


class ItemCopier(QObject):
    """Sends Ctrl+Alt+C to the game and waits for the clipboard to change."""

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._seq = 0
        self._polls = 0
        self._on_text: Callable[[str], None] | None = None
        self._on_error: Callable[[str], None] | None = None

    def copy(self, on_text: Callable[[str], None], on_error: Callable[[str], None]) -> None:
        """Call only while the game has focus. Exactly one of the callbacks runs later."""
        self._on_text, self._on_error = on_text, on_error
        sendkeys.release_modifiers()
        self._seq = sendkeys.clipboard_sequence()
        self._polls = 0
        if not sendkeys.ctrl_alt_chord("C"):
            on_error(NOT_SENT)
            return
        QTimer.singleShot(POLL_MS, self._poll)

    def _poll(self):
        if sendkeys.clipboard_sequence() != self._seq:
            self._on_text(QGuiApplication.clipboard().text())
        elif self._polls < MAX_POLLS:
            self._polls += 1
            QTimer.singleShot(POLL_MS, self._poll)
        else:
            self._on_error(NOTHING_COPIED)
