"""Cached trade-site reference data: stat ids, base types and leagues."""
from __future__ import annotations

import json
import re
import time

from multitool.core import paths

from . import tradeapi

MAX_AGE = 3 * 24 * 3600
KINDS = ("explicit", "implicit", "fractured", "crafted", "enchant", "rune", "desecrated")
# Item classes whose "(Local)" stat variants apply (weapons, armour); jewellery uses the global ones.
GLOBAL_CLASSES = {"Amulets", "Rings", "Belts", "Jewels", "Waystones", "Tablets", "Relics", "Charms",
                  "Flasks", "Idols"}


_PLURAL_AFTER_NUM = re.compile(r"(# \w+?)s\b")


def _loose(text: str) -> str:
    """Key that ignores case, a leading '+', and plurals after a number ('# seconds' ~ '# second')."""
    return _PLURAL_AFTER_NUM.sub(r"\1", text.lower().lstrip("+"))


def _cache(name: str):
    return paths.app_data_dir() / f"trade_{name}.json"


def _load(name: str):
    try:
        d = json.loads(_cache(name).read_text(encoding="utf-8"))
        return d["data"], float(d["time"])
    except (OSError, ValueError, KeyError):
        return None, 0.0


def _store(name: str, data) -> None:
    _cache(name).write_text(json.dumps({"time": time.time(), "data": data}), encoding="utf-8")


class TradeData:
    def __init__(self):
        self.stats: dict[tuple[str, str], str] = {}     # (kind, text) -> id
        self.stats_loose: dict[tuple[str, str], str] = {}   # (kind, _loose(text)) -> id
        self.stat_text: dict[str, str] = {}             # id -> text
        self.bases: set[str] = set()
        self.leagues: list[str] = []
        self.loaded_at = 0.0
        self.reload()

    # ----- loading -----
    def reload(self) -> None:
        stats, t1 = _load("stats")
        items, t2 = _load("items")
        leagues, _ = _load("leagues")
        self.loaded_at = min(t1, t2) if stats and items else 0.0
        if stats:
            self._index_stats(stats)
        if items:
            self.bases = {e["type"] for g in items["result"] for e in g["entries"] if e.get("type")}
        self.leagues = leagues or []

    @property
    def ready(self) -> bool:
        return bool(self.stats) and bool(self.bases)

    @property
    def stale(self) -> bool:
        return time.time() - self.loaded_at > MAX_AGE

    def _index_stats(self, raw: dict) -> None:
        self.stats.clear()
        self.stats_loose.clear()
        self.stat_text.clear()
        for group in raw["result"]:
            for e in group["entries"]:
                kind = e["id"].split(".", 1)[0]
                self.stats.setdefault((kind, e["text"]), e["id"])
                self.stats_loose.setdefault((kind, _loose(e["text"])), e["id"])
                self.stat_text[e["id"]] = e["text"]

    def download(self) -> dict:
        """Blocking: fetch everything, raising TradeError on failure. Returns raw payloads."""
        return {"stats": tradeapi.fetch_stats(), "items": tradeapi.fetch_items(),
                "leagues": tradeapi.fetch_leagues()}

    def apply_download(self, payload: dict) -> None:
        _store("stats", payload["stats"])
        _store("items", payload["items"])
        _store("leagues", payload["leagues"])
        self.reload()
        self.leagues = payload["leagues"]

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
        return sid if sid in self.stat_text else None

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
