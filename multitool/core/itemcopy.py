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

    def __init__(self, hotkeys, parent: QObject | None = None):
        """hotkeys: the app's HotkeyManager (None only in tests). Our hotkeys are released while
        the keystroke is sent: one of them may be Ctrl+Alt+C (Compare's default), and Windows
        would hand the keystroke to us instead of the game."""
        super().__init__(parent)
        self._hotkeys = hotkeys
        self._paused = False    # we suspended the hotkeys and must resume them
        self._gen = 0           # bumped by every copy(); a stale poll chain stops itself
        self._seq = 0
        self._polls = 0
        self._on_text: Callable[[str], None] | None = None
        self._on_error: Callable[[str], None] | None = None

    def copy(self, on_text: Callable[[str], None], on_error: Callable[[str], None]) -> None:
        """Call only while the game has focus. Exactly one of the callbacks runs later.

        A new copy() while one is still waiting supersedes it: only the newest call's
        callbacks run, once."""
        self._gen += 1
        self._on_text, self._on_error = on_text, on_error
        sendkeys.release_modifiers()
        self._seq = sendkeys.clipboard_sequence()
        self._polls = 0
        self._pause_hotkeys()
        if not sendkeys.ctrl_alt_chord("C"):
            self._resume_hotkeys()
            on_error(NOT_SENT)
            return
        gen = self._gen
        QTimer.singleShot(POLL_MS, lambda: self._poll(gen))

    def _pause_hotkeys(self):
        if self._hotkeys is not None and not self._paused and not self._hotkeys.suspended:
            self._hotkeys.suspend()
            self._paused = True

    def _resume_hotkeys(self):
        if self._paused:
            self._paused = False
            self._hotkeys.resume()

    def _poll(self, gen: int):
        if gen != self._gen:
            return
        # The sequence number also changes when the game empties the clipboard, just before
        # it puts the item text there: keep polling until there is text.
        text = QGuiApplication.clipboard().text() if sendkeys.clipboard_sequence() != self._seq else ""
        if text:
            self._resume_hotkeys()
            self._on_text(text)
        elif self._polls < MAX_POLLS:
            self._polls += 1
            QTimer.singleShot(POLL_MS, lambda: self._poll(gen))
        else:
            self._resume_hotkeys()
            self._on_error(NOTHING_COPIED)
