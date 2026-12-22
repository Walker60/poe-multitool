"""Prices from poe.ninja's public economy API (https://poe.ninja/docs/api): currency-exchange items,
and uniques (from the stash item overview).

Blocking; run on a worker thread. Each category is cached for CACHE_SECONDS because poe.ninja only
refreshes PoE2 data about hourly and asks clients to cache.
"""
from __future__ import annotations

import base64
import json
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Callable

from . import net
from .net import TradeError

BASE = "https://poe.ninja/poe2/api/economy"
SITE_URL = "https://poe.ninja/poe2/economy"
ICON_HOST = "https://web.poecdn.com"
CACHE_SECONDS = 20 * 60
ICON_TIMEOUT = 10
SITE = net.Site(name="poe.ninja", title="poe.ninja", default_retry=60)
BUCKET, ICON_BUCKET = "ninja", "ninja-icons"
MISSING_STATUSES = (400, 404)       # the category doesn't exist for this league

# (API type, display name, URL slug)
CATEGORIES = [
    ("Currency", "Currency", "currency"), ("Fragments", "Fragments", "fragments"),
    ("Abyss", "Abyssal Bones", "abyssal-bones"), ("UncutGems", "Uncut Gems", "uncut-gems"),
    ("LineageSupportGems", "Lineage Gems", "lineage-support-gems"),
    ("Essences", "Essences", "essences"), ("SoulCores", "Soul Cores", "soul-cores"),
    ("Idols", "Idols", "idols"), ("Runes", "Runes", "runes"), ("Ritual", "Omens", "omens"),
    ("Expedition", "Expedition", "expedition"), ("Delirium", "Liquid Emotions", "liquid-emotions"),
    ("Breach", "Catalysts", "catalysts"), ("Verisium", "Verisium", "verisium"),
]

# Uniques, from the stash item overview: (API type, display name, URL slug)
UNIQUE_CATEGORIES = [
    ("UniqueWeapons", "Unique Weapons", "unique-weapons"),
    ("UniqueArmours", "Unique Armours", "unique-armours"),
    ("UniqueAccessories", "Unique Accessories", "unique-accessories"),
    ("UniqueJewels", "Unique Jewels", "unique-jewels"),
    ("UniqueFlasks", "Unique Flasks", "unique-flasks"),
    ("UniqueCharms", "Unique Charms", "unique-charms"),
    ("UniqueSanctumRelics", "Unique Relics", "unique-relics"),
    ("UniqueTablets", "Unique Tablets", "unique-tablets"),
]
EXCHANGE, ITEMS = "exchange/current/overview", "stash/current/item/overview"


@dataclass
class Quote:
    id: str
    name: str
    category: str                 # display name, e.g. "Currency"
    slug: str                     # url slug of the category
    image_url: str
    values: dict[str, float]      # unit name -> value of ONE of this item in that unit
    unit_names: dict[str, str]    # unit id -> display name
    volume: float                 # traded volume, in the primary currency
    primary: str                  # id of the primary unit
    pair_name: str                # highest-volume pair
    pair_rate: float              # how many of this item equal one of the pair
    change: float                 # % change over the sparkline window
    history: list[float] = field(default_factory=list)   # cumulative % change per sample


@dataclass
class UniqueQuote:
    name: str
    base: str
    exalted: float | None         # value of one in Exalted Orbs (None = no rate to convert with)
    listings: int
    url: str


def _exalted(core: dict, value: float) -> float | None:
    """A value in the overview's primary currency, in Exalted Orbs."""
    primary = core.get("primary", "")
    if primary == "exalted":
        return value
    rate = (core.get("rates") or {}).get("exalted")
    return value * float(rate) if rate else None


def league_slug(league: str) -> str:
    return re.sub(r"[^a-z0-9]", "", league.lower())


def page_url(league: str, slug: str) -> str:
    return f"{SITE_URL}/{league_slug(league)}/{slug}"


def fetch_icon(image: str) -> bytes | None:
    if not image:
        return None
    url = image if image.startswith("http") else ICON_HOST + image
    try:
        return net.request(url, site=SITE, bucket=ICON_BUCKET, binary=True, timeout=ICON_TIMEOUT)
    except TradeError:
        return None


def icon_cells(url: str) -> tuple[int, int] | None:
    """An item picture's size in inventory cells, read from its web.poecdn.com URL, whose path
    carries base64 JSON like [25, 14, {"f": "2DItems/...", "w": 2, "h": 1, ...}]."""
    for part in urllib.parse.urlparse(url).path.split("/"):
        if not part.startswith("Wz"):          # base64 of '[' followed by a digit
            continue
        try:
            data = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
            meta = next(m for m in data if isinstance(m, dict))
            w, h = int(meta["w"]), int(meta["h"])
        except (ValueError, TypeError, KeyError, StopIteration):
            return None
        return (w, h) if w > 0 and h > 0 else None
    return None


@dataclass
class UniqueArt:
    name: str
    base: str
    icon: str                       # picture URL
    cells: tuple[int, int] | None   # size in inventory cells


def build_quote(data: dict, line: dict, meta: dict, category: tuple[str, str, str]) -> Quote:
    core = data["core"]
    names = {i["id"]: i["name"] for i in core.get("items", [])}
    names.update({meta["id"]: meta["name"]})
    primary = core["primary"]
    pv = float(line["primaryValue"])
    own = line["id"]
    # Never price an item in itself ("1 Divine Orb ≈ 1 Divine Orb").
    values = {} if primary == own else {names.get(primary, primary): pv}
    for uid, rate in core.get("rates", {}).items():
        if uid != own:
            values[names.get(uid, uid)] = pv * float(rate)
    spark = line.get("sparkline") or {}
    pair = line.get("maxVolumeCurrency", "")
    return Quote(
        id=own, name=meta["name"], category=category[1], slug=category[2],
        image_url=meta.get("image", ""), values=values,
        unit_names=names, volume=float(line.get("volumePrimaryValue") or 0), primary=primary,
        pair_name=names.get(pair, pair), pair_rate=float(line.get("maxVolumeRate") or 0),
        change=float(spark.get("totalChange") or 0), history=_filled(spark.get("data") or []))


def _filled(samples: list) -> list[float]:
    """The sparkline's samples as numbers. poe.ninja leaves a gap (null) where an item didn't
    trade: carry the previous value across it, and drop gaps before the first value."""
    out: list[float] = []
    for x in samples:
        if x is not None:
            out.append(float(x))
        elif out:
            out.append(out[-1])
    return out


class Ninja:
    def __init__(self):
        # (league, api type) -> (fetched at, data); data None = the category doesn't exist there
        self._cache: dict[tuple[str, str], tuple[float, dict | None]] = {}

    def category(self, league: str, api_type: str, cancelled: Callable[[], bool] | None = None,
                 endpoint: str = EXCHANGE) -> dict | None:
        key = (league, api_type)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        q = urllib.parse.urlencode({"league": league, "type": api_type})
        try:
            data = net.request(f"{BASE}/{endpoint}?{q}", site=SITE, bucket=BUCKET,
                               cancelled=cancelled)
        except TradeError as e:
            if e.status not in MISSING_STATUSES:
                raise
            data = None
        self._cache[key] = (time.time(), data)
        return data

    def lookup(self, league: str, name: str, class_hint: str = "",
               cancelled: Callable[[], bool] | None = None) -> Quote | None:
        """Find a currency-exchange item by name, fetching categories one at a time until found."""
        want = name.strip().casefold()
        hint = class_hint.casefold()
        order = sorted(CATEGORIES, key=lambda c: 0 if c[1].casefold().rstrip("s") in hint else 1)  # stable
        for cat in order:
            data = self.category(league, cat[0], cancelled)
            if not data:
                continue
            meta = next((i for i in data.get("items", []) if i["name"].casefold() == want), None)
            if not meta:
                continue
            line = next((ln for ln in data.get("lines", []) if ln["id"] == meta["id"]), None)
            if line:
                return build_quote(data, line, meta, cat)
        return None

    def unique(self, league: str, name: str, base: str = "",
               cancelled: Callable[[], bool] | None = None) -> UniqueQuote | None:
        """A unique's price by name. Several bases can share a name: `base` picks one, and
        otherwise (or when it isn't listed) the most listed one is used; uncorrupted first."""
        want, want_base = name.strip().casefold(), base.strip().casefold()
        for cat in UNIQUE_CATEGORIES:
            data = self.category(league, cat[0], cancelled, endpoint=ITEMS)
            if not data:
                continue
            lines = [ln for ln in data.get("lines", []) if isinstance(ln, dict)
                     and str(ln.get("name", "")).casefold() == want and ln.get("primaryValue") is not None]
            if not lines:
                continue
            same = [ln for ln in lines if str(ln.get("baseType", "")).casefold() == want_base]
            lines = same or lines
            line = max(lines, key=lambda ln: (not ln.get("corrupted"), int(ln.get("listingCount") or 0)))
            return UniqueQuote(line["name"], str(line.get("baseType", "")),
                               _exalted(data.get("core") or {}, float(line["primaryValue"])),
                               int(line.get("listingCount") or 0), page_url(league, cat[2]))
        return None


def unique_art(ninja: "Ninja", league: str,
               cancelled: Callable[[], bool] | None = None) -> list[UniqueArt]:
    """Every unique poe.ninja lists in the league, with its picture: one per name and base type.
    Categories that fail to load are skipped."""
    out: dict[tuple[str, str], UniqueArt] = {}
    for cat in UNIQUE_CATEGORIES:
        try:
            data = ninja.category(league, cat[0], cancelled, endpoint=ITEMS)
        except TradeError:
            continue
        for ln in (data or {}).get("lines", []):
            if not isinstance(ln, dict):
                continue
            name, base, icon = str(ln.get("name") or ""), str(ln.get("baseType") or ""), ln.get("icon")
            if name and isinstance(icon, str) and icon and (name, base) not in out:
                out[(name, base)] = UniqueArt(name, base, icon, icon_cells(icon))
    return list(out.values())


def history_prices(q: Quote, unit: str) -> list[float]:
    """Absolute price series in `unit`, rebuilt from the cumulative %-change samples."""
    if not q.history or unit not in q.values:
        return []
    now = q.values[unit]
    base = now / (1 + q.change / 100) if q.change > -100 else now
    return [base * (1 + p / 100) for p in q.history]


def best_unit(q: Quote) -> str:
    """The unit that gives the most readable number: smallest value that is still >= 1."""
    if not q.values:
        return ""
    big = [(v, n) for n, v in q.values.items() if v >= 1]
    if big:
        return min(big)[1]
    return max((v, n) for n, v in q.values.items())[1]
