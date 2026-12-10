"""Cached trade-site reference data: stat ids, base types and leagues."""
from __future__ import annotations

import json
import os
import re
import time

from multitool.core import paths

from . import tradeapi
from .net import TradeError

# Item classes whose "(Local)" stat variants apply (weapons, armour); jewellery uses the global ones.
GLOBAL_CLASSES = {"Amulets", "Rings", "Belts", "Jewels", "Waystones", "Tablets", "Relics", "Charms",
                  "Life Flasks", "Mana Flasks", "Idols"}


_PLURAL_AFTER_NUM = re.compile(r"(# \w+?)s\b")


def _loose(text: str) -> str:
    """Key that ignores case, a leading '+', and plurals after a number ('# seconds' ~ '# second')."""
    return _PLURAL_AFTER_NUM.sub(r"\1", text.lower().lstrip("+"))


def _cache(name: str):
    return paths.app_data_dir() / f"trade_{name}.json"


def _load(name: str):
    try:
        return json.loads(_cache(name).read_text(encoding="utf-8"))["data"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _store(name: str, data) -> None:
    """Write atomically, so a crash mid-write never leaves a truncated cache behind."""
    path = _cache(name)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"time": time.time(), "data": data}), encoding="utf-8")
    os.replace(tmp, path)


def _index_bases(items: dict) -> set[str]:
    return {e["type"] for g in items["result"] for e in g["entries"] if e.get("type")}


def _index_uniques(items: dict) -> dict[str, str]:
    """Unique name -> its (first listed) base type."""
    out: dict[str, str] = {}
    for g in items["result"]:
        for e in g["entries"]:
            if e.get("name") and (e.get("flags") or {}).get("unique"):
                out.setdefault(e["name"], e.get("type", ""))
    return out


EXCHANGE_GROUPS = ("currency", "gem")      # trade-data groups of exchange items (named by type)


def _index_exchange(items: dict) -> list[str]:
    return [e["type"] for g in items["result"] if g.get("id") in EXCHANGE_GROUPS
            for e in g["entries"] if e.get("type") and not e.get("name")]


def check_payload(payload: dict) -> None:
    """Raise TradeError unless a download has the shape the indexers expect."""
    try:
        entries = [e for g in payload["stats"]["result"] for e in g["entries"]]
        # Empty stats would leave TradeData not ready, and every price check would download again.
        ok = bool(entries) and all(isinstance(e.get("id"), str) and isinstance(e.get("text"), str)
                                   for e in entries)
        ok = ok and bool(_index_bases(payload["items"])) and isinstance(payload["leagues"], list)
    except (KeyError, TypeError, AttributeError):
        ok = False
    if not ok:
        raise TradeError("The trade site returned reference data in an unexpected format")


class TradeData:
    def __init__(self):
        self.stats: dict[tuple[str, str], str] = {}     # (kind, text) -> id
        self.stats_loose: dict[tuple[str, str], str] = {}   # (kind, _loose(text)) -> id
        self.stat_ids: set[str] = set()
        self.bases: set[str] = set()
        self.uniques: dict[str, str] = {}               # unique name -> base type
        self.exchange_names: list[str] = []             # currency-like items, by type
        self.leagues: list[str] = []
        self.reload()

    # ----- loading -----
    def reload(self) -> None:
        """Load the on-disk cache. A cache in the wrong shape counts as missing (it is re-downloaded)."""
        self._apply(_load("stats"), _load("items"), _load("leagues"))

    def _apply(self, stats, items, leagues) -> None:
        try:
            if stats:
                self._index_stats(stats)
        except (KeyError, TypeError, AttributeError):
            self.stats.clear()
            self.stats_loose.clear()
            self.stat_ids.clear()
        try:
            if items:
                self.bases = _index_bases(items)
                self.uniques = _index_uniques(items)
                self.exchange_names = _index_exchange(items)
        except (KeyError, TypeError, AttributeError):
            self.bases = set()
            self.uniques = {}
            self.exchange_names = []
        if isinstance(leagues, list):
            self.leagues = leagues

    @property
    def ready(self) -> bool:
        return bool(self.stats) and bool(self.bases)

    def _index_stats(self, raw: dict) -> None:
        self.stats.clear()
        self.stats_loose.clear()
        self.stat_ids.clear()
        for group in raw["result"]:
            for e in group["entries"]:
                kind = e["id"].split(".", 1)[0]
                self.stats.setdefault((kind, e["text"]), e["id"])
                self.stats_loose.setdefault((kind, _loose(e["text"])), e["id"])
                self.stat_ids.add(e["id"])

    def download(self) -> dict:
        """Blocking: fetch everything, raising TradeError on failure. Returns raw payloads."""
        payload = {"stats": tradeapi.fetch_stats(), "items": tradeapi.fetch_items(),
                   "leagues": tradeapi.fetch_leagues()}
        check_payload(payload)
        return payload

    def apply_download(self, payload: dict) -> str:
        """Use a checked download now and cache it. Returns a warning if the cache couldn't be written."""
        self._apply(payload["stats"], payload["items"], payload["leagues"])
        try:
            for name in ("stats", "items", "leagues"):
                _store(name, payload[name])
        except OSError as e:
            return f"couldn't save the trade data cache ({e})"
        return ""

    # ----- matching -----
    def lookup(self, kind: str, template: str, item_class: str = "") -> str | None:
        """Find the stat id for a normalised mod line like '#% to Cold Resistance'."""
        prefer_local = item_class not in GLOBAL_CLASSES
        variants = [template + " (Local)", template] if prefer_local else [template, template + " (Local)"]
        for k in (kind, "explicit"):
            for text in variants:
                sid = self.stats.get((k, text)) or self.stats.get((k, "+" + text))
                if sid:
                    return sid
        # Fallback: the trade site's wording sometimes differs in case or plurals
        # ('Intimidate Enemies on Block for # second' vs the item's '... enemies on block for # seconds').
        for k in (kind, "explicit"):
            for text in variants:
                sid = self.stats_loose.get((k, _loose(text)))
                if sid:
                    return sid
        return None

    def pseudo_id(self, name: str) -> str | None:
        sid = f"pseudo.{name}"
        return sid if sid in self.stat_ids else None

    def find_base(self, line: str) -> str:
        """Base type contained in a magic/normal item name ('Hale Gold Ring of Haste')."""
        if line in self.bases:
            return line
        best = ""
        for b in self.bases:
            if len(b) > len(best) and b in line:
                best = b
        return best or line

    def default_league(self) -> str:
        for name in self.leagues:
            if not name.startswith("HC ") and name not in ("Standard", "Hardcore") and "SSF" not in name:
                return name
        return self.leagues[0] if self.leagues else "Standard"


def normalise(line: str) -> tuple[str, list[float]]:
    """'+25 to maximum Life' -> ('# to maximum Life', [25.0])."""
    vals: list[float] = []

    def sub(m):
        vals.append(float(m.group(0)))
        return "#"

    out = re.sub(r"[+-]?\d+(?:\.\d+)?", sub, line)
    return out.strip(), vals
