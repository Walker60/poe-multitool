"""Text recognition with the OCR engine built into Windows 10/11 (Windows.Media.Ocr).

Blocking; call from a worker thread. Needs the winrt packages from pyproject and an installed
Windows display language with OCR support (English ships with it on every English Windows).
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import numpy as np

from .gamewindow import Rect


class OcrError(Exception):
    pass


@dataclass
class OcrLine:
    text: str
    rect: Rect              # in the pixels of the image passed to recognize()
    height: float           # tallest word, a measure of the text size


_engine = None


def _get_engine():
    global _engine
    if _engine is not None:
        return _engine
    try:
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
    except ImportError as e:
        raise OcrError("Windows OCR isn't available (the winrt packages are missing).") from e
    eng = None
    try:
        eng = OcrEngine.try_create_from_language(Language("en-US"))
    except Exception:
        pass
    if eng is None:
        eng = OcrEngine.try_create_from_user_profile_languages()
    if eng is None:
        raise OcrError("Windows OCR has no language installed. Add English in Windows Settings → "
                       "Time & language → Language, with its optical character recognition feature.")
    _engine = eng
    return eng


def max_dimension() -> int:
    try:
        from winrt.windows.media.ocr import OcrEngine
        return int(OcrEngine.max_image_dimension)
    except Exception:
        return 10000


def recognize(arr: np.ndarray, scale: float = 1.0) -> list[OcrLine]:
    """Read the text lines of an RGB image. `scale` enlarges the image first (small text reads
    better bigger); returned rectangles are in the original image's pixels either way."""
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter

    from . import capture
    eng = _get_engine()
    h, w = arr.shape[:2]
    limit = max_dimension()
    scale = min(scale, limit / max(w, 1), limit / max(h, 1))
    if abs(scale - 1.0) > 0.01:
        arr = capture.resize(arr, round(w * scale), round(h * scale))
    sh, sw = arr.shape[:2]
    rgba = np.empty((sh, sw, 4), dtype=np.uint8)
    rgba[:, :, :3] = arr[:, :, :3]
    rgba[:, :, 3] = 255
    writer = DataWriter()
    writer.write_bytes(rgba.tobytes())
    bmp = SoftwareBitmap.create_copy_from_buffer(writer.detach_buffer(), BitmapPixelFormat.RGBA8,
                                                 sw, sh, BitmapAlphaMode.PREMULTIPLIED)

    async def run():
        return await eng.recognize_async(bmp)

    try:
        result = asyncio.run(run())
    except Exception as e:
        raise OcrError(f"Windows OCR failed: {e}") from e
    sx, sy = w / sw, h / sh
    lines = []
    for ln in result.lines:
        boxes = [wd.bounding_rect for wd in ln.words]
        if not boxes:
            continue
        x0 = min(b.x for b in boxes)
        y0 = min(b.y for b in boxes)
        x1 = max(b.x + b.width for b in boxes)
        y1 = max(b.y + b.height for b in boxes)
        lines.append(OcrLine(ln.text, Rect(round(x0 * sx), round(y0 * sy), round((x1 - x0) * sx),
                                           round((y1 - y0) * sy)),
                             max(b.height for b in boxes) * sy))
    return lines
