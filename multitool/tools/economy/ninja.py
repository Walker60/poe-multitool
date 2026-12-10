"""Currency-exchange prices from poe.ninja's public economy API (https://poe.ninja/docs/api).

Blocking; run on a worker thread. Each category is cached for CACHE_SECONDS because poe.ninja only
refreshes PoE2 data about hourly and asks clients to cache.
"""
from __future__ import annotations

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

    def category(self, league: str, api_type: str, cancelled: Callable[[], bool] | None = None) -> dict | None:
        key = (league, api_type)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        q = urllib.parse.urlencode({"league": league, "type": api_type})
        try:
            data = net.request(f"{BASE}/exchange/current/overview?{q}", site=SITE, bucket=BUCKET,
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
