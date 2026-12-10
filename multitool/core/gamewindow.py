"""Where the game window is on screen, in physical pixels, and mapping to Qt's logical pixels.

Qt 6 makes the process per-monitor DPI aware, so Win32 reports real (physical) pixels while Qt
widgets are placed in logical pixels. `to_logical` converts between the two.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from dataclasses import dataclass

from . import sendkeys


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def right(self) -> int:
        return self.x + self.w

    @property
    def bottom(self) -> int:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.right and self.y <= py < self.bottom

    def clipped(self, w: int, h: int) -> "Rect":
        """This rectangle cut to a w×h image (may come out empty)."""
        x0, y0 = max(0, self.x), max(0, self.y)
        x1, y1 = min(w, self.right), min(h, self.bottom)
        return Rect(x0, y0, max(0, x1 - x0), max(0, y1 - y0))


def _load_user32():
    if sys.platform != "win32":
        return None
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.GetClientRect.restype = wintypes.BOOL
    u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    u.ClientToScreen.restype = wintypes.BOOL
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetCursorPos.restype = wintypes.BOOL
    u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    u.SetCursorPos.restype = wintypes.BOOL
    return u


_user32 = _load_user32()


def game_rect() -> Rect | None:
    """The game's client area in physical screen pixels, if the game is the foreground window."""
    if _user32 is None or not sendkeys.game_is_foreground():
        return None
    hwnd = _user32.GetForegroundWindow()
    rc = wintypes.RECT()
    if not _user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    pt = wintypes.POINT(0, 0)
    if not _user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    w, h = rc.right - rc.left, rc.bottom - rc.top
    return Rect(pt.x, pt.y, w, h) if w > 0 and h > 0 else None


def cursor_pos() -> tuple[int, int] | None:
    if _user32 is None:
        return None
    pt = wintypes.POINT()
    return (pt.x, pt.y) if _user32.GetCursorPos(ctypes.byref(pt)) else None


def set_cursor(x: int, y: int) -> bool:
    return bool(_user32 and _user32.SetCursorPos(int(x), int(y)))


def to_logical(x: float, y: float) -> tuple[float, float]:
    """Physical screen pixel -> Qt logical coordinates (handles per-screen scaling).

    Qt keeps each screen's top-left at its native position and scales from there."""
    from PySide6.QtGui import QGuiApplication
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio()
        if g.x() <= x < g.x() + g.width() * dpr and g.y() <= y < g.y() + g.height() * dpr:
            return g.x() + (x - g.x()) / dpr, g.y() + (y - g.y()) / dpr
    return x, y


def scale_at(x: float, y: float) -> float:
    """Device pixel ratio of the screen holding a physical point."""
    from PySide6.QtGui import QGuiApplication
    for s in QGuiApplication.screens():
        g, dpr = s.geometry(), s.devicePixelRatio()
        if g.x() <= x < g.x() + g.width() * dpr and g.y() <= y < g.y() + g.height() * dpr:
            return dpr
    return 1.0
