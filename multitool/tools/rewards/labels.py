"""Price tags painted over the game, beside each reward item. Never takes mouse or keyboard input."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QWidget

from multitool.core.gamewindow import Rect, scale_at, to_logical

BG = QColor(14, 16, 20, 225)
BORDER = {"ninja": QColor(90, 170, 255), "trade": QColor(240, 190, 80), "": QColor(110, 115, 125)}
TEXT, DIM, BEST = QColor(235, 238, 242), QColor(160, 165, 175), QColor(120, 230, 140)


@dataclass
class Tag:
    rect: Rect              # the item, in frame pixels (physical, relative to the game's client area)
    text: str               # "…" while loading, "?" when unknown
    source: str = ""        # "ninja" / "trade" / ""
    sub: str = ""           # small second line: the item name, or why there's no price
    best: bool = False      # the most valuable reward


def tag_box(item: Rect, w: float, h: float, side: str, gap: float) -> tuple[float, float]:
    """Top-left of a tag w×h for an item rectangle: right of a text line, or inside the bottom of
    a picture. In the same pixels as `item`."""
    if side == "right":
        return item.right + gap, item.y + (item.h - h) / 2
    return item.x + (item.w - w) / 2, item.bottom - h - gap


class LabelOverlay(QWidget):
    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setWindowTitle("Reward prices")
        self.tags: list[Tag] = []
        self.side = "right"
        self.u = 1.0                    # physical pixels per u
        self.total = ""
        self.header = ""                # e.g. "Ritual" / "Rune Remnant"
        self.header_at: Rect | None = None
        self._game: Rect | None = None
        self._dpr = 1.0

    def show_on(self, game: Rect, u: float, side: str, header: str, header_at: Rect | None):
        """Cover the game's client area (physical pixels) and clear the tags."""
        self._game = game
        self._dpr = scale_at(game.x + 1, game.y + 1)
        x, y = to_logical(game.x, game.y)
        self.setGeometry(round(x), round(y), round(game.w / self._dpr), round(game.h / self._dpr))
        self.u, self.side, self.header, self.header_at = u, side, header, header_at
        self.tags, self.total = [], ""
        self.show()
        self.raise_()
        self.update()

    def set_tags(self, tags: list[Tag], total: str = ""):
        self.tags, self.total = tags, total
        self.update()

    def paintEvent(self, _e):
        if self._game is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        k = 1 / self._dpr                       # frame pixels -> widget pixels
        size = max(8.0, 13 * self.u * k)
        font = QFont("Segoe UI")
        font.setPixelSize(round(size))
        font.setBold(True)
        small = QFont("Segoe UI")
        small.setPixelSize(round(size * 0.75))
        fm, sfm = QFontMetricsF(font), QFontMetricsF(small)
        pad = size * 0.35
        for t in self.tags:
            item = Rect(round(t.rect.x * k), round(t.rect.y * k), round(t.rect.w * k), round(t.rect.h * k))
            sub = t.sub
            if self.side == "inside" and sfm.horizontalAdvance(sub) + 2 * pad > item.w:
                sub = ""                    # keep a small item's tag inside it: just the price
            w = max(fm.horizontalAdvance(t.text), sfm.horizontalAdvance(sub) if sub else 0) + 2 * pad
            h = fm.height() + (sfm.height() if sub else 0) + pad
            x, y = tag_box(item, w, h, self.side, 2 * pad if self.side == "right" else pad)
            x = min(max(0.0, x), self.width() - w)
            y = min(max(0.0, y), self.height() - h)
            box = QRectF(x, y, w, h)
            p.setPen(QPen(BEST if t.best else BORDER.get(t.source, BORDER[""]), max(1.0, size / 9)))
            p.setBrush(BG)
            p.drawRoundedRect(box, pad, pad)
            p.setFont(font)
            p.setPen(BEST if t.best else TEXT)
            p.drawText(QRectF(x, y + pad / 2, w, fm.height()), Qt.AlignHCenter | Qt.AlignVCenter, t.text)
            if sub:
                p.setFont(small)
                p.setPen(DIM)
                p.drawText(QRectF(x, y + pad / 2 + fm.height(), w, sfm.height()),
                           Qt.AlignHCenter | Qt.AlignVCenter, sub)
        if self.total or self.header:
            text = f"{self.header}  ·  total {self.total}" if self.total else self.header
            p.setFont(font)
            w, h = fm.horizontalAdvance(text) + 2 * pad, fm.height() + pad
            if self.header_at is not None:
                a = self.header_at
                x = (a.x + a.w / 2) * k - w / 2
                y = a.y * k - h - pad
                if y < 0:
                    y = (a.y + a.h) * k + pad           # no room above: just below it
            else:
                x, y = (self.width() - w) / 2, pad
            x = min(max(0.0, x), self.width() - w)
            y = min(max(0.0, y), self.height() - h)
            p.setPen(QPen(BORDER[""], 1))
            p.setBrush(BG)
            p.drawRoundedRect(QRectF(x, y, w, h), pad, pad)
            p.setPen(TEXT)
            p.drawText(QRectF(x, y, w, h), Qt.AlignCenter, text)
        p.end()
