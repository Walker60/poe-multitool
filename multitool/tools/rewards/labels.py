"""Price tags painted over the game, beside each reward item. Never takes mouse or keyboard input:
the tool tells it where the cursor is, and a tag under the cursor shows why it has no price."""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QWidget

from multitool.core.gamewindow import Rect, scale_at, to_logical

BG = QColor(14, 16, 20, 225)
BORDER = {"ninja": QColor(90, 170, 255), "trade": QColor(240, 190, 80), "": QColor(110, 115, 125)}
TEXT, DIM, BEST = QColor(235, 238, 242), QColor(160, 165, 175), QColor(120, 230, 140)
WANTED = QColor(255, 80, 220)
REASON_BG, REASON_BORDER = QColor(14, 16, 20, 245), QColor(220, 120, 110)
REASON_WIDTH = 230          # most u a reason box is wide before it wraps
MIN_NAME_PX = 8             # names shrink to fit a small item, but no smaller than this
WRAP = int(Qt.TextWordWrap | Qt.AlignHCenter | Qt.AlignVCenter)


@dataclass
class Tag:
    rect: Rect              # the item, in frame pixels (physical, relative to the game's client area)
    text: str               # "…" while loading, "?" when unknown
    source: str = ""        # "ninja" / "trade" / ""
    sub: str = ""           # small second line: the item name, or why there's no price
    best: bool = False      # the most valuable reward
    wanted: bool = False    # on the user's wanted list: highlighted
    wrap: bool = False      # a name: smaller text, wrapped to fit the item's width
    reason: str = ""        # shown while the cursor is over the tag: why it is "?"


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
        self._game: Rect | None = None
        self._dpr = 1.0
        self.hovered: int | None = None     # the tag whose reason is showing

    def show_on(self, game: Rect, u: float, side: str):
        """Cover the game's client area (physical pixels) and clear the tags."""
        self._game = game
        self._dpr = scale_at(game.x + 1, game.y + 1)
        x, y = to_logical(game.x, game.y)
        self.setGeometry(round(x), round(y), round(game.w / self._dpr), round(game.h / self._dpr))
        self.u, self.side = u, side
        self.tags = []
        self.hovered = None
        self.show()
        self.raise_()
        self.update()

    def set_tags(self, tags: list[Tag]):
        self.tags = tags
        if self.hovered is not None and self.hovered >= len(tags):
            self.hovered = None
        self.update()

    def hover_at(self, x: float | None, y: float | None) -> int | None:
        """The cursor is at (x, y) in frame pixels (None: away from the game). The tag under it
        that has a reason shows it. Returns that tag's index."""
        hit = None
        if x is not None and self._game is not None:
            k = 1 / self._dpr
            for i, (box, _sub) in enumerate(self._boxes()):
                if self.tags[i].reason and box.contains(x * k, y * k):
                    hit = i
        if hit != self.hovered:
            self.hovered = hit
            self.update()
        return hit

    def _fonts(self):
        size = max(8.0, 13 * self.u / self._dpr)
        font = QFont("Segoe UI")
        font.setPixelSize(round(size))
        font.setBold(True)
        small = QFont("Segoe UI")
        small.setPixelSize(round(size * 0.75))
        return size, font, small

    @staticmethod
    def _name_font(small: QFont, text: str, width: float) -> QFont:
        """Bold small text, made smaller (down to MIN_NAME_PX) until the longest word fits `width`."""
        f = QFont(small)
        f.setBold(True)
        longest = max(text.split(), key=len, default="")
        while f.pixelSize() > MIN_NAME_PX and QFontMetricsF(f).horizontalAdvance(longest) > width:
            f.setPixelSize(f.pixelSize() - 1)
        return f

    def _boxes(self) -> list[tuple[QRectF, str]]:
        """Each tag's box in widget pixels, and the second line it has room for."""
        k = 1 / self._dpr                       # frame pixels -> widget pixels
        size, font, small = self._fonts()
        fm, sfm = QFontMetricsF(font), QFontMetricsF(small)
        pad = size * 0.35
        out = []
        for t in self.tags:
            item = Rect(round(t.rect.x * k), round(t.rect.y * k), round(t.rect.w * k), round(t.rect.h * k))
            if t.wrap:                      # wrapped to the item's width, however many lines that takes
                most = max(1.0, item.w - 2 * pad)
                nfm = QFontMetricsF(self._name_font(small, t.text, most))
                most = max(most, *(nfm.horizontalAdvance(word) for word in t.text.split() or [""]))
                text = nfm.boundingRect(QRectF(0, 0, most, 10_000), WRAP, t.text)
                w, h = max(text.width(), most) + 2 * pad, text.height() + pad
                x, y = tag_box(item, w, h, self.side, 2 * pad if self.side == "right" else pad)
                x = min(max(0.0, x), self.width() - w)
                y = min(max(0.0, y), self.height() - h)
                out.append((QRectF(x, y, w, h), ""))
                continue
            sub = t.sub
            if self.side == "inside" and sfm.horizontalAdvance(sub) + 2 * pad > item.w:
                sub = ""                    # keep a small item's tag inside it: just the price
            w = max(fm.horizontalAdvance(t.text), sfm.horizontalAdvance(sub) if sub else 0) + 2 * pad
            h = fm.height() + (sfm.height() if sub else 0) + pad
            x, y = tag_box(item, w, h, self.side, 2 * pad if self.side == "right" else pad)
            x = min(max(0.0, x), self.width() - w)
            y = min(max(0.0, y), self.height() - h)
            out.append((QRectF(x, y, w, h), sub))
        return out

    def paintEvent(self, _e):
        if self._game is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        size, font, small = self._fonts()
        fm, sfm = QFontMetricsF(font), QFontMetricsF(small)
        pad = size * 0.35
        boxes = self._boxes()
        for t, (box, sub) in zip(self.tags, boxes):
            x, y, w = box.x(), box.y(), box.width()
            if t.wanted:                    # glow around the item's tag
                p.setPen(QPen(QColor(255, 80, 220, 90), max(1.0, size / 9) * 4))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box.adjusted(-pad / 2, -pad / 2, pad / 2, pad / 2), pad, pad)
            p.setPen(QPen(WANTED if t.wanted else BEST if t.best else BORDER.get(t.source, BORDER[""]),
                          max(1.0, size / 9) * (2 if t.wanted else 1)))
            p.setBrush(BG)
            p.drawRoundedRect(box, pad, pad)
            p.setPen(WANTED if t.wanted else BEST if t.best else TEXT)
            if t.wrap:
                p.setFont(self._name_font(small, t.text, max(1.0, box.width() - 2 * pad)))
                p.drawText(box.adjusted(pad, pad / 2, -pad, -pad / 2), WRAP, t.text)
                continue
            p.setFont(font)
            p.drawText(QRectF(x, y + pad / 2, w, fm.height()), Qt.AlignHCenter | Qt.AlignVCenter, t.text)
            if sub:
                p.setFont(small)
                p.setPen(DIM)
                p.drawText(QRectF(x, y + pad / 2 + fm.height(), w, sfm.height()),
                           Qt.AlignHCenter | Qt.AlignVCenter, sub)
        if self.hovered is not None and self.hovered < len(boxes):
            self._paint_reason(p, self.tags[self.hovered].reason, boxes[self.hovered][0], small, pad)
        p.end()

    def _paint_reason(self, p: QPainter, text: str, tag: QRectF, font: QFont, pad: float):
        """The reason in a box above the tag (below it if there is no room), kept on screen."""
        fm = QFontMetricsF(font)
        most = REASON_WIDTH * self.u / self._dpr
        flags = int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop)
        text_box = fm.boundingRect(QRectF(0, 0, most, 10_000), flags, text)
        w, h = text_box.width() + 2 * pad, text_box.height() + 2 * pad
        x = min(max(0.0, tag.center().x() - w / 2), self.width() - w)
        y = tag.y() - h - pad
        if y < 0:
            y = tag.bottom() + pad
        box = QRectF(x, y, w, h)
        p.setPen(QPen(REASON_BORDER, max(1.0, pad / 3)))
        p.setBrush(REASON_BG)
        p.drawRoundedRect(box, pad, pad)
        p.setFont(font)
        p.setPen(TEXT)
        p.drawText(box.adjusted(pad, pad, -pad, -pad), flags, text)
