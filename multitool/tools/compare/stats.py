"""Read an item's base properties and mods from its copied text, and diff two items.

Weapon and armour properties in the copied text already include the item's local mods and
quality (the game marks them "(augmented)"), so DPS is worked out from those lines, and the
local mods themselves are left out of the mod diff to avoid counting them twice. An item
without those lines (a build's gear lists only some stats) keeps its local mods in the diff.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from multitool.tools.economy.itemparse import parse
from multitool.tools.economy.query import ELEMENTS
from multitool.tools.economy.tradedata import GLOBAL_CLASSES

DAMAGE_TYPES = ("Physical", "Fire", "Cold", "Lightning", "Chaos")

# (property, unit, decimals). Order is the display order.
PROPERTIES = [
    ("Armour", "", 0), ("Evasion Rating", "", 0), ("Energy Shield", "", 0),
    ("Block chance", "%", 0), ("Spirit", "", 0),
    ("Critical Hit Chance", "%", 2), ("Attacks per Second", "", 2), ("Reload Time", "s", 2),
]
LOWER_IS_BETTER = {"Reload Time"}
# Modifiers where a bigger number is worse for you (coloured as a loss when they grow).
LOWER_IS_BETTER_MODS = re.compile(
    r"\bincreased\b.*\b(?:Cost|Costs|Attribute Requirements|Charges used)\b", re.IGNORECASE)
PROPERTY_ALIASES = {"Evasion": "Evasion Rating", "Chance to Block": "Block chance",
                    "Critical Strike Chance": "Critical Hit Chance"}
_PROP_NAMES = [p for p, _, _ in PROPERTIES] + list(PROPERTY_ALIASES)
PROP_RE = re.compile(r"^(%s):\s*([\d.]+)" % "|".join(re.escape(n) for n in _PROP_NAMES))
DAMAGE_RE = re.compile(r"^(Physical|Fire|Cold|Lightning|Chaos) Damage:\s*(.+)$")
ELEMENTAL_RE = re.compile(r"^Elemental Damage:\s*(.+)$")
RANGE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)(?:\s*\(([a-z]+)\))?")

MELEE_CLASSES = {
    "One Hand Maces", "Two Hand Maces", "Quarterstaves", "Spears", "Flails", "Talismans",
    "One Hand Swords", "Two Hand Swords", "One Hand Axes", "Two Hand Axes", "Daggers", "Claws",
}
RANGED_CLASSES = {"Bows", "Crossbows"}
# Wands, staves and sceptres have no attack damage lines, so they never get a DPS figure.
WEAPON_CLASSES = MELEE_CLASSES | RANGED_CLASSES | {"Wands", "Staves", "Sceptres", "Weapons"}
OFFHAND_CLASSES = {"Shields", "Bucklers", "Quivers", "Foci", "Off-hands"}
# Classes whose mods are global (they never change the item's own properties).
JEWELLERY_CLASSES = GLOBAL_CLASSES

# Mods that are folded into the item's own properties on weapons / armour.
_LOCAL_WEAPON = [re.compile(p) for p in (
    r"^Adds # to # (Physical|Fire|Cold|Lightning|Chaos) Damage$",
    r"^#% increased Physical Damage$",
    r"^#% increased Attack Speed$",
    r"^#% increased Critical (Hit|Strike) Chance$",
    r"^#% to Critical (Hit|Strike) Chance$",
)]
_DEF = r"(Armour|Evasion Rating|Evasion|Energy Shield)"
_LOCAL_ARMOUR = [re.compile(p) for p in (
    rf"^#% increased {_DEF}(, {_DEF})*( and {_DEF})?$",
    r"^# to (Armour|Evasion Rating|maximum Energy Shield)$",
    r"^#% increased Block chance$",
    r"^#% to Block chance$",
)]

# Slots: item classes that share an equipment slot, and how many of them you wear.
SLOTS = {"weapon": ("Weapon", 1), "offhand": ("Off-hand", 1), "Rings": ("Ring", 2), "Charms": ("Charm", 3)}
_SLOT_LABELS = {"Helmets": "Helmet", "Body Armours": "Body armour", "Gloves": "Gloves", "Boots": "Boots",
                "Belts": "Belt", "Amulets": "Amulet", "Life Flasks": "Life flask", "Mana Flasks": "Mana flask"}


def slot_for(item_class: str) -> tuple[str, str, int]:
    """(slot key, label, how many are worn) for an item class."""
    if item_class in WEAPON_CLASSES:
        key = "weapon"
    elif item_class in OFFHAND_CLASSES:
        key = "offhand"
    else:
        key = item_class
    if key in SLOTS:
        label, count = SLOTS[key]
    else:
        label, count = _SLOT_LABELS.get(key, key), 1
    return key, label, count


@dataclass
class ItemStats:
    text: str
    item_class: str
    rarity: str
    name: str
    props: dict[str, float] = field(default_factory=dict)
    damage: dict[str, tuple[float, float]] = field(default_factory=dict)   # type -> (min, max)
    mods: dict[str, list[float]] = field(default_factory=dict)             # template -> summed values
    from_build: bool = False    # a build's gear entry: base properties / damage may be missing

    @property
    def slot(self) -> tuple[str, str, int]:
        return slot_for(self.item_class)

    @property
    def is_melee(self) -> bool:
        return self.item_class in MELEE_CLASSES

    def dps(self) -> dict[str, float] | None:
        """Physical / elemental / chaos / total damage per second, from the item's own lines."""
        aps = self.props.get("Attacks per Second", 0.0)
        if not aps or not self.damage:
            return None
        avg = {t: (lo + hi) / 2 for t, (lo, hi) in self.damage.items()}
        phys = avg.get("Physical", 0.0) * aps
        ele = sum(avg.get(t, 0.0) for t in ELEMENTS) * aps
        chaos = avg.get("Chaos", 0.0) * aps
        return {"Total": phys + ele + chaos, "Physical": phys, "Elemental": ele, "Chaos": chaos}


_DEFENCE_PROPS = ("Armour", "Evasion Rating", "Energy Shield", "Block chance")


def _is_local(template: str, stats: "ItemStats") -> bool:
    """Whether the mod is already counted in the item's own property / damage lines. Only when
    the item has those lines: otherwise the mod would vanish from the comparison."""
    if stats.item_class in JEWELLERY_CLASSES:
        return False
    if stats.item_class in WEAPON_CLASSES:
        if not stats.damage and "Attacks per Second" not in stats.props:
            return False
        return any(p.match(template) for p in _LOCAL_WEAPON)
    if not any(p in stats.props for p in _DEFENCE_PROPS):
        return False
    return any(p.match(template) for p in _LOCAL_ARMOUR)


def _add_damage(damage: dict, kind: str, lo: float, hi: float):
    old_lo, old_hi = damage.get(kind, (0.0, 0.0))
    damage[kind] = (old_lo + lo, old_hi + hi)


def read_item(text: str) -> ItemStats | None:
    """Item text as the game copies it, or None if it isn't an item."""
    item = parse(text)
    if item is None:
        return None
    stats = ItemStats(text=text.replace("\r\n", "\n").strip(), item_class=item.item_class,
                      rarity=item.rarity, name=item.title)
    for raw in stats.text.split("\n"):
        line = raw.strip()
        m = DAMAGE_RE.match(line)
        if m:
            for lo, hi, _ in RANGE_RE.findall(m.group(2)):
                _add_damage(stats.damage, m.group(1), float(lo), float(hi))
            continue
        m = ELEMENTAL_RE.match(line)
        if m:
            # PoE1-style "Elemental Damage: 5-10 (augmented), 2-30 (augmented)": the element isn't
            # named, but every part is elemental, which is all DPS needs.
            for i, (lo, hi, tag) in enumerate(RANGE_RE.findall(m.group(1))):
                kind = tag.capitalize() if tag.capitalize() in ELEMENTS else ELEMENTS[i % 3]
                _add_damage(stats.damage, kind, float(lo), float(hi))
            continue
        m = PROP_RE.match(line)
        if m:
            name = PROPERTY_ALIASES.get(m.group(1), m.group(1))
            stats.props.setdefault(name, float(m.group(2).rstrip(".")))
    for mod in item.mods:
        if not mod.values or _is_local(mod.template, stats):
            continue
        have = stats.mods.get(mod.template)
        if have is None or len(have) != len(mod.values):
            stats.mods[mod.template] = list(mod.values)
        else:
            stats.mods[mod.template] = [a + b for a, b in zip(have, mod.values)]
    return stats


# ----- items from a saved build -----
# A build lists gear by slot, not item class; these stand in so the item lands in the right slot
# ("Weapons" and "Off-hands" are any weapon / off-hand, whose exact type the build doesn't say).
BUILD_SLOT_CLASS = {"helmet": "Helmets", "body": "Body Armours", "gloves": "Gloves", "boots": "Boots",
                    "amulet": "Amulets", "leftRing": "Rings", "rightRing": "Rings", "extraRing": "Rings",
                    "belt": "Belts", "charm1": "Charms", "charm2": "Charms", "charm3": "Charms",
                    "mainHand": "Weapons", "offHand": "Off-hands",
                    "flask1": "Life Flasks", "flask2": "Life Flasks"}
GENERIC_CLASSES = {"Weapons", "Off-hands"}


def item_from_build(gear: dict) -> ItemStats | None:
    """A gear entry of a saved build ({slot, name, unique, stats, mods}) as an item to compare against."""
    item_class = BUILD_SLOT_CLASS.get(gear.get("slot", ""))
    name = gear.get("name") or ""
    if not item_class or not name:
        return None
    if item_class == "Life Flasks" and "mana" in name.lower():
        item_class = "Mana Flasks"
    lines = [f"Item Class: {item_class}", f"Rarity: {'Unique' if gear.get('unique') else 'Rare'}"]
    lines += [part.strip() for part in name.split("·") if part.strip()]
    for block in (gear.get("stats") or [], gear.get("mods") or []):
        if block:
            lines += ["--------"] + [str(ln) for ln in block]
    stats = read_item("\n".join(lines))
    if stats is not None:
        stats.from_build = True
    return stats


# ----- comparing -----
@dataclass
class Row:
    label: str          # what changes, e.g. "Total DPS" or "+12 to maximum Life"
    old: str            # value on the equipped item ("" when it has none)
    new: str            # value on the compared item
    delta: float        # > 0 is better for you, < 0 worse, 0 unchanged
    change: str = ""    # the difference, e.g. "+34.8 (+14.2%)"


@dataclass
class Comparison:
    dps: list[Row] = field(default_factory=list)
    properties: list[Row] = field(default_factory=list)
    mods: list[Row] = field(default_factory=list)
    unchanged: int = 0      # mods both items have with the same values


def fmt(v: float, decimals: int = 1) -> str:
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    return f"{v:.{decimals}f}".rstrip("0").rstrip(".")


def signed(v: float, decimals: int = 1) -> str:
    return ("+" if v > 0 else "−" if v < 0 else "±") + fmt(abs(v), decimals)


def _fill(template: str, values: list[float], sign: bool = False) -> str:
    it = iter(values)
    return re.sub("#", lambda _: (signed if sign else fmt)(next(it, 0.0)), template)


def _percent(old: float, new: float) -> str:
    return f" ({signed((new - old) / old * 100)}%)" if old else ""


def _dps_rows(new: ItemStats, old: ItemStats | None) -> list[Row]:
    nd = new.dps()
    if nd is None:
        return []
    # A build's weapon usually has no damage lines: its DPS is unknown, not 0.
    has_old = old is not None and not (old.from_build and old.dps() is None)
    # An equipped item without attack damage (e.g. a wand against a bow) counts as 0 DPS.
    od = (old.dps() if has_old else None) or {}
    rows = []
    for key in ("Total", "Physical", "Elemental", "Chaos"):
        n, o = nd[key], od.get(key, 0.0)
        if key != "Total" and not n and not o:
            continue
        rows.append(Row(label=f"{key} DPS", old=fmt(o) if has_old else "", new=fmt(n), delta=n - o,
                        change=signed(n - o) + _percent(o, n) if has_old else ""))
    return rows


def _property_rows(new: ItemStats, old: ItemStats | None) -> list[Row]:
    rows = []
    if old is not None and old.from_build and not old.props:
        old = None                  # the build lists no base properties for it: unknown, not 0
    old_props = old.props if old is not None else {}
    for name, unit, decimals in PROPERTIES:
        if name not in new.props and name not in old_props:
            continue
        n, o = new.props.get(name, 0.0), old_props.get(name, 0.0)
        better = (o - n) if name in LOWER_IS_BETTER else (n - o)
        rows.append(Row(label=name, old=fmt(o, decimals) + unit if old is not None else "",
                        new=fmt(n, decimals) + unit, delta=better,
                        change=signed(n - o, decimals) + unit if old is not None else ""))
    return rows


def _mod_rows(new: ItemStats, old: ItemStats | None) -> tuple[list[Row], int]:
    old_mods = old.mods if old is not None else {}
    rows, unchanged = [], 0
    for template in list(new.mods) + [t for t in old_mods if t not in new.mods]:
        n = new.mods.get(template)
        o = old_mods.get(template)
        size = len(n or o)
        nv = n if n and len(n) == size else [0.0] * size
        ov = o if o and len(o) == size else [0.0] * size
        diff = [a - b for a, b in zip(nv, ov)]
        if not any(abs(d) > 1e-9 for d in diff):
            unchanged += 1
            continue
        rows.append(Row(label=_fill(template, diff, sign=True),
                        old="–".join(fmt(v) for v in o) if o else "",
                        new="–".join(fmt(v) for v in n) if n else "",
                        delta=-sum(diff) if LOWER_IS_BETTER_MODS.search(template) else sum(diff)))
    rows.sort(key=lambda r: r.delta < 0)     # gains first, then losses (stable: item order kept)
    return rows, unchanged


def compare(new: ItemStats, old: ItemStats | None) -> Comparison:
    """What changes if you swap `old` (equipped; None for an empty slot) for `new`."""
    mods, unchanged = _mod_rows(new, old)
    return Comparison(dps=_dps_rows(new, old), properties=_property_rows(new, old),
                      mods=mods, unchanged=unchanged)
