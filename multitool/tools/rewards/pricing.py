"""Prices for reward items: poe.ninja for exchange items (omens, currency, runes…) and Ritual uniques,
the trade site for Rune Remnant skill gems ("Skill Level 20: …") and Ritual exchange items poe.ninja
doesn't list (other Rune Remnant rewards are poe.ninja only). Blocking; run on a worker thread.

Every price is converted to Exalted Orbs so a window's rewards can be compared and summed; the
label shows Divine Orbs once a value is worth at least one.

Trade-site prices cost two requests each (search, then fetch), so they are cached on disk for two days
(TradeCache); a tag says when the price it shows is over a day old.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Callable

from multitool.core import paths
from multitool.tools.economy import tradeapi
from multitool.tools.economy.ninja import CATEGORIES, Ninja, best_unit
from multitool.tools.economy.results import currency_name

EXALTED, DIVINE = "Exalted Orb", "Divine Orb"
TRADE_SAMPLE = 5            # median of the cheapest few listings resists a single price-fixer
TRADE_FETCH = 10
TRADE_CACHE_SECONDS = 2 * 24 * 3600     # a trade-site price is fetched again after this long
STALE_SECONDS = 24 * 3600               # a cached price older than this is flagged on its tag
CACHE_FILE = "rewards_trade_prices.json"


@dataclass
class Price:
    exalted: float | None       # value of ONE item in Exalted Orbs (None = unknown)
    source: str                 # "ninja" / "trade" / ""
    note: str = ""              # e.g. "no listings"
    url: str = ""
    fetched: float = 0.0        # when a trade-site price was fetched (epoch seconds); 0 = just now / n/a


def age_seconds(p: Price, now: float | None = None) -> float:
    """How old a cached trade price is (0 for anything not from the cache)."""
    return max(0.0, (time.time() if now is None else now) - p.fetched) if p.fetched else 0.0


def is_stale(p: Price, now: float | None = None) -> bool:
    return age_seconds(p, now) > STALE_SECONDS


def fmt_age(p: Price, now: float | None = None) -> str:
    """'1d old', '2d old' for a stale cached price, else ''."""
    if not is_stale(p, now):
        return ""
    return f"{max(1, int(age_seconds(p, now) // 86400))}d old"


class TradeCache:
    """Trade-site prices by league and query, kept on disk for TRADE_CACHE_SECONDS. Thread-safe."""

    def __init__(self, file: Path | None = None, clock: Callable[[], float] = time.time,
                 ttl: float = TRADE_CACHE_SECONDS):
        self._file, self._clock, self._ttl = file, clock, ttl
        self._lock = threading.Lock()
        self._entries: dict[str, dict] | None = None        # loaded on first use

    @staticmethod
    def key(league: str, query: dict) -> str:
        return f"{league}|{json.dumps(query, sort_keys=True)}"

    def _path(self) -> Path:
        return self._file or paths.app_data_dir() / CACHE_FILE

    def _fresh(self, entry: dict, now: float) -> bool:
        return isinstance(entry, dict) and now - float(entry.get("fetched", 0)) < self._ttl

    def _load(self) -> dict[str, dict]:
        if self._entries is None:
            try:
                raw = json.loads(self._path().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raw = {}
            now = self._clock()
            self._entries = {k: v for k, v in (raw if isinstance(raw, dict) else {}).items()
                             if self._fresh(v, now)}
        return self._entries

    def _save(self) -> None:
        now = self._clock()
        entries = {k: v for k, v in self._load().items() if self._fresh(v, now)}
        self._entries = entries
        try:
            self._path().write_text(json.dumps(entries), encoding="utf-8")
        except OSError:
            pass

    def get(self, league: str, query: dict) -> Price | None:
        with self._lock:
            e = self._load().get(self.key(league, query))
            if e is None or not self._fresh(e, self._clock()):
                return None
            return Price(e.get("exalted"), "trade", e.get("note", ""), e.get("url", ""),
                         float(e["fetched"]))

    def put(self, league: str, query: dict, price: Price) -> None:
        with self._lock:
            price.fetched = price.fetched or self._clock()
            self._load()[self.key(league, query)] = {
                "exalted": price.exalted, "note": price.note, "url": price.url,
                "fetched": price.fetched}
            self._save()

    def clear(self) -> None:
        with self._lock:
            self._entries = {}
            self._save()

    def __len__(self) -> int:
        with self._lock:
            now = self._clock()
            return sum(1 for v in self._load().values() if self._fresh(v, now))


TRADE_CACHE = TradeCache()


class Rates:
    """Currency conversion from poe.ninja's Currency category."""

    def __init__(self, ninja: Ninja):
        self.ninja = ninja

    def exalted_per(self, league: str, currency: str, cancelled=None) -> float | None:
        """Value of one unit of a trade-site currency id ("divine", "chaos", …) in Exalted Orbs."""
        if currency in ("exalted", EXALTED):
            return 1.0
        data = self.ninja.category(league, "Currency", cancelled)
        if not data:
            return None
        items = data.get("items", [])
        want = currency_name(currency).casefold()
        meta = next((i for i in items if i.get("id") == currency), None) or next(
            (i for i in items if i["name"].casefold() in (want, f"{want} orb")), None)
        if meta is None:
            return None
        quote = self.ninja.lookup(league, meta["name"], "currency", cancelled)
        return quote.values.get(EXALTED) if quote else None

    def divine(self, league: str, cancelled=None) -> float | None:
        return self.exalted_per(league, "divine", cancelled)


def ninja_names(ninja: Ninja, league: str, cancelled=None) -> list[str]:
    """Every exchange item poe.ninja lists for the league (fetches each category once)."""
    out = []
    for api_type, _name, _slug in CATEGORIES:
        data = ninja.category(league, api_type, cancelled)
        if data:
            out.extend(i["name"] for i in data.get("items", []) if i.get("name"))
    return out


def ninja_price(ninja: Ninja, rates: Rates, league: str, name: str, class_hint: str = "",
                cancelled=None) -> Price | None:
    quote = ninja.lookup(league, name, class_hint, cancelled)
    if quote is None:
        return None
    ex = quote.values.get(EXALTED)
    if ex is None and quote.values:
        unit = best_unit(quote)
        per = rates.exalted_per(league, _unit_id(unit), cancelled)
        ex = quote.values[unit] * per if per else None
    from multitool.tools.economy.ninja import page_url
    return Price(ex, "ninja", url=page_url(league, quote.slug))


def ninja_unique_price(ninja: Ninja, league: str, name: str, base: str = "",
                       cancelled=None) -> Price | None:
    """A unique's poe.ninja price (None when poe.ninja doesn't list it)."""
    q = ninja.unique(league, name, base, cancelled)
    if q is None:
        return None
    return Price(q.exalted, "ninja", "" if q.exalted is not None else "no price", q.url)


def _unit_id(unit_name: str) -> str:
    n = unit_name.casefold().removesuffix(" orb")
    return {"divine": "divine", "exalted": "exalted", "chaos": "chaos"}.get(n, n)


def unique_query(name: str, base: str) -> dict:
    q: dict = {"status": {"option": "online"}, "name": name,
               "filters": {"type_filters": {"filters": {"rarity": {"option": "unique"}}}}}
    if base:
        q["type"] = base
    return {"query": q, "sort": {"price": "asc"}}


def gem_query(name: str, level: int) -> dict:
    return {"query": {"status": {"option": "online"}, "type": name,
                      "filters": {"misc_filters": {"filters": {"gem_level": {"min": level}}}}},
            "sort": {"price": "asc"}}


def trade_price(rates: Rates, league: str, name: str, base: str = "", unique: bool = True,
                cancelled: Callable[[], bool] | None = None, query: dict | None = None,
                cache: TradeCache | None = None) -> Price:
    """The trade-site price, from the cache when it was fetched in the last two days."""
    cache = TRADE_CACHE if cache is None else cache
    query = query or (unique_query(name, base) if unique else {
        "query": {"status": {"option": "online"}, "type": name}, "sort": {"price": "asc"}})
    hit = cache.get(league, query)
    if hit is not None:
        return hit
    price = _trade_lookup(rates, league, query, cancelled)
    if price.note != "no priced listings":     # may only mean the currency rates were unavailable
        cache.put(league, query, price)
    return price


def _trade_lookup(rates: Rates, league: str, query: dict, cancelled) -> Price:
    res = tradeapi.search(league, query, cancelled)
    ids = res.get("result", [])[:TRADE_FETCH]
    url = tradeapi.trade_url(league, res["id"]) if res.get("id") else ""
    if not ids:
        return Price(None, "trade", "no listings", url)
    listings = tradeapi.fetch_listings(res["id"], ids, cancelled)
    values = []
    for listing in listings:
        price = (listing.get("listing") or {}).get("price") or {}
        amount, cur = price.get("amount"), price.get("currency", "")
        if amount is None or not cur:
            continue
        per = rates.exalted_per(league, cur, cancelled)
        if per:
            values.append(float(amount) * per)
    if not values:
        return Price(None, "trade", "no priced listings", url)
    values.sort()
    return Price(median(values[:TRADE_SAMPLE]), "trade", url=url)


def fmt_price(ex: float | None, divine: float | None) -> str:
    """'1.4 div' once worth a Divine Orb, otherwise '35 ex'."""
    if ex is None:
        return "?"
    if divine and ex >= divine:
        v = ex / divine
        return f"{v:.1f} div" if v < 100 else f"{v:,.0f} div"
    if ex >= 10:
        return f"{ex:,.0f} ex"
    return f"{ex:.1f} ex" if ex >= 1 else f"{ex:.2f} ex"

