"""Price Check tool: hover an item, press the hotkey, see live PoE2 trade listings in an overlay."""
from __future__ import annotations

import queue
import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton,
                               QVBoxLayout, QWidget)

from multitool.core import sendkeys
from multitool.core.itemcopy import ItemCopier
from multitool.tools.base import HotkeyAction, Tool

from . import tradeapi
from .itemparse import parse
from .net import Cancelled, TradeError
from .ninja import Ninja, fetch_icon
from .overlay import EconomyOverlay
from .query import build_search
from .tradedata import TradeData

MIN_PERCENTS = [100, 95, 90, 80, 70, 50]
RESULT_COUNTS = [10, 20, 30]
DEFAULT_MIN_PERCENT = 90
DEFAULT_RESULT_COUNT = 20
DEFAULT_OPACITY = 0.95
START_REFRESH_MS = 1500         # refresh leagues and trade data this long after start
HOTKEY_DELAY_MS = 30            # leave the native hotkey handler before copying the item


class _Signals(QObject):
    search_done = Signal(int, object, str)
    data_done = Signal(object, str)
    currency_done = Signal(int, object, object, object, str)   # gen, item, quote, icon, error


class _Worker:
    """Runs blocking jobs one at a time, in order, on a daemon thread.

    One request at a time keeps us inside the trade site's rate limits, and a daemon thread never holds
    up exit even when a request is stuck waiting for its timeout. Jobs raise net.Cancelled when they
    were superseded before sending anything; those finish silently."""

    def __init__(self):
        self._jobs: queue.Queue = queue.Queue()
        self.closing = False
        threading.Thread(target=self._loop, name="economy-net", daemon=True).start()

    def start(self, fn, on_done):
        if not self.closing:
            self._jobs.put((fn, on_done))

    def close(self):
        self.closing = True       # a request still running drops its result instead of emitting
        self._jobs.put(None)

    def _loop(self):
        while True:
            job = self._jobs.get()
            if job is None or self.closing:
                return
            fn, on_done = job
            try:
                result, error = fn(), ""
            except Cancelled:
                continue
            except TradeError as e:
                result, error = None, str(e)
            except Exception as e:  # unexpected shape of a response
                result, error = None, f"Unexpected trade site response: {e}"
            if not self.closing:
                on_done(result, error)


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
        self.worker = _Worker()
        self.signals = _Signals()
        self.signals.search_done.connect(self._on_search_done)
        self.signals.data_done.connect(self._on_data_done)
        self.signals.currency_done.connect(self._on_currency_done)
        self.ninja = Ninja()
        self._price_gen = 0
        self._currency_league = ""                 # the league of the running currency lookup
        self.overlay = EconomyOverlay(self)
        self._pending_text = ""
        self._downloading = False
        self.copier = ItemCopier(ctx.hotkeys)
        self._page: QWidget | None = None
        self._header: QWidget | None = None
        self._status_text = ""
        self._shut_down = False
        self.settings.changed.connect(self._on_setting)
        # Always refresh leagues and trade data on start; the cache covers the gap until it lands.
        QTimer.singleShot(START_REFRESH_MS, self.refresh_data)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("economy_check", "Price check hovered item", self._hotkey_check),
                HotkeyAction("economy_toggle", "Show / hide price overlay", self.overlay.toggle_visible)]

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        self.worker.close()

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
        QTimer.singleShot(HOTKEY_DELAY_MS, self.check_item)

    def check_item(self):
        if not sendkeys.game_is_foreground():
            self.overlay.toggle_visible()         # not in game: just show/hide the last result
            return
        self.copier.copy(self.handle_text, self._copy_failed)

    def _copy_failed(self, message: str):
        self.overlay.present()
        self.overlay.show_message(message, error=True)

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

    def _trade_search(self, item, note: str = ""):
        pct = int(self.settings.get("economy.min_percent", DEFAULT_MIN_PERCENT))
        self.overlay.load_search(build_search(item, self.data, pct), note)

    # ----- network jobs -----
    def search_wait(self) -> float:
        """Seconds until the trade site's rate limits allow another search."""
        return tradeapi.search_wait()

    def search(self, gen: int, league: str, query: dict, count: int):
        def stale():                  # checked before each request: a newer search makes this one moot
            return not self.overlay.is_current(gen)

        def work():
            res = tradeapi.search(league, query, stale)
            ids = res.get("result", [])[:count]
            listings = tradeapi.fetch_listings(res["id"], ids, stale) if ids else []
            return {"id": res["id"], "total": res.get("total", len(ids)), "listings": listings}

        self.worker.start(work, lambda r, e: self.signals.search_done.emit(gen, r, e))

    def _on_search_done(self, gen: int, result, error: str):
        self.overlay.on_result(gen, result, error)

    def _lookup_currency(self, gen: int, item):
        league = self._currency_league = self.league()

        def work():
            quote = self.ninja.lookup(league, item.name or item.base, item.item_class,
                                      lambda: gen != self._price_gen)
            return quote, (fetch_icon(quote.image_url) if quote else None)

        def done(res, err):
            quote, icon = res if res else (None, None)
            self.signals.currency_done.emit(gen, item, quote, icon, err)

        self.worker.start(work, done)

    def _on_currency_done(self, gen: int, item, quote, icon, error: str):
        if gen != self._price_gen:
            return                                # a newer item was checked meanwhile
        if self._currency_league != self.league():
            self.price_item(item)                 # the league changed while we looked: look again
            return
        if quote is not None:
            self.overlay.show_currency(item, quote, icon)
        elif error and self.data.ready and not item.mods and item.rarity == "Currency":
            self.overlay.show_message(error, error=True)
        else:
            # Not on the exchange (or poe.ninja is unreachable): it trades on the market.
            self._trade_search(item, f"poe.ninja: {error}. Showing trade listings instead." if error else "")

    def refresh_data(self):
        if self._downloading:
            return
        self._downloading = True
        self._set_status("Downloading league list and item data…")
        if self._header is not None:
            self.refresh_btn.setEnabled(False)
        self.worker.start(self.data.download, lambda r, e: self.signals.data_done.emit(r, e))

    def _set_status(self, text: str):
        """Status line on the tool page; remembered so a page opened later still shows it."""
        self._status_text = text
        if self._page is not None:
            self.status.setText(text)

    def _on_data_done(self, payload, error: str):
        self._downloading = False
        old_league = self.league()
        warning = ""
        if payload is not None:
            try:
                warning = self.data.apply_download(payload)
            except Exception as e:      # keep the UI usable whatever the payload held
                payload, error = None, f"Unexpected trade site response: {e}"
        if self._header is not None:
            self.refresh_btn.setEnabled(True)
            self._fill_leagues()
        if error:
            self._set_status(f"Trade data update failed: {error}")
        else:
            self._set_status(f"Trade data ready ({len(self.data.leagues)} leagues)."
                             + (f" Note: {warning}." if warning else ""))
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

        self.status = QLabel(self._status_text)
        self.status.setWordWrap(True)
        lay.addWidget(self.status)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        self._page = w
        self._fill_leagues()
        self._update_hint()
        return w

    def header_widget(self) -> QWidget:
        """League selector, shown in the main window's header bar."""
        if self._header is not None:
            return self._header
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("League:"))
        self.league_combo = QComboBox()
        self.league_combo.setMinimumWidth(220)
        self.league_combo.setToolTip("Every price check searches this league. The list comes from the "
                                     "official trade site, so new leagues show up after a refresh.")
        self.league_combo.activated.connect(
            lambda _i: self.set_league(self.league_combo.currentData()))
        self.refresh_btn = QPushButton("Refresh leagues && trade data")
        self.refresh_btn.setEnabled(not self._downloading)
        self.refresh_btn.clicked.connect(self.refresh_data)
        row.addWidget(self.league_combo)
        row.addWidget(self.refresh_btn)
        self._header = w
        self._fill_leagues()
        return w

    def _fill_leagues(self):
        if self._header is None:
            return
        self.league_combo.blockSignals(True)
        self.league_combo.clear()
        for name in self.leagues():
            self.league_combo.addItem(name, name)
        self.league_combo.blockSignals(False)
        self._sync_league_combo()

    def _sync_league_combo(self):
        if self._header is None:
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
        pct = QComboBox()
        for p in MIN_PERCENTS:
            pct.addItem("exact roll" if p == 100 else f"{p}% of the roll", p)
        pct.setCurrentIndex(max(0, pct.findData(int(self.settings.get("economy.min_percent", DEFAULT_MIN_PERCENT)))))
        pct.currentIndexChanged.connect(lambda: self.settings.set("economy.min_percent", pct.currentData()))
        form.addRow("Default minimum", pct)
        count = QComboBox()
        for n in RESULT_COUNTS:
            count.addItem(f"{n} listings", n)
        count.setCurrentIndex(max(0, count.findData(int(self.settings.get("economy.result_count", DEFAULT_RESULT_COUNT)))))
        count.currentIndexChanged.connect(lambda: self.settings.set("economy.result_count", count.currentData()))
        form.addRow("Show", count)
        return box
