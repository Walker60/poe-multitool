"""Turn a parsed item into editable search filters, and filters into a trade query."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .itemparse import ModLine, ParsedItem
from .tradedata import TradeData

ELEMENTS = ("Fire", "Cold", "Lightning")
_RES_RE = re.compile(r"#% to (.+?) Resistances?$")


@dataclass
class Filter:
    """One row in the overlay: a stat the search can require, with an editable range."""
    stat_id: str
    label: str
    kind: str                     # pseudo / explicit / implicit / ...
    value: float | None
    enabled: bool = False
    min: float | None = None
    max: float | None = None
    tier: int | None = None
    parts: list[int] = field(default_factory=list)   # indexes of the mods a pseudo is made of


@dataclass
class BaseFilters:
    use_base: bool = True         # search by base type (or unique name)
    base: str = ""
    name: str = ""                # unique name
    rarity: str = ""
    use_ilvl: bool = False
    ilvl: int = 0
    corrupted: str = "any"        # any / yes / no


@dataclass
class Search:
    item: ParsedItem
    filters: list[Filter]
    base: BaseFilters
    unmatched: list[str]


def _default_min(value: float | None, percent: int) -> float | None:
    if value is None or value <= 0:
        return None
    v = value * percent / 100
    return float(math.floor(v)) if float(value).is_integer() else round(v, 2)


def _res_elements(template: str) -> set[str]:
    m = _RES_RE.match(template)
    if not m:
        return set()
    words = m.group(1)
    if "all Elemental" in words:
        return set(ELEMENTS)
    return {p.strip() for p in re.split(r",| and ", words)} & {*ELEMENTS, "Chaos"}


_SINGLE = {"# to maximum Life": "pseudo_total_life", "# to maximum Mana": "pseudo_total_mana",
           "# to maximum Energy Shield": "pseudo_total_energy_shield",
           "# to Strength": "pseudo_total_strength", "# to Dexterity": "pseudo_total_dexterity",
           "# to Intelligence": "pseudo_total_intelligence"}
_LABEL = {"pseudo_total_elemental_resistance": "#% total Elemental Resistance",
          "pseudo_total_resistance": "#% total Resistance",
          "pseudo_total_life": "# total maximum Life", "pseudo_total_mana": "# total maximum Mana",
          "pseudo_total_energy_shield": "# total maximum Energy Shield",
          "pseudo_total_strength": "# total Strength", "pseudo_total_dexterity": "# total Dexterity",
          "pseudo_total_intelligence": "# total Intelligence"}


def _pseudo_sums(mods: list[ModLine]) -> dict[str, tuple[float, list[int]]]:
    sums: dict[str, list] = {}

    def add(name, amount, idx):
        s = sums.setdefault(name, [0.0, []])
        s[0] += amount
        s[1].append(idx)

    for i, m in enumerate(mods):
        if m.kind not in ("explicit", "implicit", "fractured", "crafted", "desecrated", "rune") \
                or m.value is None:
            continue
        els = _res_elements(m.template)
        if els:
            ele = len(els & set(ELEMENTS))
            if ele:
                add("pseudo_total_elemental_resistance", m.value * ele, i)
            add("pseudo_total_resistance", m.value * len(els), i)
        name = _SINGLE.get(m.template)
        if name:
            add(name, m.value, i)
    return {k: (v[0], v[1]) for k, v in sums.items()}


def build_search(item: ParsedItem, data: TradeData, min_percent: int = 90) -> Search:
    filters: list[Filter] = []
    unmatched: list[str] = []
    mod_filters: list[Filter | None] = []
    for m in item.mods:
        m.stat_id = data.lookup(m.kind, m.template, item.item_class)
        if not m.stat_id:
            unmatched.append(m.raw)
            mod_filters.append(None)
            continue
        value = m.value
        f = Filter(stat_id=m.stat_id, label=m.raw, kind=m.kind, value=value, tier=m.tier,
                   min=_default_min(value, min_percent))
        if value is not None and value < 0:
            f.max = value
        # Strong rolls and special mods are worth searching on; the rest start switched off.
        f.enabled = item.rarity != "Unique" and (
            m.kind in ("fractured", "desecrated") or (m.tier is not None and m.tier <= 2))
        mod_filters.append(f)

    pseudo: list[Filter] = []
    sums = _pseudo_sums(item.mods)
    ele_parts = set(sums.get("pseudo_total_elemental_resistance", (0, []))[1])
    for name, (total, idxs) in sums.items():
        sid = data.pseudo_id(name)
        if not sid or len(idxs) < 2:
            continue
        if name == "pseudo_total_resistance" and set(idxs) == ele_parts:
            continue   # no chaos resistance: same as total Elemental Resistance
        total = int(total) if float(total).is_integer() else round(total, 2)
        label = _LABEL.get(name, name).replace("#", f"{total:g}")
        pseudo.append(Filter(stat_id=sid, label=label, kind="pseudo", value=total,
                             enabled=item.rarity != "Unique", min=_default_min(total, min_percent),
                             parts=idxs))
    covered = {i for p in pseudo if p.enabled for i in p.parts}
    for i, f in enumerate(mod_filters):
        if f is not None and i in covered:
            f.enabled = False
    rows_mods = [f for f in mod_filters if f is not None]
    if rows_mods and not any(f.enabled for f in rows_mods + pseudo) and item.rarity in ("Rare", "Magic"):
        for f in sorted((f for f in rows_mods if f.kind == "explicit"), key=lambda f: f.tier or 99)[:2]:
            f.enabled = True
    filters = pseudo + rows_mods

    # An unidentified unique shows only its base type: searching name=base would match nothing.
    unique_name = item.name if item.rarity == "Unique" and item.name != item.base else ""
    base = BaseFilters(use_base=True, base=item.base, name=unique_name,
                       rarity=item.rarity, ilvl=item.ilvl,
                       use_ilvl=False, corrupted="yes" if item.corrupted else "no")
    if item.rarity in ("Currency", "Gem", "Normal") and not item.mods:
        base.corrupted = "any"
    return Search(item=item, filters=filters, base=base, unmatched=unmatched)


def _num(v: float):
    return int(v) if float(v).is_integer() else v


def build_query(base: BaseFilters, filters: list[Filter], online_only: bool) -> dict:
    q: dict = {"status": {"option": "online" if online_only else "any"}}
    if base.use_base and base.base:
        q["type"] = base.base
        if base.name:
            q["name"] = base.name
    stat_filters = []
    for f in filters:
        if not f.enabled:
            continue
        value = {}
        if f.min is not None:
            value["min"] = _num(f.min)
        if f.max is not None:
            value["max"] = _num(f.max)
        stat_filters.append({"id": f.stat_id, "value": value, "disabled": False})
    q["stats"] = [{"type": "and", "filters": stat_filters}]
    flt: dict = {}
    type_filters: dict = {}
    if base.rarity in ("Rare", "Magic") and base.use_base:
        type_filters["rarity"] = {"option": "nonunique"}
    elif base.rarity == "Unique" and base.use_base and not base.name:
        type_filters["rarity"] = {"option": "unique"}     # unidentified: any unique on this base
    if base.use_ilvl and base.ilvl:
        type_filters["ilvl"] = {"min": base.ilvl}
    if type_filters:
        flt["type_filters"] = {"filters": type_filters}
    if base.corrupted in ("yes", "no"):
        flt["misc_filters"] = {"filters": {"corrupted": {"option": "true" if base.corrupted == "yes" else "false"}}}
    if flt:
        q["filters"] = flt
    return {"query": q, "sort": {"price": "asc"}}
