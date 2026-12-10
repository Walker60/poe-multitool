"""Screen capture into numpy arrays (RGB, uint8, shape h×w×3).

Uses GDI BitBlt from the desktop, in physical pixels, so it is independent of Qt's DPI scaling.
Works for windowed and borderless-fullscreen games (the PoE2 default).
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

import numpy as np

from .gamewindow import Rect

SRCCOPY, CAPTUREBLT, DIB_RGB_COLORS, BI_RGB = 0x00CC0020, 0x40000000, 0, 0


class CaptureError(Exception):
    pass


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]


def _libs():
    if sys.platform != "win32":
        return None, None
    u = ctypes.WinDLL("user32", use_last_error=True)
    g = ctypes.WinDLL("gdi32", use_last_error=True)
    u.GetDC.argtypes = [wintypes.HWND]
    u.GetDC.restype = wintypes.HDC
    u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    g.CreateCompatibleDC.argtypes = [wintypes.HDC]
    g.CreateCompatibleDC.restype = wintypes.HDC
    g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    g.SelectObject.restype = wintypes.HGDIOBJ
    g.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                         wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    g.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    g.DeleteDC.argtypes = [wintypes.HDC]
    return u, g


_user32, _gdi32 = _libs()


def grab(rect: Rect) -> np.ndarray:
    """Pixels of a physical-screen rectangle, as an RGB array."""
    if _user32 is None:
        raise CaptureError("Screen capture needs Windows.")
    w, h = rect.w, rect.h
    screen = _user32.GetDC(None)
    mem = _gdi32.CreateCompatibleDC(screen)
    bmp = _gdi32.CreateCompatibleBitmap(screen, w, h)
    old = _gdi32.SelectObject(mem, bmp)
    try:
        if not _gdi32.BitBlt(mem, 0, 0, w, h, screen, rect.x, rect.y, SRCCOPY | CAPTUREBLT):
            raise CaptureError("Couldn't capture the screen.")
        info = _BITMAPINFOHEADER(biSize=ctypes.sizeof(_BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                 biPlanes=1, biBitCount=32, biCompression=BI_RGB)
        buf = np.empty((h, w, 4), dtype=np.uint8)
        if _gdi32.GetDIBits(mem, bmp, 0, h, buf.ctypes.data, ctypes.byref(info), DIB_RGB_COLORS) != h:
            raise CaptureError("Couldn't read the captured pixels.")
    finally:
        _gdi32.SelectObject(mem, old)
        _gdi32.DeleteObject(bmp)
        _gdi32.DeleteDC(mem)
        _user32.ReleaseDC(None, screen)
    return np.ascontiguousarray(buf[:, :, 2::-1])       # BGRA -> RGB


def from_qimage(img) -> np.ndarray:
    """QImage -> RGB array (copies)."""
    from PySide6.QtGui import QImage
    img = img.convertToFormat(QImage.Format_RGB888)
    w, h, stride = img.width(), img.height(), img.bytesPerLine()
    raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=stride * h).reshape(h, stride)
    return raw[:, :w * 3].reshape(h, w, 3).copy()


def to_qimage(arr: np.ndarray):
    """RGB array -> QImage (copies)."""
    from PySide6.QtGui import QImage
    arr = np.ascontiguousarray(arr[:, :, :3])
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format_RGB888).copy()


def load(path) -> np.ndarray:
    """Read an image file (PNG, JPG, …) into an RGB array."""
    from PySide6.QtGui import QImage
    img = QImage(str(path))
    if img.isNull():
        raise CaptureError(f"Couldn't read the image {path}")
    return from_qimage(img)


def save(arr: np.ndarray, path) -> bool:
    return to_qimage(arr).save(str(path))


def resize(arr: np.ndarray, w: int, h: int) -> np.ndarray:
    """Smooth resize (Qt does the filtering)."""
    from PySide6.QtCore import Qt
    img = to_qimage(arr).scaled(max(1, w), max(1, h), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    return from_qimage(img)
