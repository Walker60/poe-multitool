"""Currency-exchange prices from poe.ninja's public economy API (https://poe.ninja/docs/api).

Blocking; run on a worker thread. Each category is cached for CACHE_SECONDS because poe.ninja only
refreshes PoE2 data about hourly and asks clients to cache.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .tradeapi import USER_AGENT, TradeError

BASE = "https://poe.ninja/poe2/api/economy"
SITE = "https://poe.ninja/poe2/economy"
ICON_HOST = "https://web.poecdn.com"
CACHE_SECONDS = 20 * 60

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
    details_id: str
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
    return f"{SITE}/{league_slug(league)}/{slug}"


def _get(url: str, binary: bool = False, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read()
            return body if binary else json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise TradeError("poe.ninja rate limited this app: try again in a minute", 60)
        raise TradeError(f"poe.ninja error {e.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TradeError(f"Can't reach poe.ninja ({getattr(e, 'reason', e)})")
    except ValueError:
        raise TradeError("poe.ninja returned something unexpected")


def fetch_icon(image: str) -> bytes | None:
    if not image:
        return None
    try:
        return _get(image if image.startswith("http") else ICON_HOST + image, binary=True, timeout=10)
    except TradeError:
        return None


def build_quote(data: dict, line: dict, meta: dict, category: tuple[str, str, str]) -> Quote:
    core = data["core"]
    names = {i["id"]: i["name"] for i in core.get("items", [])}
    names.update({meta["id"]: meta["name"]})
    primary = core["primary"]
    pv = float(line["primaryValue"])
    values = {names.get(primary, primary): pv}
    for uid, rate in core.get("rates", {}).items():
        values[names.get(uid, uid)] = pv * float(rate)
    spark = line.get("sparkline") or {}
    pair = line.get("maxVolumeCurrency", "")
    return Quote(
        id=line["id"], name=meta["name"], category=category[1], slug=category[2],
        details_id=meta.get("detailsId", ""), image_url=meta.get("image", ""), values=values,
        unit_names=names, volume=float(line.get("volumePrimaryValue") or 0), primary=primary,
        pair_name=names.get(pair, pair), pair_rate=float(line.get("maxVolumeRate") or 0),
        change=float(spark.get("totalChange") or 0), history=[float(x) for x in spark.get("data") or []])


class Ninja:
    def __init__(self):
        self._cache: dict[tuple[str, str], tuple[float, dict]] = {}

    def category(self, league: str, api_type: str) -> dict:
        key = (league, api_type)
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        q = urllib.parse.urlencode({"league": league, "type": api_type})
        data = _get(f"{BASE}/exchange/current/overview?{q}")
        self._cache[key] = (time.time(), data)
        return data

    def lookup(self, league: str, name: str, class_hint: str = "") -> Quote | None:
        """Find a currency-exchange item by name, fetching categories one at a time until found."""
        want = name.strip().casefold()
        order = list(CATEGORIES)
        hint = class_hint.casefold()
        order.sort(key=lambda c: 0 if c[1].casefold().rstrip("s") in hint else 1)   # stable
        for cat in order:
            try:
                data = self.category(league, cat[0])
            except TradeError as e:
                if "error 404" in str(e) or "error 400" in str(e):
                    continue          # category doesn't exist for this league
                raise
            meta = next((i for i in data.get("items", []) if i["name"].casefold() == want), None)
            if not meta:
                continue
            line = next((l for l in data.get("lines", []) if l["id"] == meta["id"]), None)
            if line:
                return build_quote(data, line, meta, cat)
        return None


def history_prices(q: Quote, unit: str) -> list[float]:
    """Absolute price series in `unit`, rebuilt from the cumulative %-change samples."""
    if not q.history:
        return []
    now = q.values[unit]
    base = now / (1 + q.change / 100) if q.change > -100 else now
    return [base * (1 + p / 100) for p in q.history]


def best_unit(q: Quote) -> str:
    """The unit that gives the most readable number: smallest value that is still >= 1."""
    big = [(v, n) for n, v in q.values.items() if v >= 1]
    if big:
        return min(big)[1]
    return max((v, n) for n, v in q.values.items())[1]
