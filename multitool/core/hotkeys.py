"""System-wide hotkeys via Win32 RegisterHotKey (works while the game has focus)."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, Qt, QTimer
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
    # Shift+<key> is recorded by QKeySequenceEdit as the shifted symbol (US layout),
    # e.g. Shift+1 -> "Shift+!": map those back to the physical key.
    Qt.Key_Exclam: 0x31, Qt.Key_At: 0x32, Qt.Key_NumberSign: 0x33, Qt.Key_Dollar: 0x34,
    Qt.Key_Percent: 0x35, Qt.Key_AsciiCircum: 0x36, Qt.Key_Ampersand: 0x37,
    Qt.Key_Asterisk: 0x38, Qt.Key_ParenLeft: 0x39, Qt.Key_ParenRight: 0x30,
    Qt.Key_Underscore: 0xBD, Qt.Key_Plus: 0xBB, Qt.Key_BraceLeft: 0xDB, Qt.Key_BraceRight: 0xDD,
    Qt.Key_Bar: 0xDC, Qt.Key_Colon: 0xBA, Qt.Key_QuoteDbl: 0xDE, Qt.Key_Less: 0xBC,
    Qt.Key_Greater: 0xBE, Qt.Key_Question: 0xBF,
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


ERROR_HOTKEY_ALREADY_REGISTERED = 1409


def _load_user32():
    if sys.platform != "win32":
        return None
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u.RegisterHotKey.restype = wintypes.BOOL
    u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    u.UnregisterHotKey.restype = wintypes.BOOL
    return u


class HotkeyManager(QAbstractNativeEventFilter):
    """Registers named hotkeys and calls their callbacks on WM_HOTKEY.

    Each name keeps one id for the whole session (Windows allows ids 1..0xBFFF), so
    re-registering on every focus change or settings edit never runs out.
    Callbacks run from the event loop just after the hotkey, not inside the native filter.
    """

    def __init__(self):
        super().__init__()
        self._ids: dict[str, int] = {}                   # name -> stable hotkey id
        self._active: dict[str, tuple[int, int]] = {}    # name -> (mods, vk) registered now
        self._callbacks: dict[int, Callable[[], None]] = {}
        self._suspended = False
        self.errors: dict[str, str] = {}
        self._user32 = _load_user32()
        QCoreApplication.instance().installNativeEventFilter(self)

    def _id_for(self, name: str) -> int:
        return self._ids.setdefault(name, len(self._ids) + 1)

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
        same = next((n for n, combo in self._active.items() if combo == parsed), None)
        if same is not None:
            self.errors[name] = f"{sequence} is already used by another MultiTool hotkey"
            return False
        hid = self._id_for(name)
        if not self._suspended and not self._user32.RegisterHotKey(None, hid, parsed[0], parsed[1]):
            err = ctypes.get_last_error()
            self.errors[name] = (f"{sequence} is already in use by another program"
                                 if err == ERROR_HOTKEY_ALREADY_REGISTERED
                                 else f"Couldn't register {sequence} (Windows error {err})")
            return False
        self._active[name] = parsed
        self._callbacks[hid] = callback
        return True

    def unregister(self, name: str) -> None:
        if self._active.pop(name, None) is None:
            return
        hid = self._ids[name]
        self._callbacks.pop(hid, None)
        if self._user32 and not self._suspended:
            self._user32.UnregisterHotKey(None, hid)

    def unregister_all(self) -> None:
        for name in list(self._active):
            self.unregister(name)

    @property
    def suspended(self) -> bool:
        return self._suspended

    def suspend(self) -> None:
        """Release every hotkey with Windows (e.g. while the user records a new combo), keeping
        the registrations so resume() can restore them."""
        if self._suspended or not self._user32:
            return
        for name in self._active:
            self._user32.UnregisterHotKey(None, self._ids[name])
        self._suspended = True

    def resume(self) -> None:
        if not self._suspended:
            return
        self._suspended = False
        for name, (mods, vk) in list(self._active.items()):
            if not self._user32.RegisterHotKey(None, self._ids[name], mods, vk):
                self._callbacks.pop(self._ids[name], None)
                del self._active[name]
                self.errors[name] = "Another program took this hotkey"

    def nativeEventFilter(self, event_type, message):
        if event_type == b"windows_generic_MSG" or event_type == "windows_generic_MSG":
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                cb = self._callbacks.get(msg.wParam)
                if cb:
                    # Run outside the native filter: an exception or a slow tool can't break it.
                    QTimer.singleShot(0, cb)
                    return True, 0
        return False, 0
