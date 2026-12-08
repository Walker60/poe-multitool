"""Regex generation for the PoE2 stash/vendor search box.

A Python port of the generators behind poe2.re (vendor, waystone, tablet, relic), so the
strings match what that site produces for the same options. Pure functions, no Qt.

Selected modifiers are dicts {"id": ..., "value": int | None}; they are resolved against the
mod lists from moddata (each mod: {"id", "name", "regex", "ranges"}).
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable

SEARCH_LIMIT = 250  # characters the in-game search box accepts


# ---------------------------------------------------------------- number helpers
def _num_str(v: Any) -> str:
    """JS-style number to string (25.0 -> '25')."""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _digits(s: str) -> list[str]:
    return re.findall(r"\d", s)


def to_int(v: Any, default: int = 0) -> int:
    """Lenient int() for text-box values: '' / None / junk -> default."""
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _one_range(lo: int, hi: int) -> str:
    """One digit in lo..hi, with '.' for any digit."""
    if lo == hi:
        return str(lo)
    if lo == 0 and hi == 9:
        return "."
    return f"[{lo}-{hi}]"


def _two_digit_ranges(lo: int, hi: int) -> list[str]:
    n, r = divmod(lo, 10)
    i, a = divmod(hi, 10)
    if n == i:
        if r == a:
            return [f"{n}{r}"]
        return [f"{n}." if r == 0 and a == 9 else f"{n}[{r}-{a}]"]
    out = []
    if r != 0:
        out.append(f"{n}9" if r == 9 else f"{n}[{r}-9]")
    s = n if r == 0 else n + 1
    c = i if a == 9 else i - 1
    if s <= c:
        out.append(f"{s}." if s == c else f"[{s}-{c}].")
    if a != 9:
        out.append(f"{i}0" if a == 0 else f"{i}[0-{a}]")
    return out


def _bounded(value: str, maximum: str, round10: bool) -> str:
    """Regex for value..maximum (both at most two digits); '' if not expressible."""
    vd, md = _digits(value), _digits(maximum)
    if not vd or not md or len(vd) > 2 or len(md) > 2:
        return ""
    a, o = int("".join(vd)), int("".join(md))
    if round10:
        # Round the minimum down and the maximum up, so no roll in value..maximum is excluded.
        a, o = a // 10 * 10, min(99, o // 10 * 10 + 9)
    if a < 0 or o > 99 or o < a:
        return ""
    parts = []
    if a <= 9:
        parts.append(_one_range(a, min(o, 9)))
    if o >= 10:
        parts.extend(_two_digit_ranges(max(a, 10), o))
    return f"({'|'.join(parts)})" if len(parts) > 1 else parts[0]


def _hundreds(e: int) -> str:
    s = str(e)
    n, r, i = s[0], s[1], s[2]
    a, o = int(n), int(r)
    if r == "0" and i == "0":
        return f"{n}.." if a == 9 else f"[{n}-9].."
    if i == "0":
        body = f"{n}9." if r == "9" else f"{n}[{r}-9]."
    elif r == "0":
        body = f"{n}(0[{i}-9]|[1-9].)"
    elif r == "9" and i == "9":
        body = f"{n}99"
    elif r == "9":
        body = f"{n}9[{i}-9]"
    else:
        body = f"{n}({r}[{i}-9]|[{o + 1}-9].)"
    return body if a == 9 else f"({body}|[{a + 1}-9]..)"


def at_least(value: str, round10: bool) -> str:
    """Regex matching numbers >= value ('.' is any digit). '' when value is empty/zero."""
    d = _digits(str(value))
    if not d:
        return ""
    r = int("".join(d))
    if round10:
        r = r // 10 * 10
    if r == 0:
        return "." if round10 and len(d) == 1 else ""
    if r >= 1000:
        # Beyond the site's helpers: same-length numbers >= r, or any longer number.
        s = str(r)
        parts = _digit_ranges(s, "9" * len(s)) + [f"\\d{{{len(s) + 1},}}"]
        return f"({'|'.join(parts)})"
    if r >= 100:
        return _hundreds(r)
    if r > 9:
        s = str(r)
        t, n = s[0], s[1]
        if n == "0":
            return f"([{t}-9].|\\d..)"
        if t == "9":
            return f"({t}[{n}-9]|\\d..)"
        return f"({t}[{n}-9]|[{int(t) + 1}-9].|\\d..)"
    return f"([{r}-9]|\\d..?)"


def mod_value_regex(value: str, maximum: str, round10: bool) -> str:
    inner = _bounded(value, maximum, round10) or at_least(value, round10)
    return inner.replace(".", "\\d") + "\\("


# ---------------------------------------------------------------- modifiers
def value_position(mod: dict) -> str | None:
    """Whether the mod's regex sits 'before' or 'after' its first number, else None."""
    name = mod["name"]
    t = name.find("#")
    if t == -1:
        return None
    try:
        m = re.search(mod["regex"], name.replace("#", "0"), re.I)
    except re.error:
        return None
    if not m:
        return None
    if m.end() <= t:
        return "before"
    if m.start() > t:
        return "after"
    return None


def accepts_value(mod: dict) -> bool:
    rng = mod.get("ranges") or []
    return (bool(rng) and len(rng[0]) >= 2 and all(float(x).is_integer() for x in rng[0])
            and value_position(mod) is not None)


def roll_bounds(mod: dict) -> tuple[Any, Any]:
    """(low, high) of the first roll range. Some ranges are stored high-first, e.g. [50, 20]."""
    rng = mod["ranges"][0][:2]
    return min(rng), max(rng)


def mod_regex(mod: dict, value: int | None, round10: bool) -> str:
    pos = value_position(mod)
    if value is None or not pos or not mod.get("ranges"):
        return mod["regex"]
    r = mod_value_regex(_num_str(value), _num_str(roll_bounds(mod)[1]), round10)
    return f"{mod['regex']}.*{r}" if pos == "before" else f"{r}.*{mod['regex']}"


def _selected(selection: Iterable[dict], mods: dict[Any, dict], round10: bool) -> list[str]:
    out = []
    for sel in selection or []:
        mod = mods.get(sel.get("id"))
        if mod:
            out.append(mod_regex(mod, sel.get("value"), round10))
    return out


def _join(parts: Iterable[str | None]) -> str:
    return " ".join(p for p in parts if p).strip()


def _with_custom(regex: str, cfg: dict) -> str:
    return _join([regex, (cfg.get("custom") or "").strip()])


# ---------------------------------------------------------------- shared pieces
_RARITY_NMR = (("n", "normal"), ("m", "magic"), ("r", "rare"))
_RARITY_RMN = (("r", "rare"), ("m", "magic"), ("n", "normal"))  # vendor's order on the site


def _rarity_term(flags: dict, order=_RARITY_NMR) -> str | None:
    """'y: r' / 'y: (m|r)' for some (not none or all) of normal/magic/rare."""
    picks = [c for c, key in order if flags.get(key)]
    if len(picks) in (0, 3):
        return None
    return f"y: {picks[0]}" if len(picks) == 1 else f"y: ({'|'.join(picks)})"


def _rarity(r: dict) -> str | None:
    t = _rarity_term(r)
    return f'"{t}"' if t else None


def _digit_set(nums: list[int]) -> str:
    if len(nums) <= 1:
        return "".join(map(str, nums))
    if len(nums) > 2:
        return f"[{nums[0]}-{nums[-1]}]"
    return f"[{''.join(map(str, nums))}]"


def _price_bounds(lo: str, hi: str):
    try:
        n = 0 if str(lo).strip() == "" else float(lo)
        r = 999 if str(hi).strip() == "" else float(hi)
    except ValueError:
        return None
    if not (n.is_integer() and r.is_integer()):
        return None
    n, r = int(n), int(r)
    return max(0, min(999, min(n, r))), max(0, min(999, max(n, r)))


def _price_shortcut(i: int, a: int) -> str:
    return {(0, 9): "\\d", (0, 99): "[1-9]?\\d", (1, 99): "[1-9]\\d?",
            (0, 999): "(0|[1-9]\\d{0,2})", (1, 999): "[1-9]\\d{0,2}"}.get((i, a), "")


def _digit_ranges(e: str, t: str) -> list[str]:
    if e == t:
        return [e]
    n = 0
    while e[n] == t[n]:
        n += 1
    prefix, i, a, o = e[:n], int(e[n]), int(t[n]), len(e) - n - 1
    out = []
    c = e[n + 1:]
    low_tail = any(ch != "0" for ch in c)
    if low_tail:
        out += [f"{prefix}{i}{x}" for x in _digit_ranges(c, "9" * o)]
    u = t[n + 1:]
    high_tail = any(ch != "9" for ch in u)
    f, p = i + int(low_tail), a - int(high_tail)
    if f <= p:
        mid = str(f) if f == p else ("\\d" if f == 0 and p == 9 else f"[{f}-{p}]")
        out.append(prefix + mid + "\\d" * o)
    if high_tail:
        out += [f"{prefix}{a}{x}" for x in _digit_ranges("0" * o, u)]
    return out


def price_regex(price: dict | None) -> str | None:
    """Matches listed prices (e.g. '~price 5 exalted') between min and max."""
    if not price or not price.get("enabled"):
        return None
    b = _price_bounds(price.get("min", "0"), price.get("max", "999"))
    if not b:
        return None
    i, a = b
    cur = price.get("currency", "exalted")
    short = _price_shortcut(i, a)
    if short:
        return f'"\\s{short} {cur}"'
    parts: list[str] = []
    for digits in (1, 2, 3):
        lo_d, hi_d = (0 if digits == 1 else 10 ** (digits - 1)), 10 ** digits - 1
        lo, hi = max(i, lo_d), min(a, hi_d)
        if lo <= hi:
            parts += _digit_ranges(str(lo), str(hi))
    body = parts[0] if len(parts) == 1 else f"({'|'.join(parts)})"
    return f'"\\s{body} {cur}"'


# ---------------------------------------------------------------- relic
def relic(cfg: dict, mods: dict) -> str:
    groups = [g for g in ("|".join(_selected(cfg.get("prefixes"), mods, False)),
                          "|".join(_selected(cfg.get("suffixes"), mods, False))) if g]
    if not groups:
        out = ""
    elif cfg.get("match", "any") == "any":
        out = f'"{"|".join(groups)}"'
    else:
        out = " ".join(f'"{g}"' for g in groups)
    return _with_custom(out, cfg)


# ---------------------------------------------------------------- tablet
TABLET_TYPES = [("irradiated", "Irradiated", "rra"), ("ritual", "Ritual", "tual"),
                ("delirium", "Delirium", "liri"), ("breach", "Breach", "eac"),
                ("abyss", "Abyss", "byss"), ("temple", "Temple", "empl"),
                ("overseer", "Overseer", "eer"), ("expedition", "Expedition", "xped")]


def _tablet_type(types: dict) -> str | None:
    picks = [frag for key, _, frag in TABLET_TYPES if types.get(key)]
    if len(picks) in (0, len(TABLET_TYPES)):
        return None
    t = "|".join(picks)
    return f'"{t}"' if len(picks) == 1 else f'"({t})"'


def _uses_remaining(n: int) -> str | None:
    if n < 1 or n > 18:
        return None
    if n < 10:
        body = f"({'9' if n == 9 else f'[{n}-9]'}|1[0-8])"
    else:
        body = f"(1[{n % 10}-8])"
    return f'"{body} us"'


def tablet(cfg: dict, mods: dict) -> str:
    aff = _selected(cfg.get("affixes"), mods, bool(cfg.get("round10")))
    if not aff:
        aff_parts = []
    elif cfg.get("match", "any") == "all":
        aff_parts = [f'"{a}"' for a in aff]
    else:
        aff_parts = [f'"{"|".join(aff)}"']
    uses = _uses_remaining(int(cfg.get("uses_min", 10))) if cfg.get("uses_enabled") else None
    return _with_custom(_join([_rarity(cfg.get("rarity", {})), _tablet_type(cfg.get("types", {})),
                               uses, *aff_parts, price_regex(cfg.get("price"))]), cfg)


# ---------------------------------------------------------------- waystone
def _tier(lo: int, hi: int) -> str | None:
    # A blank (0) minimum means tier 1, a blank maximum tier 16.
    lo, t = max(lo, 1), (16 if hi <= 0 else min(hi, 16))
    if lo > t or (lo == 1 and t == 16):
        return None
    low = list(range(lo, min(10, t + 1)))
    high = list(range(max(10, lo), t + 1))
    a = _digit_set(low)
    o = "".join(map(str, high)) if len(high) <= 1 else "1[" + "".join(str(x)[1] for x in high) + "]"
    alts = [x for x in (a, o) if x]
    if not alts:
        return None
    s = alts[0] if len(alts) == 1 else f"({'|'.join(alts)})"
    return f'"er {s}\\)"'   # matches "Waystone (Tier 12)"


def _revives(lo: int, hi: int) -> str | None:
    if lo > hi or lo < 0 or hi < 0 or (lo <= 0 and hi == 6):
        return None
    s = _digit_set(list(range(lo, hi + 1)))
    return f'"le: {s}"' if s else None


WAYSTONE_STATS = [("item_rarity", "Item rarity (IIR)", "m rar.*"),
                  ("pack_size", "Pack size", "k s.*"),
                  ("monster_rarity", "Monster rarity", "r rar.*"),
                  ("monster_effectiveness", "Monster effectiveness", "r ef.*"),
                  ("drop_chance", "Waystone drop chance", "p c.*")]
_WAYSTONE_STAT_ORDER = ["item_rarity", "drop_chance", "monster_effectiveness", "monster_rarity", "pack_size"]


def waystone(cfg: dict, mods: dict) -> str:
    r10 = bool(cfg.get("round10"))
    tier = cfg.get("tier", [1, 16])
    rev = cfg.get("revives", [0, 6])
    wanted = _selected(cfg.get("wanted"), mods, r10)
    if not wanted:
        wanted_part = None
    elif cfg.get("wanted_match", "any") == "any":
        wanted_part = f'"{"|".join(wanted)}"'
    else:
        wanted_part = " ".join(f'"{w}"' for w in wanted)
    unwanted = "|".join(_selected(cfg.get("unwanted"), mods, r10))
    state = []
    if cfg.get("delirious"):
        state.append("delir")
    if cfg.get("corrupted") and not cfg.get("uncorrupted"):
        state.append("corr")
    elif cfg.get("uncorrupted") and not cfg.get("corrupted"):
        state.append("!corr")
    frags = {key: frag for key, _, frag in WAYSTONE_STATS}
    stats = []
    for key in _WAYSTONE_STAT_ORDER:
        t = at_least(str(cfg.get(key) or ""), r10)
        if t:
            stats.append(f'"{frags[key]}{t}%"')
    return _with_custom(_join([_rarity(cfg.get("rarity", {})), _tier(int(tier[0]), int(tier[1])),
                               _revives(int(rev[0]), int(rev[1])), wanted_part,
                               f'"!{unwanted}"' if unwanted else None, " ".join(state), *stats,
                               price_regex(cfg.get("price"))]), cfg)


# ---------------------------------------------------------------- vendor
# (key, label) per card/section, in the site's layout order.
VENDOR_CARDS: list[tuple[str, list[tuple[str | None, list[tuple[str, str]]]]]] = [
    ("Item property & attributes", [
        (None, [("quality", "Quality"), ("sockets", "Sockets"), ("attack_speed", "Attack speed"),
                ("cast_speed", "Cast speed")]),
        ("Movement speed", [("move30", "Movement speed (30%)"), ("move25", "Movement speed (25%)"),
                            ("move20", "Movement speed (20%)"), ("move15", "Movement speed (15%)"),
                            ("move10", "Movement speed (10%)")]),
        ("Resistances", [("res_fire", "Fire resistance"), ("res_cold", "Cold resistance"),
                         ("res_lightning", "Lightning resistance"), ("res_chaos", "Chaos resistance")]),
    ]),
    ("Item modifiers", [
        (None, [("physical", "Physical damage"), ("spell_damage", "Spell damage"),
                ("elemental", "Elemental damage"), ("cold_damage", "Cold damage"),
                ("fire_damage", "Fire damage"), ("lightning_damage", "Lightning damage"),
                ("chaos_damage", "Chaos damage"), ("spirit", "+# Spirit"),
                ("rarity", "Increased Rarity"), ("max_life", "Maximum Life"),
                ("max_mana", "Maximum Mana")]),
        ("Item modifiers (skill)", [
            ("skill_any", "+# to level of skills (any)"),
            ("skill_minion", "+# to level of minion skills"),
            ("skill_melee", "+# to level of melee skills"),
            ("skill_spell", "+# to level of all spell skills"),
            ("skill_fire", "+# to level of fire spell skills"),
            ("skill_cold", "+# to level of cold spell skills"),
            ("skill_lightning", "+# to level of lightning spell skills"),
            ("skill_chaos", "+# to level of chaos spell skills"),
            ("skill_physical", "+# to level of physical spell skills"),
            ("skill_projectile", "+# to level of projectile skills")]),
        ("Item modifiers (attributes)", [("strength", "Strength"), ("intelligence", "Intelligence"),
                                         ("dexterity", "Dexterity")]),
    ]),
    ("Levels & rarity", [
        ("Item rarity", [("rare", "Rare"), ("magic", "Magic"), ("normal", "Normal")]),
    ]),
    ("Item class", [
        ("Jewellery", [("amulets", "Amulets"), ("rings", "Rings"), ("belts", "Belts")]),
        ("1H weapons", [("wands", "Wands"), ("one_hand_maces", "One Hand Maces"),
                        ("sceptres", "Sceptres")]),
        ("2H weapons", [("bows", "Bows"), ("staves", "Staves"), ("two_hand_maces", "Two Hand Maces"),
                        ("quarterstaves", "Quarterstaves"), ("spears", "Spears"),
                        ("crossbows", "Crossbows"), ("talisman", "Talisman")]),
        ("Equipment", [("gloves", "Gloves"), ("boots", "Boots"), ("body_armours", "Body Armours"),
                       ("helmets", "Helmets")]),
        ("Offhand", [("quivers", "Quivers"), ("foci", "Foci"), ("shields", "Shields"),
                     ("bucklers", "Bucklers")]),
    ]),
]

_SKILLS = [("skill_any", "^\\+.*ills$"), ("skill_minion", "^\\+.*ion skills$"),
           ("skill_melee", "^\\+.*ee skills$"), ("skill_spell", "^\\+.*all sp.*ls$"),
           ("skill_fire", "^\\+.*re sp.*ls$"), ("skill_cold", "^\\+.*ld sp.*ls$"),
           ("skill_lightning", "^\\+.*ng sp.*ls$"), ("skill_chaos", "^\\+.*os sp.*ls$"),
           ("skill_physical", "^\\+.*al sp.*ls$"), ("skill_projectile", "^\\+.*ile skills$")]
_CLASSES = [("amulets", "am"), ("rings", "ri"), ("belts", "be"), ("wands", "wa"),
            ("one_hand_maces", "on"), ("sceptres", "sc"), ("bows", "bow"), ("staves", "st"),
            ("two_hand_maces", "tw"), ("quarterstaves", "qua"), ("spears", "spe"),
            ("crossbows", "cr"), ("talisman", "tali"), ("gloves", "gl"), ("boots", "boo"),
            ("body_armours", "bod"), ("helmets", "he"), ("quivers", "qui"), ("foci", "fo"),
            ("shields", "sh"), ("bucklers", "bu")]


def _small_range(e: int, t: int) -> str:
    return "" if e > t else _one_range(e, t).replace(".", "\\d")


def level_regex(lo: int, hi: int, prefix: str) -> str | None:
    if (lo == 0 and hi == 0) or (hi > 0 and lo > hi):
        return None
    r = max(99, lo) if hi == 0 else hi  # blank max: up to 99, or exactly lo when lo is 100
    if lo == 0 and r == 99:
        return f"{prefix}(\\d{{1,2}})\\b"
    if lo > 0 and lo == r:
        return f"{prefix}({lo})\\b"
    first = _small_range(lo, min(9, r)) if lo <= 9 else ""
    a = math.floor(min(max(lo, 10), r) / 10)
    o = math.floor(r / 10)
    s = [first] if first else []
    if r >= 10 and a <= o:  # (r <= 9 is fully covered by `first`)
        if a == o:
            s.append(f"{a}[{lo % 10 if lo > 9 else 0}-{r % 10}]")
        else:
            if a * 10 < lo <= a * 10 + 9:
                s.append(f"{a}[{lo % 10}-9]")
            elif lo <= a * 10:
                s.append(f"{a}\\d")
            if o > a + 1:
                s.append(f"[{a + 1}-{o - 1}]\\d")
            s.append(f"{o}[0-{r % 10}]" if r % 10 > 0 else f"{o}0")
    return f"{prefix}({'|'.join(s)})\\b"


def _alt(parts: list[str], suffix: str = "", prefix: str = "") -> str | None:
    """'<prefix>a<suffix>' or '<prefix>(a|b)<suffix>'; None for no parts."""
    if not parts:
        return None
    body = parts[0] if len(parts) == 1 else f"({'|'.join(parts)})"
    return f"{prefix}{body}{suffix}"


def _level_terms(g: dict) -> list[str | None]:
    il, cl = g.get("item_level", [0, 0]), g.get("char_level", [0, 0])
    return [level_regex(to_int(il[0]), to_int(il[1]), "m level: "),
            level_regex(to_int(cl[0]), to_int(cl[1]), "s: level ")]


def _movement_term(g: dict) -> str | None:
    tens = [v for v, k in (("30", "move30"), ("20", "move20"), ("10", "move10")) if g.get(k)]
    fives = [v for v, k in (("25", "move25"), ("15", "move15")) if g.get(k)]
    count = len(tens) + len(fives)
    if count == 0:
        return None
    if count == 1:
        return f"{(tens + fives)[0]}% i.+mov"
    if count == 5:
        return "\\d+% i.+mov"
    alts = [f"[{''.join(x[0] for x in tens)}]0" if len(tens) > 1 else "|".join(tens),
            f"[{''.join(x[0] for x in fives)}]5" if len(fives) > 1 else "|".join(fives)]
    return f"({'|'.join(a for a in alts if a)})% i.+mov"


def _modifier_terms(g: dict) -> list[str]:
    terms = []
    if g.get("elemental"):
        ele = "[cfl]"
    else:
        ele = "|".join(c for c, k in (("co", "cold_damage"), ("ch", "chaos_damage"),
                                      ("f", "fire_damage"), ("l", "lightning_damage")) if g.get(k))
    ele_g = f"({ele})" if "|" in ele else ele
    attrs = "|".join(c for c, k in (("str", "strength"), ("d", "dexterity"), ("int", "intelligence"))
                     if g.get(k))
    if g.get("physical"):
        terms.append("ph.*da")
    if g.get("spell_damage"):
        terms.append("ell.*ge$")
    if ele:
        terms.append(f"\\d {ele_g}.+da")
    terms += [rx for k, rx in _SKILLS if g.get(k)]
    for k, rx in (("spirit", "o sp"), ("rarity", "d rari"), ("attack_speed", "ck spe"),
                  ("cast_speed", "st spe"), ("max_life", "\\d.+m life"), ("max_mana", "\\d.+mana")):
        if g.get(k):
            terms.append(rx)
    if attrs:
        terms.append(f"o (all a|{attrs})")
    return terms


def vendor_group_terms(g: dict) -> list[str]:
    terms: list[str | None] = []
    if g.get("quality"):
        terms.append("y: \\+")
    if g.get("sockets"):
        terms.append("ts: S")
    terms.append(_rarity_term(g, _RARITY_RMN))
    terms += _level_terms(g)
    terms.append(_alt([c for c, k in (("re", "res_fire"), ("ld", "res_cold"), ("ng", "res_lightning"),
                                      ("os", "res_chaos")) if g.get(k)], " res"))
    terms.append(_movement_term(g))
    terms += _modifier_terms(g)
    terms.append(_alt([c for k, c in _CLASSES if g.get(k)], prefix="s: "))
    return [t for t in terms if t]


def vendor_group(g: dict) -> str:
    t = vendor_group_terms(g)
    if not t:
        return ""
    if g.get("condition", "OR") == "OR":
        return f'"{"|".join(t)}"'
    return " ".join(f'"{x}"' for x in t)


def vendor(cfg: dict, _mods: dict | None = None) -> str:
    return _with_custom(_join(vendor_group(g) for g in cfg.get("groups", [])), cfg)


# ---------------------------------------------------------------- defaults
def default_config(kind: str) -> dict:
    base = {"custom": ""}
    if kind == "vendor":
        return {**base, "groups": [new_vendor_group()]}
    if kind == "waystone":
        return {**base, "tier": [1, 16], "revives": [0, 6], "rarity": {}, "corrupted": False,
                "uncorrupted": False, "delirious": False, "round10": False, "wanted_match": "any",
                "wanted": [], "unwanted": [], **{k: "" for k, _, _ in WAYSTONE_STATS},
                "price": default_price()}
    if kind == "tablet":
        return {**base, "rarity": {}, "types": {}, "uses_enabled": False, "uses_min": 10,
                "round10": False, "match": "any", "affixes": [], "price": default_price()}
    if kind == "relic":
        return {**base, "match": "any", "prefixes": [], "suffixes": []}
    raise ValueError(kind)


def new_vendor_group() -> dict:
    return {"condition": "OR", "item_level": [0, 0], "char_level": [0, 0]}


def default_price() -> dict:
    return {"enabled": False, "min": "0", "max": "999", "currency": "exalted"}


GENERATORS = {"vendor": vendor, "waystone": waystone, "tablet": tablet, "relic": relic}


def generate(kind: str, cfg: dict, mods: dict | None = None) -> str:
    return GENERATORS[kind](cfg, mods or {})
