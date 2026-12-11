"""Minimal keyboard input via Win32 SendInput, plus a foreground-window check."""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
INPUT_KEYBOARD, KEYEVENTF_KEYUP = 1, 0x0002

GAME_TITLES = ("Path of Exile 2", "Path of Exile")

class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _MOUSEINPUT(ctypes.Structure):  # only here so the union has the right size
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", _KEYBDINPUT), ("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


def _load_user32():
    """Our own user32 handle with declared signatures. The shared ctypes.windll.user32 returns
    every result as a C int, which would truncate a window handle on 64-bit Windows."""
    if sys.platform != "win32":
        return None
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    u.SendInput.restype = wintypes.UINT
    u.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u.GetAsyncKeyState.restype = wintypes.SHORT
    u.GetClipboardSequenceNumber.argtypes = []
    u.GetClipboardSequenceNumber.restype = wintypes.DWORD
    u.GetForegroundWindow.argtypes = []
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    u.GetWindowTextLengthW.restype = ctypes.c_int
    u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    u.GetWindowTextW.restype = ctypes.c_int
    u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    u.FindWindowW.restype = wintypes.HWND
    return u


_user32 = _load_user32()


def _key(vk: int, up: bool) -> _INPUT:
    return _INPUT(type=INPUT_KEYBOARD,
                  u=_INPUTUNION(ki=_KEYBDINPUT(wVk=vk, dwFlags=KEYEVENTF_KEYUP if up else 0)))


def _send(events: list[_INPUT]) -> bool:
    if _user32 is None or not events:
        return False
    arr = (_INPUT * len(events))(*events)
    return _user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT)) == len(events)


def release_modifiers() -> None:
    """Send key-up for modifiers the user is still holding (e.g. Shift from the hotkey)."""
    if _user32 is None:
        return
    held = [vk for vk in (VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN)
            if _user32.GetAsyncKeyState(vk) & 0x8000]
    _send([_key(vk, True) for vk in held])


def ctrl_chord(letter: str) -> bool:
    """Press and release Ctrl+<letter>."""
    vk = ord(letter.upper())
    return _send([_key(VK_CONTROL, False), _key(vk, False), _key(vk, True), _key(VK_CONTROL, True)])


def ctrl_alt_chord(letter: str) -> bool:
    """Press and release Ctrl+Alt+<letter> (PoE2: copy item text with mod ranges and tiers)."""
    vk = ord(letter.upper())
    return _send([_key(VK_CONTROL, False), _key(VK_MENU, False), _key(vk, False), _key(vk, True),
                  _key(VK_MENU, True), _key(VK_CONTROL, True)])


def clipboard_sequence() -> int:
    """Changes every time the clipboard content changes (0 when unavailable)."""
    return int(_user32.GetClipboardSequenceNumber()) if _user32 else 0


def foreground_title() -> str:
    if _user32 is None:
        return ""
    hwnd = _user32.GetForegroundWindow()
    n = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    _user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def game_is_foreground() -> bool:
    return foreground_title().strip() in GAME_TITLES


def game_window_open() -> bool:
    """True if a game window exists (focused or not, minimised included)."""
    if _user32 is None:
        return False
    return any(_user32.FindWindowW(None, t) for t in GAME_TITLES)
