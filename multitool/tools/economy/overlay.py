"""Price-check overlay: the item's mods with on/off switches and editable ranges, plus live listings."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from PySide6.QtCore import QLocale, QTimer, QUrl, Qt, Signal
from PySide6.QtGui import QActionGroup, QDesktopServices, QDoubleValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSizeGrip, QToolButton, QVBoxLayout,
                               QWidget)

from multitool.ui.overlay import DragHeader, OverlayWindow, clear_menu

from . import net, tradeapi, ui
from .currency_view import CurrencyView
from .query import Filter, Search, build_query
from .results import ago, fmt, listing_rows, price_summary
from .ui import clear_layout, repolish

if TYPE_CHECKING:
    from .tool import EconomyTool

SEARCH_DEBOUNCE_MS = 600      # wait for edits to settle before searching
NUM_EDIT_WIDTH = 46
NUM_LIMIT = 99999
DEFAULT_SIZE = (400, 640)     # first-run overlay size, placed near the top right of the screen
DEFAULT_OFFSET = (440, 80)    # from the screen's right / top edge
MIN_SIZE = (320, 260)
DEFAULT_OPACITY = 0.95
DEFAULT_RESULT_COUNT = 20
RESULT_COLUMNS = ("PRICE", "ILVL", "LISTED")


class _NumEdit(QLineEdit):
    """Optional number: empty = no limit. Arrow keys / wheel (when focused) step by 1.

    `committed` fires on Enter and on focus loss whenever the text changed, including when the field
    was cleared: QLineEdit's own editingFinished skips text the validator calls Intermediate, and an
    empty field is Intermediate."""
    committed = Signal()

    def __init__(self, placeholder: str):
        super().__init__()
        self.setPlaceholderText(placeholder)
        self.setFixedWidth(NUM_EDIT_WIDTH)
        self.setAlignment(Qt.AlignCenter)
        v = QDoubleValidator(-NUM_LIMIT, NUM_LIMIT, 2, self)
        v.setNotation(QDoubleValidator.StandardNotation)
        v.setLocale(QLocale.c())        # '.' decimals whatever the system locale; no group separators
        self.setValidator(v)
        self._committed_text = ""

    def number(self) -> float | None:
        try:
            return float(self.text().replace(",", "."))
        except ValueError:
            return None

    def set_number(self, v: float | None):
        self.setText(fmt(v))
        self._committed_text = self.text()

    def _commit(self):
        if self.text() != self._committed_text:
            self._committed_text = self.text()
            self.committed.emit()

    def _step(self, d: int):
        cur = self.number()
        self.setText(fmt((cur if cur is not None else 0) + d))
        self._commit()

    def wheelEvent(self, e):
        if self.hasFocus():
            self._step(1 if e.angleDelta().y() > 0 else -1)
            e.accept()
        else:
            e.ignore()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self._step(1 if e.key() == Qt.Key_Up else -1)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._commit()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self._commit()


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
        repolish(self)
        for c in self.findChildren(QLabel):
            repolish(c)

    def set_enabled_quietly(self, on: bool):
        """Switch the filter without emitting `changed` (for bulk changes that search once)."""
        self.check.blockSignals(True)
        self.check.setChecked(on)
        self.check.blockSignals(False)
        self.f.enabled = on
        self.refresh_style()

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


class EconomyOverlay(OverlayWindow):
    def __init__(self, tool: "EconomyTool"):
        # Accepts focus so the min/max fields can be typed in; the game keeps focus until you click one.
        super().__init__(tool.settings, "economy", "Price Check", min_size=MIN_SIZE,
                         default_geometry=("right", *DEFAULT_OFFSET, *DEFAULT_SIZE),
                         default_opacity=DEFAULT_OPACITY, style=ui.STYLE, accept_focus=True)
        self.tool = tool
        self.search: Search | None = None
        self.rows: list[QWidget] = []          # filter rows and notes in the Mods tab
        self._gen = 0                          # bumped whenever the shown search is superseded
        self._search_id = ""
        self._league_used = ""
        self._loading = False
        self._mods_shown = True
        self._collapsed = False
        self._current_item = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)
        root.addWidget(self._build_header())
        root.addWidget(self._build_tabs())
        root.addWidget(self._build_body(), 1)
        self.currency = CurrencyView()
        self.currency.setVisible(False)
        root.addWidget(self.currency, 1)
        root.addLayout(self._build_footer())

        self._debounce = QTimer(self, singleShot=True, interval=SEARCH_DEBOUNCE_MS)
        self._debounce.timeout.connect(self.run_search)
        self._retry = QTimer(self, singleShot=True)        # re-search once a rate-limit wait is over
        self._retry.timeout.connect(self.run_search)
        self.finish_setup()
        self._tab(0)
        self.show_message("Hover an item in game and press the price-check hotkey.")

    # ----- building -----
    def _build_header(self) -> QWidget:
        self.header = DragHeader(self)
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
        return self.header

    def _build_tabs(self) -> QWidget:
        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 0, 0, 0)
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
        return self.trade_head

    def _build_body(self) -> QWidget:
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
        self.body.addWidget(self.collapse)
        self.body.addLayout(self._build_search_bar())
        self._build_results()
        self.body.addStretch(1)
        self.scroll.setWidget(body)
        return self.scroll

    def _build_search_bar(self) -> QHBoxLayout:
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
        return bar

    def _build_results(self):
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

    def _build_footer(self) -> QHBoxLayout:
        foot = QHBoxLayout()
        self.footer = QLabel(objectName="Footer")
        self.footer.setWordWrap(True)
        foot.addWidget(self.footer, 1)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        return foot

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

    # ----- base tab -----
    def _base_changed(self, attr, value):
        if self.search and not self._loading:
            setattr(self.search.base, attr, value)
            self._schedule()

    def _ilvl_edited(self):
        if not self.search:
            return
        v = self.ilvl_edit.number()
        if v is None:                       # cleared: no item level limit
            self.search.base.ilvl = 0
            if self.use_ilvl.isChecked():
                self.use_ilvl.setChecked(False)   # triggers the search
            return
        self.search.base.ilvl = int(v)
        if not self.use_ilvl.isChecked():
            self.use_ilvl.setChecked(True)   # triggers the search
            return
        self._schedule()

    # ----- helpers -----
    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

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
        clear_menu(m)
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
        self.add_opacity_slider(m)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    # ----- content -----
    def is_current(self, gen: int) -> bool:
        """Whether a search started with `gen` is still the one on show (read from the worker thread)."""
        return gen == self._gen

    def show_message(self, text: str, error: bool = False):
        self.footer.setText("" if error else text)
        self.error.setText(text if error else "")

    def _mode(self, currency: bool):
        self.currency.setVisible(currency)
        self.trade_head.setVisible(not currency)
        self.scroll.setVisible(not currency)

    def _supersede(self, item):
        """Drop the shown search: results still in flight are ignored and pending searches cancelled."""
        self.search = None
        self._gen += 1
        self._debounce.stop()
        self._retry.stop()
        self._current_item = item

    def show_loading(self, title: str):
        """Shown while we check the currency exchange for an item."""
        self._supersede(None)
        self._mode(False)                  # drop the previous item's view while we look it up
        self._clear_mods()
        self.count_lbl.setText("")
        self.clear_results()
        self.title.setText(title)
        self.sub.setText(self.tool.league())
        self.show_message("Looking up price…")
        self.present()

    def show_currency(self, item, quote, icon: bytes | None):
        self._supersede(item)
        self.title.setText(item.title)
        self.sub.setText(f"Currency exchange · {self.tool.league()}")
        self.show_message("")
        self._mode(True)
        self.currency.show_quote(quote, self.tool.league(), item.stack, icon)
        self.present()

    def load_search(self, search: Search, note: str = ""):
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
        notes = [note] if note else []
        if not search.filters:
            notes.append("No searchable modifiers on this item.")
        if search.unmatched:
            notes.append("Not searchable: " + "; ".join(search.unmatched))
        for text in notes:
            label = QLabel(text, objectName="Sub")
            label.setWordWrap(True)
            self.mods_box.addWidget(label)
            self.rows.append(label)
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
                r.set_enabled_quietly(on)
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
        clear_layout(self.table)
        self.matched.setText("")
        self.summary.setText("")
        self._search_id = ""
        self.trade_btn.setEnabled(False)

    def _wait_for_rate_limit(self, threshold: float = net.MAX_PACE_SLEEP) -> bool:
        """If the trade site's limits don't allow a search for more than `threshold` seconds, say so
        and search again once they do. Shorter waits are handled by pacing in the worker."""
        wait = self.tool.search_wait()
        if wait <= threshold:
            return False
        secs = math.ceil(wait)
        self.footer.setText("")
        self.error.setText(f"Rate limited by the trade site: searching again in {secs}s")
        self._retry.start(secs * 1000)
        return True

    def run_search(self):
        if not self.search:
            return
        self._debounce.stop()
        self._retry.stop()
        self._gen += 1                     # any search still queued or running is now stale
        if self._wait_for_rate_limit():
            return
        q = build_query(self.search.base, self.search.filters, self.online.isChecked())
        self._league_used = self.tool.league()
        self.error.setText("")
        self.footer.setText("Searching…")
        count = int(self.settings.get("economy.result_count", DEFAULT_RESULT_COUNT))
        self.tool.search(self._gen, self._league_used, q, count)

    def on_result(self, gen: int, result: dict | None, error: str):
        if gen != self._gen:
            return
        self.clear_results()               # don't leave the previous search's listings beside new ones
        if error:
            if not (net.is_rate_limited(error) and self._wait_for_rate_limit(0)):
                self.show_message(error, error=True)
            return
        self.footer.setText("")
        self._search_id = result["id"]
        self.trade_btn.setEnabled(True)
        self.matched.setText(f"Matched: {result['total']}")
        rows = listing_rows(result["listings"])
        for col, name in enumerate(RESULT_COLUMNS):
            self.table.addWidget(QLabel(name, objectName="Th"), 0, col)
        for r, row in enumerate(rows, start=1):
            color = ui.AMBER if row.afk else ui.GREEN
            dot = "● " if row.online else ""
            p = QLabel(f'<span style="color:{color}">{dot}</span>{row.price_text}', objectName="Cell")
            p.setTextFormat(Qt.RichText)
            self.table.addWidget(p, r, 0)
            self.table.addWidget(QLabel(row.ilvl, objectName="Cell"), r, 1)
            self.table.addWidget(QLabel(ago(row.indexed), objectName="Cell"), r, 2)
        self.summary.setText(price_summary(rows))

    def _open_trade(self):
        if self._search_id:
            QDesktopServices.openUrl(QUrl(tradeapi.trade_url(self._league_used, self._search_id)))
