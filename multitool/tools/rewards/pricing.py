"""Prices for reward items: poe.ninja for exchange items (omens, currency, runes…), the trade site
for Ritual uniques, Rune Remnant skill gems ("Skill Level 20: …") and anything else poe.ninja doesn't
list (other Rune Remnant rewards are poe.ninja only). Blocking; run on a worker thread.

Every price is converted to Exalted Orbs so a window's rewards can be compared and summed; the
label shows Divine Orbs once a value is worth at least one.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Callable

from multitool.tools.economy import tradeapi
from multitool.tools.economy.ninja import CATEGORIES, Ninja, best_unit
from multitool.tools.economy.results import currency_name

EXALTED, DIVINE = "Exalted Orb", "Divine Orb"
TRADE_SAMPLE = 5            # median of the cheapest few listings resists a single price-fixer
TRADE_FETCH = 10


@dataclass
class Price:
    exalted: float | None       # value of ONE item in Exalted Orbs (None = unknown)
    source: str                 # "ninja" / "trade" / ""
    note: str = ""              # e.g. "no listings"
    url: str = ""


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
                cancelled: Callable[[], bool] | None = None, query: dict | None = None) -> Price:
    query = query or (unique_query(name, base) if unique else {
        "query": {"status": {"option": "online"}, "type": name}, "sort": {"price": "asc"}})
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

