"""Price Check tool: hover an item, press the hotkey, see live PoE2 trade listings in an overlay."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QSlider, QVBoxLayout, QWidget)

from multitool.core import sendkeys
from multitool.tools.base import HotkeyAction, Tool

from . import tradeapi
from .ninja import Ninja, fetch_icon
from .itemparse import parse
from .overlay import EconomyOverlay
from .query import build_search, build_query  # noqa: F401  (build_query re-exported for tests)
from .tradedata import TradeData

MIN_PERCENTS = [100, 95, 90, 80, 70, 50]
RESULT_COUNTS = [10, 20, 30]


class _Signals(QObject):
    search_done = Signal(int, object, str)
    data_done = Signal(object, str)
    currency_done = Signal(int, object, object, object, str)   # gen, item, quote, icon, error


class _Job(QRunnable):
    closing = False           # set at shutdown: late results are dropped, not emitted

    def __init__(self, fn, on_done):
        super().__init__()
        self.fn, self.on_done = fn, on_done

    def run(self):
        try:
            result, error = self.fn(), ""
        except tradeapi.TradeError as e:
            result, error = None, str(e)
        except Exception as e:  # unexpected shape of a response
            result, error = None, f"Unexpected trade site response: {e}"
        if not _Job.closing:
            self.on_done(result, error)


EXCHANGE_CLASS_WORDS = ("currency", "socket", "rune", "core", "omen", "essence", "fragment", "bone", "gem",
                        "idol", "catalyst", "emotion", "verisium", "splinter", "breach")


def looks_like_currency(item) -> bool:
    """Candidates for the currency exchange: Currency rarity, or plain mod-less stackables."""
    if item.rarity == "Currency":
        return True
    if item.rarity in ("Normal", "") and not item.mods:
        return item.stack > 1 or any(w in item.item_class.lower() for w in EXCHANGE_CLASS_WORDS)
    return False


class EconomyTool(Tool):
    id = "economy"
    name = "Price Check"
    description = ("Hover an item in game and press the hotkey to price it against the live PoE2 trade "
                   "site. Switch mods on and off and change their ranges to refine the search.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.data = TradeData()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)          # one request at a time keeps us inside the rate limits
        self.signals = _Signals()
        self.signals.search_done.connect(self._on_search_done)
        self.signals.data_done.connect(self._on_data_done)
        self.signals.currency_done.connect(self._on_currency_done)
        self.ninja = Ninja()
        self._price_gen = 0
        self.overlay = EconomyOverlay(self)
        self._pending_text = ""
        self._downloading = False
        self._seq = 0
        self._polls = 0
        self._page: QWidget | None = None
        self._shut_down = False
        self.settings.changed.connect(self._on_setting)
        if not self.data.ready or self.data.stale:
            QTimer.singleShot(1500, self.refresh_data)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("economy_check", "Price check hovered item", self._hotkey_check),
                HotkeyAction("economy_toggle", "Show / hide price overlay", self.overlay.toggle_visible)]

    def open_page(self):
        win = self.ctx.window
        win.nav.setCurrentRow(self.ctx.tools.index(self))
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        _Job.closing = True       # a request still running drops its result instead of emitting
        self.pool.clear()
        self.pool.waitForDone(2000)

    def _on_setting(self, key: str):
        if key == "economy.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key == "economy.league":
            self._sync_league_combo()
            self.overlay.league_changed()
        elif key == "hotkeys.economy_check" and self._page is not None:
            self._update_hint()

    # ----- leagues -----
    def leagues(self) -> list[str]:
        names = list(self.data.leagues) or list(tradeapi.FALLBACK_LEAGUES)
        chosen = self.settings.get("economy.league")
        if chosen and chosen not in names:
            names.insert(0, chosen)
        return names

    def league(self) -> str:
        return self.settings.get("economy.league") or self.data.default_league()

    def set_league(self, name: str):
        self.settings.set("economy.league", name)

    # ----- reading the hovered item -----
    def _hotkey_check(self):
        QTimer.singleShot(30, self.check_item)   # leave the native hotkey handler first

    def check_item(self):
        if not sendkeys.game_is_foreground():
            self.overlay.toggle_visible()         # not in game: just show/hide the last result
            return
        sendkeys.release_modifiers()
        self._seq = sendkeys.clipboard_sequence()
        self._polls = 0
        if not sendkeys.ctrl_alt_chord("C"):
            self.overlay.present()
            self.overlay.show_message("Couldn't send keys to the game.", error=True)
            return
        QTimer.singleShot(40, self._poll_clipboard)

    def _poll_clipboard(self):
        if sendkeys.clipboard_sequence() != self._seq:
            self.handle_text(QGuiApplication.clipboard().text())
        elif self._polls < 20:
            self._polls += 1
            QTimer.singleShot(40, self._poll_clipboard)
        else:
            self.overlay.present()
            self.overlay.show_message("No item copied. Hover an item in game and try again.", error=True)

    def handle_text(self, text: str):
        if not self.data.ready:
            self._pending_text = text
            self.overlay.present()
            self.overlay.show_message("Downloading trade data (first run)…")
            self.refresh_data()
            return
        item = parse(text, self.data.find_base)
        if item is None:
            self.overlay.present()
            self.overlay.show_message("That doesn't look like a Path of Exile item.", error=True)
            return
        self.price_item(item)

    def price_item(self, item):
        """Currency-like items go to the currency exchange first; everything else to the trade search."""
        self._price_gen += 1
        if looks_like_currency(item):
            self.overlay.show_loading(item.title)
            self._lookup_currency(self._price_gen, item)
        else:
            self._trade_search(item)

    def _trade_search(self, item):
        pct = int(self.settings.get("economy.min_percent", 90))
        self.overlay.load_search(build_search(item, self.data, pct))

    # ----- network jobs -----
    def search(self, gen: int, league: str, query: dict, count: int):
        def work():
            res = tradeapi.search(league, query)
            ids = res.get("result", [])[:count]
            listings = tradeapi.fetch_listings(res["id"], ids) if ids else []
            return {"id": res["id"], "total": res.get("total", len(ids)), "listings": listings}

        self.pool.start(_Job(work, lambda r, e: self.signals.search_done.emit(gen, r, e)))

    def _on_search_done(self, gen: int, result, error: str):
        self.overlay.on_result(gen, result, error)

    def _lookup_currency(self, gen: int, item):
        league = self.league()

        def work():
            quote = self.ninja.lookup(league, item.name or item.base, item.item_class)
            return quote, (fetch_icon(quote.image_url) if quote else None)

        def done(res, err):
            quote, icon = res if res else (None, None)
            self.signals.currency_done.emit(gen, item, quote, icon, err)

        self.pool.start(_Job(work, done))

    def _on_currency_done(self, gen: int, item, quote, icon, error: str):
        if gen != self._price_gen:
            return                                # a newer item was checked meanwhile
        if quote is not None:
            self.overlay.show_currency(item, quote, icon)
        elif error and self.data.ready and not item.mods and item.rarity == "Currency":
            self.overlay.show_message(error, error=True)
        else:
            self._trade_search(item)              # not on the exchange: it trades on the market

    def refresh_data(self):
        if self._downloading:
            return
        self._downloading = True
        if self._page is not None:
            self.status.setText("Downloading league list and item data…")
            self.refresh_btn.setEnabled(False)
        self.pool.start(_Job(self.data.download, lambda r, e: self.signals.data_done.emit(r, e)))

    def _on_data_done(self, payload, error: str):
        self._downloading = False
        old_league = self.league()
        if payload is not None:
            self.data.apply_download(payload)
        if self._page is not None:
            self.refresh_btn.setEnabled(True)
            self._fill_leagues()
            self.status.setText(f"Trade data update failed: {error}" if error else
                                f"Trade data ready ({len(self.data.leagues)} leagues).")
        if self._pending_text:
            text, self._pending_text = self._pending_text, ""
            if payload is not None:
                self.handle_text(text)        # searches in the (possibly new) league already
            else:
                self.overlay.show_message(error, error=True)
        elif self.league() != old_league:
            # Only re-run the shown search when the default league actually changed: every
            # extra request counts against the trade site's rate limit.
            self.overlay.league_changed()

    # ----- main window page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        desc = QLabel(self.description)
        desc.setWordWrap(True)
        lay.addWidget(desc)

        box = QGroupBox("League")
        form = QFormLayout(box)
        row = QHBoxLayout()
        self.league_combo = QComboBox()
        self.league_combo.setMinimumWidth(220)
        self.league_combo.activated.connect(
            lambda _i: self.set_league(self.league_combo.currentData()))
        self.refresh_btn = QPushButton("Refresh leagues && trade data")
        self.refresh_btn.clicked.connect(self.refresh_data)
        row.addWidget(self.league_combo)
        row.addWidget(self.refresh_btn)
        row.addStretch(1)
        form.addRow("Playing in", row)
        note = QLabel("Every price check searches this league. The list comes from the official trade "
                      "site, so new leagues show up after a refresh.")
        note.setWordWrap(True)
        note.setStyleSheet("color:gray;")
        form.addRow("", note)
        self.status = QLabel()
        self.status.setWordWrap(True)
        form.addRow("", self.status)
        lay.addWidget(box)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        self._page = w
        self._fill_leagues()
        self._update_hint()
        return w

    def _fill_leagues(self):
        if self._page is None:
            return
        self.league_combo.blockSignals(True)
        self.league_combo.clear()
        for name in self.leagues():
            self.league_combo.addItem(name, name)
        self.league_combo.blockSignals(False)
        self._sync_league_combo()

    def _sync_league_combo(self):
        if self._page is None:
            return
        i = self.league_combo.findData(self.league())
        if i >= 0:
            self.league_combo.setCurrentIndex(i)

    def _update_hint(self):
        hk = self.settings.get("hotkeys.economy_check") or "(no hotkey set)"
        self.hint.setText(
            f"<b>How to use:</b> hover an item in game and press <b>{hk}</b>. MultiTool copies the item "
            "(Ctrl+Alt+C), looks up its mods on the trade site and shows the listings.<br>"
            "Tick or untick a mod to include it in the search, and edit its min/max (arrow keys or the "
            "mouse wheel step by 1). Click a field to type; click back into the game afterwards. "
            "<b>Trade ↗</b> opens the same search in your browser.")

    def settings_widget(self) -> QWidget | None:
        box = QGroupBox("Price check")
        form = QFormLayout(box)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(30, 100)
        slider.setValue(int(float(self.settings.get("economy.opacity", 0.95)) * 100))
        slider.valueChanged.connect(lambda v: self.settings.set("economy.opacity", v / 100))
        form.addRow("Overlay opacity", slider)
        pct = QComboBox()
        for p in MIN_PERCENTS:
            pct.addItem("exact roll" if p == 100 else f"{p}% of the roll", p)
        pct.setCurrentIndex(max(0, pct.findData(int(self.settings.get("economy.min_percent", 90)))))
        pct.currentIndexChanged.connect(lambda: self.settings.set("economy.min_percent", pct.currentData()))
        form.addRow("Default minimum", pct)
        count = QComboBox()
        for n in RESULT_COUNTS:
            count.addItem(f"{n} listings", n)
        count.setCurrentIndex(max(0, count.findData(int(self.settings.get("economy.result_count", 20)))))
        count.currentIndexChanged.connect(lambda: self.settings.set("economy.result_count", count.currentData()))
        form.addRow("Show", count)
        return box
