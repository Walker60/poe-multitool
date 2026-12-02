"""System-wide hotkeys via Win32 RegisterHotKey (works while the game has focus)."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, Qt
from PySide6.QtGui import QKeySequence

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

_SPECIAL_VK = {
    Qt.Key_Space: 0x20, Qt.Key_Tab: 0x09, Qt.Key_Return: 0x0D, Qt.Key_Enter: 0x0D,
    Qt.Key_Escape: 0x1B, Qt.Key_Backspace: 0x08, Qt.Key_Insert: 0x2D, Qt.Key_Delete: 0x2E,
    Qt.Key_Home: 0x24, Qt.Key_End: 0x23, Qt.Key_PageUp: 0x21, Qt.Key_PageDown: 0x22,
    Qt.Key_Left: 0x25, Qt.Key_Up: 0x26, Qt.Key_Right: 0x27, Qt.Key_Down: 0x28,
    Qt.Key_Pause: 0x13, Qt.Key_Print: 0x2C, Qt.Key_ScrollLock: 0x91,
    Qt.Key_QuoteLeft: 0xC0, Qt.Key_AsciiTilde: 0xC0, Qt.Key_Minus: 0xBD, Qt.Key_Equal: 0xBB,
    Qt.Key_BracketLeft: 0xDB, Qt.Key_BracketRight: 0xDD, Qt.Key_Backslash: 0xDC,
    Qt.Key_Semicolon: 0xBA, Qt.Key_Apostrophe: 0xDE, Qt.Key_Comma: 0xBC,
    Qt.Key_Period: 0xBE, Qt.Key_Slash: 0xBF,
}


def sequence_to_win(seq: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+G' -> (modifiers, virtual-key). None if empty/unsupported."""
    ks = QKeySequence(seq)
    if ks.isEmpty():
        return None
    combo = ks[0]
    key = combo.key()
    mods_q = combo.keyboardModifiers()
    mods = MOD_NOREPEAT
    if mods_q & Qt.ControlModifier:
        mods |= MOD_CONTROL
    if mods_q & Qt.AltModifier:
        mods |= MOD_ALT
    if mods_q & Qt.ShiftModifier:
        mods |= MOD_SHIFT
    if mods_q & Qt.MetaModifier:
        mods |= MOD_WIN
    k = int(key.value if hasattr(key, "value") else key)
    if Qt.Key_A.value <= k <= Qt.Key_Z.value or Qt.Key_0.value <= k <= Qt.Key_9.value:
        vk = k  # ASCII == VK for letters/digits
    elif Qt.Key_F1.value <= k <= Qt.Key_F24.value:
        vk = 0x70 + (k - Qt.Key_F1.value)
    else:
        vk = _SPECIAL_VK.get(key)
        if vk is None:
            return None
    return mods, vk


class HotkeyManager(QAbstractNativeEventFilter):
    """Registers named hotkeys and calls their callbacks on WM_HOTKEY."""

    def __init__(self):
        super().__init__()
        self._next_id = 1
        self._by_name: dict[str, int] = {}
        self._callbacks: dict[int, Callable[[], None]] = {}
        self.errors: dict[str, str] = {}
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" else None
        QCoreApplication.instance().installNativeEventFilter(self)

    def register(self, name: str, sequence: str, callback: Callable[[], None]) -> bool:
        self.unregister(name)
        self.errors.pop(name, None)
        if not sequence:
            return True
        parsed = sequence_to_win(sequence)
        if parsed is None:
            self.errors[name] = f"Unsupported key: {sequence}"
            return False
        if self._user32 is None:
            self.errors[name] = "Global hotkeys need Windows"
            return False
        hid = self._next_id
        self._next_id += 1
        if not self._user32.RegisterHotKey(None, hid, parsed[0], parsed[1]):
            self.errors[name] = f"{sequence} is already in use by another program"
            return False
        self._by_name[name] = hid
        self._callbacks[hid] = callback
        return True

    def unregister(self, name: str) -> None:
        hid = self._by_name.pop(name, None)
        if hid is not None:
            self._callbacks.pop(hid, None)
            if self._user32:
                self._user32.UnregisterHotKey(None, hid)

    def unregister_all(self) -> None:
        for name in list(self._by_name):
            self.unregister(name)

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                cb = self._callbacks.get(msg.wParam)
                if cb:
                    cb()
                    return True, 0
        return False, 0
