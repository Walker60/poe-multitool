"""In-game overlay: what changes if you equip the hovered item instead of what you wear."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QScrollArea, QSizeGrip, QToolButton, QVBoxLayout, QWidget)

from .stats import Comparison, ItemStats, Row, compare, slot_for

if TYPE_CHECKING:
    from .tool import CompareTool

GAIN, LOSS, SAME = "#7fd18b", "#e57373", "#8a8f98"

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 14px; font-weight: 600; color: #f2d27a; }
#Sub, #Footer { color: #8a8f98; font-size: 11px; }
#Section { color: #f2d27a; font-weight: 700; font-size: 12px; padding-top: 6px; }
#Name { color: #d9dde3; }
#Values { color: #8a8f98; font-size: 11px; }
#Muted { color: #8a8f98; }
#Error { color: #e57373; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QPushButton { color: #0f1114; background: #f2d27a; border: none; border-radius: 4px; padding: 3px 10px;
              font-weight: 600; }
QPushButton:hover { background: #f6dd96; }
QComboBox { background: #101215; color: #e6e9ee; border: 1px solid #343a43; border-radius: 3px; padding: 2px 6px; }
QComboBox QAbstractItemView { background: #1c1f24; color: #d9dde3; selection-background-color: #2c3139; }
QScrollArea, #Content { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
QMenu::item:disabled { color: #6b7079; }
"""


def _label(text: str, name: str = "Name", color: str = "", wrap: bool = True) -> QLabel:
    lbl = QLabel(text, objectName=name)
    lbl.setWordWrap(wrap)
    lbl.setTextFormat(Qt.PlainText)
    lbl.setTextInteractionFlags(Qt.NoTextInteraction)
    if color:
        lbl.setStyleSheet(f"color: {color};")
    return lbl


def _color(delta: float) -> str:
    return GAIN if delta > 1e-9 else LOSS if delta < -1e-9 else SAME


def _arrow(row: Row) -> str:
    if not row.old and not row.new:
        return ""
    return f"{row.old or '—'} → {row.new or '—'}"


class _DragHeader(QWidget):
    def __init__(self, overlay: "CompareOverlay"):
        super().__init__(overlay)
        self.overlay = overlay
        self._drag: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.overlay.locked:
            self._drag = e.globalPosition().toPoint() - self.overlay.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.overlay.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.overlay.geometry_changed()


class CompareOverlay(QWidget):
    visibility_changed = Signal(bool)

    def __init__(self, tool: "CompareTool"):
        # Never takes focus, so the game keeps keyboard focus while you click here.
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Item Compare")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(260, 180)
        self.locked = bool(self.settings.get("compare.locked"))
        self.item: ItemStats | None = None          # the hovered item being compared
        self.message = ("", False)                   # shown instead of a comparison

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = _DragHeader(self)
        self.header.setCursor(Qt.SizeAllCursor)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel(objectName="Title")
        self.sub = QLabel(objectName="Sub")
        self.sub.setWordWrap(True)
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.menu_btn = self._btn("☰", "Saved gear and options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.lock_btn.setCheckable(True)
        close = self._btn("✕", "Hide overlay (hotkey shows it again)", self.hide)
        for b in (self.menu_btn, self.lock_btn, close):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        self.against = QComboBox()
        self.against.setFocusPolicy(Qt.NoFocus)
        self.against.activated.connect(lambda _i: self._render())
        root.addWidget(self.against)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.footer = QLabel(objectName="Footer")
        self.footer.setWordWrap(True)
        foot.addWidget(self.footer, 1)
        self.equip_btn = QPushButton("Set as equipped")
        self.equip_btn.setFocusPolicy(Qt.NoFocus)
        self.equip_btn.setToolTip("You put this item on: compare future items against it")
        self.equip_btn.clicked.connect(self._equip_shown)
        foot.addWidget(self.equip_btn, 0, Qt.AlignBottom)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_geometry)
        self._footer_timer = QTimer(self, singleShot=True, interval=4000)
        self._footer_timer.timeout.connect(lambda: self.footer.setText(""))
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("compare.opacity", 0.95)))
        self._apply_lock()
        self._render()

    # ----- window plumbing -----
    def _btn(self, text, tip, slot=None) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.ArrowCursor)
        if slot:
            b.clicked.connect(slot)
        return b

    def _restore_geometry(self):
        geo = self.settings.get("compare.geometry")
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.setGeometry(screen.right() - 380, screen.top() + 120, 340, 460)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("compare.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def showEvent(self, e):
        super().showEvent(e)
        self.visibility_changed.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set("compare.locked", self.locked)
        self._apply_lock()

    def _apply_lock(self):
        self.lock_btn.setChecked(self.locked)
        self.lock_btn.setText("🔒" if self.locked else "🔓")
        self.grip.setVisible(not self.locked)
        self.header.setCursor(Qt.ArrowCursor if self.locked else Qt.SizeAllCursor)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.present()

    def present(self):
        self.show()
        self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    def flash(self, message: str):
        self.footer.setText(message)
        self._footer_timer.start()

    # ----- what to show -----
    def show_message(self, text: str, error: bool = False):
        self.item = None
        self.message = (text, error)
        self.present()
        self._render()

    def show_item(self, item: ItemStats):
        self.item = item
        self.message = ("", False)
        self.present()
        self._render()

    def refresh(self):
        """Saved gear or the character changed: compare the shown item again."""
        self._render()

    def _candidates(self) -> list[ItemStats]:
        if self.item is None:
            return []
        return self.tool.store.equipped(self.tool.character(), self.item.slot[0])

    def _equip_shown(self):
        if self.item is None:
            return
        cands = self._candidates()
        replace = self.against.currentIndex() if len(cands) >= self.item.slot[2] else None
        self.tool.equip(self.item, replace)

    # ----- menu -----
    def _build_menu(self):
        m = self.menu
        m.clear()
        char = self.tool.character()
        saved = self.tool.store.all_equipped(char)
        sub = m.addMenu(f"Saved gear for {char}".replace("&", "&&"))
        if not saved:
            a = sub.addAction("Nothing saved yet")
            a.setEnabled(False)
        for slot, index, item in sorted(saved, key=lambda s: (s[2].slot[1], s[1])):
            label = f"{item.slot[1]}: {item.name}  — remove".replace("&", "&&")
            sub.addAction(label, lambda s=slot, i=index: self.tool.store.remove(char, s, i))
        chars = self.tool.known_characters()
        if chars:
            cm = m.addMenu("Character")
            follow = cm.addAction("Follow game log")
            follow.setCheckable(True)
            follow.setChecked(not self.settings.get("compare.character"))
            follow.triggered.connect(lambda: self.tool.set_character(""))
            for name in chars:
                a = cm.addAction(name.replace("&", "&&"))
                a.setCheckable(True)
                a.setChecked(bool(self.settings.get("compare.character")) and name == char)
                a.triggered.connect(lambda _=False, n=name: self.tool.set_character(n))
        m.addSeparator()
        m.addAction("Manage saved gear…", self.tool.open_page)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    # ----- content -----
    def _render(self):
        host = QWidget(objectName="Content")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(4)
        cands = self._candidates()
        self.against.blockSignals(True)
        keep = self.against.currentIndex()
        self.against.clear()
        for i, c in enumerate(cands):
            self.against.addItem(f"vs {self.item.slot[1]} {i + 1}: {c.name}")
        self.against.setCurrentIndex(keep if 0 <= keep < len(cands) else 0)
        self.against.setVisible(len(cands) > 1)
        self.against.blockSignals(False)
        self.equip_btn.setVisible(self.item is not None)

        if self.item is None:
            text, error = self.message
            self.title.setText("Item Compare")
            self.sub.setText(self.tool.character())
            lay.addWidget(_label(text or self.tool.usage_text(), "Error" if error else "Muted"))
        else:
            old = cands[self.against.currentIndex()] if cands else None
            self._show_comparison(lay, self.item, old)
        lay.addStretch(1)
        old_w = self.scroll.takeWidget()
        self.scroll.setWidget(host)
        if old_w is not None:
            old_w.deleteLater()

    def _show_comparison(self, lay: QVBoxLayout, item: ItemStats, old: ItemStats | None):
        _, slot_label, _ = item.slot
        self.title.setText(item.name)
        self.title.setToolTip(item.name)
        if old is None:
            self.sub.setText(f"{slot_label} · nothing saved as equipped")
            lay.addWidget(_label(
                f"No equipped {slot_label.lower()} is saved for {self.tool.character()}. Hover the "
                f"{slot_label.lower()} you wear and press {self.tool.equip_hotkey()}, or click "
                "Set as equipped if this is it. Until then, this is everything the item gives:", "Muted"))
        elif old.text == item.text:
            self.sub.setText(f"{slot_label} · this is your equipped item")
        else:
            self.sub.setText(f"{slot_label} · vs {old.name}")
        if old is not None and slot_for(old.item_class)[0] == "weapon" and old.item_class != item.item_class:
            lay.addWidget(_label(f"Different weapon type: {old.item_class} → {item.item_class}.", "Muted"))

        result: Comparison = compare(item, old)
        if result.dps:
            title = "DPS" if item.is_melee else "DPS (attack weapon)"
            lay.addWidget(_label(title.upper(), "Section"))
            self._grid(lay, result.dps, big_first=True)
        elif old is not None and old.dps() is not None:
            lay.addWidget(_label(f"Your equipped weapon does {old.dps()['Total']:.1f} DPS; "
                                 "this item has no attack damage.", "Muted"))
        if result.properties:
            lay.addWidget(_label("PROPERTIES", "Section"))
            self._grid(lay, result.properties)
        lay.addWidget(_label("MODIFIERS", "Section"))
        if not result.mods:
            lay.addWidget(_label("No modifier differences." if old is not None else "No modifiers.", "Muted"))
        for row in result.mods:
            line = QHBoxLayout()
            line.setSpacing(8)
            line.addWidget(_label(row.label, "Name", _color(row.delta)), 1)
            if old is not None:
                line.addWidget(_label(_arrow(row), "Values", wrap=False), 0, Qt.AlignTop)
            lay.addLayout(line)
        if result.unchanged:
            n = result.unchanged
            lay.addWidget(_label(f"{n} modifier{'s' if n != 1 else ''} the same on both items.", "Muted"))

    def _grid(self, lay: QVBoxLayout, rows: list[Row], big_first: bool = False):
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        for r, row in enumerate(rows):
            name = _label(row.label, "Name", wrap=False)
            values = _label(_arrow(row) if row.old else row.new, "Values", wrap=False)
            change = _label(row.change, "Name", _color(row.delta), wrap=False)
            if big_first and r == 0:
                name.setStyleSheet("color: #e6e9ee; font-size: 15px; font-weight: 700;")
                change.setStyleSheet(f"color: {_color(row.delta)}; font-size: 15px; font-weight: 700;")
            grid.addWidget(name, r, 0)
            grid.addWidget(values, r, 1, Qt.AlignRight)
            grid.addWidget(change, r, 2, Qt.AlignRight)
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
