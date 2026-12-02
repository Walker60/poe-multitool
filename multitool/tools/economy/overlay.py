"""Price-check overlay: the item's mods with on/off switches and editable ranges, plus live listings."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QActionGroup, QDesktopServices, QDoubleValidator, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSizeGrip, QToolButton, QVBoxLayout,
                               QWidget)

from . import tradeapi
from .currency_view import CurrencyView
from .query import Filter, Search, build_query

if TYPE_CHECKING:
    from .tool import EconomyTool

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel, QCheckBox { color: #d9dde3; }
#Title { font-size: 15px; font-weight: 600; color: #f2d27a; }
#Sub, #Footer { color: #8a8f98; font-size: 11px; }
#Row { background: #1a1d22; border: 1px solid #2c3139; border-radius: 5px; }
#Row[on="true"] { border: 1px solid #5a4f2a; background: #1f1d17; }
#RowText { color: #e6e9ee; }
#Row[on="false"] #RowText { color: #8a8f98; }
#Badge { color: #8a8f98; font-size: 9px; font-weight: 700; }
#Tier { color: #0f1114; background: #f2d27a; border-radius: 3px; font-size: 9px; font-weight: 700; padding: 0 3px; }
#Pseudo { color: #7fb4ff; font-size: 9px; font-weight: 700; }
QLineEdit { background: #101215; color: #e6e9ee; border: 1px solid #343a43; border-radius: 3px; padding: 1px 3px; }
QLineEdit:focus { border: 1px solid #f2d27a; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #4a515c; border-radius: 3px; background: #101215; }
QCheckBox::indicator:checked { background: #f2d27a; border: 1px solid #f2d27a; }
QToolButton, QPushButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover, QPushButton:hover { background: #2c3139; border-radius: 4px; }
#Tab { border-bottom: 2px solid transparent; font-weight: 600; }
#Tab:checked { color: #f2d27a; border-bottom: 2px solid #f2d27a; }
#Trade { background: #2a2f37; border: 1px solid #4a515c; border-radius: 4px; color: #f2d27a; font-weight: 600; padding: 3px 10px; }
#Trade:hover { background: #343a43; }
#Trade:disabled { color: #5d626b; }
#CName { font-size: 15px; font-weight: 600; color: #f2d27a; }
#CMain { font-size: 14px; font-weight: 600; color: #e6e9ee; }
#Th { color: #8a8f98; font-size: 10px; font-weight: 700; }
#Cell { color: #e6e9ee; }
#Matched { color: #d9dde3; font-weight: 600; }
#Summary { color: #f2d27a; }
#Err { color: #e08a8a; }
QComboBox { background: #101215; color: #e6e9ee; border: 1px solid #343a43; border-radius: 3px; padding: 1px 4px; }
QComboBox QAbstractItemView { background: #1c1f24; color: #d9dde3; selection-background-color: #2c3139; }
QScrollArea, #Body { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
"""

CURRENCY = {"exalted": "Exalted", "chaos": "Chaos", "divine": "Divine", "alch": "Alchemy",
            "vaal": "Vaal", "annul": "Annulment", "mirror": "Mirror", "regal": "Regal",
            "aug": "Augmentation", "transmute": "Transmutation", "chance": "Chance",
            "gcp": "Gemcutter's", "fusing": "Fusing", "jeweller": "Jeweller's", "scour": "Scouring",
            "wisdom": "Wisdom"}


def fmt(v: float | None) -> str:
    return "" if v is None else f"{v:g}"


def _repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)


def ago(iso: str) -> str:
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return ""
    s = max(0, int((datetime.now(timezone.utc) - t).total_seconds()))
    for unit, size in (("day", 86400), ("hour", 3600), ("min", 60)):
        if s >= size:
            n = s // size
            return f"{n} {unit}{'s' if n != 1 and unit != 'min' else ''} ago"
    return "just now"


class _NumEdit(QLineEdit):
    """Optional number: empty = no limit. Arrow keys / wheel (when focused) step by 1."""
    committed = Signal()

    def __init__(self, placeholder: str):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setFixedWidth(46)
        self.setAlignment(Qt.AlignCenter)
        self.setValidator(QDoubleValidator(-99999, 99999, 2, self))
        self.editingFinished.connect(self.committed)

    def number(self) -> float | None:
        try:
            return float(self.text().replace(",", "."))
        except ValueError:
            return None

    def set_number(self, v: float | None):
        self.setText(fmt(v))

    def _step(self, d: int):
        cur = self.number()
        self.set_number((cur if cur is not None else 0) + d)
        self.committed.emit()

    def wheelEvent(self, e):
        if self.hasFocus():
            self._step(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            e.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self._step(1 if e.key() == Qt.Key_Up else -1)
        else:
            super().keyPressEvent(e)


class _FilterRow(QFrame):
    changed = Signal()

    def __init__(self, f: Filter):
        super().__init__(objectName="Row")
        self.f = f
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.setSpacing(6)
        self.check = QCheckBox()
        self.check.setChecked(f.enabled)
        self.check.setFocusPolicy(Qt.NoFocus)
        self.check.toggled.connect(self._toggled)
        lay.addWidget(self.check, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        text = QLabel(f.label, objectName="RowText")
        text.setWordWrap(True)
        col.addWidget(text)
        badges = QHBoxLayout()
        badges.setSpacing(5)
        badges.addWidget(QLabel(f.kind.upper(), objectName="Pseudo" if f.kind == "pseudo" else "Badge"))
        if f.tier:
            badges.addWidget(QLabel(f"TIER {f.tier}", objectName="Tier"))
        badges.addStretch(1)
        col.addLayout(badges)
        lay.addLayout(col, 1)
        self.min = _NumEdit("min")
        self.max = _NumEdit("max")
        self.min.set_number(f.min)
        self.max.set_number(f.max)
        self.min.committed.connect(self._edited)
        self.max.committed.connect(self._edited)
        lay.addWidget(self.min, 0, Qt.AlignTop)
        lay.addWidget(self.max, 0, Qt.AlignTop)
        self.refresh_style()

    def refresh_style(self):
        self.setProperty("on", self.f.enabled)
        _repolish(self)
        for c in self.findChildren(QLabel):
            _repolish(c)

    def _toggled(self, on: bool):
        self.f.enabled = on
        self.refresh_style()
        self.changed.emit()

    def _edited(self):
        lo, hi = self.min.number(), self.max.number()
        if (lo, hi) != (self.f.min, self.f.max):
            self.f.min, self.f.max = lo, hi
            if not self.f.enabled:
                self.check.setChecked(True)   # emits changed through _toggled
                return
            self.changed.emit()


class _DragHeader(QWidget):
    def __init__(self, overlay: "EconomyOverlay"):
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


class EconomyOverlay(QWidget):
    def __init__(self, tool: "EconomyTool"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)   # the game keeps focus until you click a field
        self.setWindowTitle("Price Check")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(320, 260)
        self.locked = bool(self.settings.get("economy.locked"))
        self.search: Search | None = None
        self.rows: list[QWidget] = []          # filter rows and notes in the Mods tab
        self._gen = 0
        self._search_id = ""
        self._league_used = ""
        self._loading = False
        self._mods_shown = True
        self._current_item = None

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
        self.title = QLabel("Price check", objectName="Title")
        self.sub = QLabel(objectName="Sub")
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn = self._btn("☰", "Options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        close = self._btn("✕", "Hide (the hotkey shows it again)", self.hide)
        for b in (self.menu_btn, self.lock_btn, close):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self.tab_mods = QPushButton("Mods", objectName="Tab")
        self.tab_base = QPushButton("Base item", objectName="Tab")
        for i, b in enumerate((self.tab_mods, self.tab_base)):
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, i=i: self._tab(i))
            tabs.addWidget(b)
        tabs.addStretch(1)
        self.count_lbl = QLabel(objectName="Sub")
        tabs.addWidget(self.count_lbl)
        self.all_btn = self._btn("All", "Turn every mod on", lambda: self._set_all(True))
        self.none_btn = self._btn("None", "Turn every mod off", lambda: self._set_all(False))
        tabs.addWidget(self.all_btn)
        tabs.addWidget(self.none_btn)
        self.trade_head = QWidget()
        self.trade_head.setLayout(tabs)
        tabs.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.trade_head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget(objectName="Body")
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 4, 0)
        self.body.setSpacing(5)
        self.mods_box = QVBoxLayout()
        self.mods_box.setSpacing(4)
        self.base_host = QWidget()
        self._build_base_tab()
        self.body.addLayout(self.mods_box)
        self.body.addWidget(self.base_host)

        self.collapse = QPushButton("Collapse ⌃")
        self.collapse.setFocusPolicy(Qt.NoFocus)
        self.collapse.clicked.connect(self._toggle_collapse)
        self._collapsed = False
        self.body.addWidget(self.collapse)

        bar = QHBoxLayout()
        self.online = QCheckBox("Online")
        self.online.setFocusPolicy(Qt.NoFocus)
        self.online.setChecked(bool(self.settings.get("economy.online_only", True)))
        self.online.toggled.connect(self._online_toggled)
        self.matched = QLabel("", objectName="Matched")
        self.trade_btn = QPushButton("Trade ↗", objectName="Trade")
        self.trade_btn.setFocusPolicy(Qt.NoFocus)
        self.trade_btn.clicked.connect(self._open_trade)
        self.trade_btn.setEnabled(False)
        bar.addWidget(self.matched, 1)
        bar.addWidget(self.online)
        bar.addWidget(self.trade_btn)
        self.body.addLayout(bar)
        self.summary = QLabel(objectName="Summary")
        self.summary.setWordWrap(True)
        self.error = QLabel(objectName="Err")
        self.error.setWordWrap(True)
        self.body.addWidget(self.summary)
        self.body.addWidget(self.error)
        self.table = QGridLayout()
        self.table.setHorizontalSpacing(10)
        self.table.setVerticalSpacing(2)
        self.table.setColumnStretch(0, 1)
        self.body.addLayout(self.table)
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        self.currency = CurrencyView()
        self.currency.setVisible(False)
        root.addWidget(self.currency, 1)

        foot = QHBoxLayout()
        self.footer = QLabel(objectName="Footer")
        self.footer.setWordWrap(True)
        foot.addWidget(self.footer, 1)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self._debounce = QTimer(self, singleShot=True, interval=600)
        self._debounce.timeout.connect(self.run_search)
        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_geometry)
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("economy.opacity", 0.95)))
        self._apply_lock()
        self._tab(0)
        self.show_message("Hover an item in game and press the price-check hotkey.")

    # ----- base tab -----
    def _build_base_tab(self):
        lay = QVBoxLayout(self.base_host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.use_base = QCheckBox()
        self.use_base.setFocusPolicy(Qt.NoFocus)
        self.use_base.toggled.connect(lambda c: self._base_changed("use_base", c))
        self.use_ilvl = QCheckBox("Item level at least")
        self.use_ilvl.setFocusPolicy(Qt.NoFocus)
        self.use_ilvl.toggled.connect(lambda c: self._base_changed("use_ilvl", c))
        self.ilvl_edit = _NumEdit("ilvl")
        self.ilvl_edit.committed.connect(self._ilvl_edited)
        self.corrupted = QComboBox()
        self.corrupted.setFocusPolicy(Qt.NoFocus)
        for text, key in (("Any", "any"), ("Not corrupted", "no"), ("Corrupted", "yes")):
            self.corrupted.addItem(text, key)
        self.corrupted.currentIndexChanged.connect(
            lambda: self._base_changed("corrupted", self.corrupted.currentData()))
        lay.addWidget(self.use_base)
        r2 = QHBoxLayout()
        r2.addWidget(self.use_ilvl, 1)
        r2.addWidget(self.ilvl_edit)
        lay.addLayout(r2)
        r3 = QHBoxLayout()
        r3.addWidget(QLabel("Corrupted"), 1)
        r3.addWidget(self.corrupted)
        lay.addLayout(r3)

    def _base_changed(self, attr, value):
        if self.search and not self._loading:
            setattr(self.search.base, attr, value)
            self._schedule()

    def _ilvl_edited(self):
        v = self.ilvl_edit.number()
        if self.search and v is not None:
            self.search.base.ilvl = int(v)
            if not self.use_ilvl.isChecked():
                self.use_ilvl.setChecked(True)   # triggers the search
                return
            self._schedule()

    # ----- helpers -----
    def _btn(self, text, tip, slot=None) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        if slot:
            b.clicked.connect(slot)
        return b

    def _restore_geometry(self):
        geo = self.settings.get("economy.geometry")
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.setGeometry(screen.right() - 440, screen.top() + 80, 400, 640)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("economy.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set("economy.locked", self.locked)
        self._apply_lock()

    def _apply_lock(self):
        self.lock_btn.setText("🔒" if self.locked else "🔓")
        self.grip.setVisible(not self.locked)
        self.header.setCursor(Qt.ArrowCursor if self.locked else Qt.SizeAllCursor)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.present()

    def present(self):
        if not self.isVisible():
            self.show()
        self.raise_()

    def set_opacity(self, v: float):
        self.setWindowOpacity(v)

    def _tab(self, i: int):
        self.tab_mods.setChecked(i == 0)
        self.tab_base.setChecked(i == 1)
        self.base_host.setVisible(i == 1)
        for w in (self.all_btn, self.none_btn, self.count_lbl):
            w.setVisible(i == 0)
        self._mods_shown = i == 0 and not self._collapsed
        for r in self.rows:
            r.setVisible(self._mods_shown)

    def _toggle_collapse(self):
        self._collapsed = not self._collapsed
        self.collapse.setText("Expand ⌄" if self._collapsed else "Collapse ⌃")
        self._tab(1 if self.tab_base.isChecked() else 0)

    # ----- menu -----
    def _build_menu(self):
        m = self.menu
        m.clear()
        lg = m.addMenu("League")
        group = QActionGroup(lg)
        for name in self.tool.leagues():
            a = lg.addAction(name)
            a.setCheckable(True)
            a.setChecked(name == self.tool.league())
            a.triggered.connect(lambda _=False, n=name: self.tool.set_league(n))
            group.addAction(a)
        m.addAction("Search again", self.run_search)
        m.addSeparator()
        m.addAction("Open MultiTool page", self.tool.open_page)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    # ----- content -----
    def show_message(self, text: str, error: bool = False):
        self.footer.setText("" if error else text)
        self.error.setText(text if error else "")

    def _mode(self, currency: bool):
        self.currency.setVisible(currency)
        self.trade_head.setVisible(not currency)
        self.scroll.setVisible(not currency)

    def show_loading(self, title: str):
        """Shown while we check the currency exchange for an item."""
        self.search = None
        self._gen += 1                     # drop any trade results still in flight
        self._debounce.stop()
        self._current_item = None
        self._mode(False)                  # drop the previous item's view while we look it up
        self._clear_mods()
        self.count_lbl.setText("")
        self.clear_results()
        self.title.setText(title)
        self.sub.setText(self.tool.league())
        self.show_message("Looking up price…")
        self.present()

    def show_currency(self, item, quote, icon: bytes | None):
        self.search = None
        self._gen += 1
        self._debounce.stop()
        self._current_item = item
        self.title.setText(item.title)
        self.sub.setText(f"Currency exchange · {self.tool.league()}")
        self.show_message("")
        self._mode(True)
        self.currency.show_quote(quote, self.tool.league(), item.stack, icon)
        self.present()

    def load_search(self, search: Search):
        self._mode(False)
        self.search = search
        self.title.setText(search.item.title)
        self._update_sub()
        self._loading = True
        self._clear_mods()
        for f in search.filters:
            row = _FilterRow(f)
            row.changed.connect(self._filters_changed)
            self.mods_box.addWidget(row)
            self.rows.append(row)
        notes = []
        if not search.filters:
            notes.append("No searchable modifiers on this item.")
        if search.unmatched:
            notes.append("Not searchable: " + "; ".join(search.unmatched))
        for text in notes:
            note = QLabel(text, objectName="Sub")
            note.setWordWrap(True)
            self.mods_box.addWidget(note)
            self.rows.append(note)
        b = search.base
        self.use_base.setText(f"Search by {'unique name and base' if b.name else 'base type'}: {b.base}")
        self.use_base.setChecked(b.use_base)
        self.use_ilvl.setChecked(b.use_ilvl)
        self.ilvl_edit.set_number(b.ilvl or None)
        self.corrupted.setCurrentIndex(self.corrupted.findData(b.corrupted))
        self._loading = False
        self._tab(1 if self.tab_base.isChecked() else 0)
        self._update_count()
        self.clear_results()
        self.present()
        self.run_search()

    def _clear_mods(self):
        for r in self.rows:
            r.setParent(None)
            r.deleteLater()
        self.rows = []

    def _update_sub(self):
        if not self.search:
            return
        item = self.search.item
        bits = [item.base if item.base != item.title else "", f"iLvl {item.ilvl}" if item.ilvl else "",
                self.tool.league()]
        self.sub.setText(" · ".join(b for b in bits if b))

    def _filters_changed(self):
        self._update_count()
        self._schedule()

    def _set_all(self, on: bool):
        for r in self.rows:
            if isinstance(r, _FilterRow):
                r.check.blockSignals(True)
                r.check.setChecked(on)
                r.check.blockSignals(False)
                r.f.enabled = on
                r.refresh_style()
        self._update_count()
        self._schedule()

    def _update_count(self):
        if self.search:
            fs = self.search.filters
            self.count_lbl.setText(f"{sum(f.enabled for f in fs)} of {len(fs)}")

    def _online_toggled(self, on: bool):
        self.settings.set("economy.online_only", on)
        self._schedule()

    def _schedule(self):
        if self.search:
            self._debounce.start()

    def league_changed(self):
        self._update_sub()
        if self.search:
            self.run_search()
        elif not self.currency.isHidden() and self._current_item is not None:
            self.tool.price_item(self._current_item)

    # ----- searching -----
    def clear_results(self):
        while self.table.count():
            it = self.table.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.matched.setText("")
        self.summary.setText("")
        self._search_id = ""
        self.trade_btn.setEnabled(False)

    def run_search(self):
        if not self.search:
            return
        self._debounce.stop()
        self._gen += 1
        q = build_query(self.search.base, self.search.filters, self.online.isChecked())
        self._league_used = self.tool.league()
        self.error.setText("")
        self.footer.setText("Searching…")
        self.tool.search(self._gen, self._league_used, q, int(self.settings.get("economy.result_count", 20)))

    def on_result(self, gen: int, result: dict | None, error: str):
        if gen != self._gen:
            return
        if error:
            self.clear_results()           # don't leave the previous search's listings beside it
            self.show_message(error, error=True)
            return
        self.footer.setText("")
        self.clear_results()
        self._search_id = result["id"]
        self.trade_btn.setEnabled(True)
        self.matched.setText(f"Matched: {result['total']}")
        listings = result["listings"]
        for col, name in enumerate(("PRICE", "ILVL", "LISTED")):
            self.table.addWidget(QLabel(name, objectName="Th"), 0, col)
        prices = []
        for r, l in enumerate(listings, start=1):
            listing = l.get("listing") or {}
            price = listing.get("price") or {}
            amount, cur = price.get("amount"), price.get("currency", "")
            status = (listing.get("account") or {}).get("online")
            dot = "● " if status else ""
            color = "#e0b04a" if status and status.get("status") == "afk" else "#6bd48a"
            ptxt = f"{fmt(amount)} {CURRENCY.get(cur, cur)}" if amount is not None else "—"
            if amount is not None:
                prices.append((cur, amount))
            p = QLabel(f'<span style="color:{color}">{dot}</span>{ptxt}', objectName="Cell")
            p.setTextFormat(Qt.RichText)
            self.table.addWidget(p, r, 0)
            self.table.addWidget(QLabel(str((l.get("item") or {}).get("ilvl", "")), objectName="Cell"), r, 1)
            self.table.addWidget(QLabel(ago(listing.get("indexed", "")), objectName="Cell"), r, 2)
        if not listings:
            self.summary.setText("No listings match. Try turning off a mod or lowering a minimum.")
        elif prices:
            cur = max({c for c, _ in prices}, key=lambda c: sum(1 for x, _ in prices if x == c))
            vals = [a for c, a in prices if c == cur]
            name = CURRENCY.get(cur, cur)
            self.summary.setText(f"Median {fmt(round(median(vals), 2))} {name} · lowest {fmt(min(vals))} "
                                 f"({len(vals)} of {len(listings)} priced in {name})")

    def _open_trade(self):
        if self._search_id:
            QDesktopServices.openUrl(QUrl(tradeapi.trade_url(self._league_used, self._search_id)))
