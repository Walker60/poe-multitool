"""Read a build from a Path of Building (PoE2) export code.

A PoB code is the build's XML, zlib-compressed and base64-encoded with the URL-safe alphabet
('-' and '_' for '+' and '/'). Decoding needs no network. The XML is flattened into the same
dict shape as `mobalytics.parse_document`, so the store and the overlay treat both alike.

PoB only stores passive node ids (naming them needs the tree data), so a stage's passives
show the point count and socketed jewels, not node names. Items and gems carry no icons.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import re
import time
import xml.etree.ElementTree as ET
import zlib

from .mobalytics import SLOTS, BuildError

_CODE_RE = re.compile(r"^[A-Za-z0-9+/_=-]+$")
_MIN_CODE_LEN = 40              # a real code is hundreds of characters; this just rules out words
_MAX_XML = 20 * 1024 * 1024     # guard against a decompression bomb

# PoB slot name -> (Mobalytics slot key, weapon set or 0)
_SLOT_MAP = {"Weapon 1": ("mainHand", 1), "Weapon 2": ("offHand", 1),
             "Weapon 1 Swap": ("mainHand", 2), "Weapon 2 Swap": ("offHand", 2),
             "Helmet": ("helmet", 0), "Body Armour": ("body", 0), "Gloves": ("gloves", 0),
             "Boots": ("boots", 0), "Amulet": ("amulet", 0), "Ring 1": ("leftRing", 0),
             "Ring 2": ("rightRing", 0), "Ring 3": ("extraRing", 0), "Belt": ("belt", 0),
             "Flask 1": ("flask1", 0), "Flask 2": ("flask2", 0), "Charm 1": ("charm1", 0),
             "Charm 2": ("charm2", 0), "Charm 3": ("charm3", 0)}
_SLOT_ORDER = {key: i for i, (key, _label) in enumerate(SLOTS)}
_SLOT_LABEL = dict(SLOTS)
# Item header lines shown as base stats (others, like "Unique ID:", are PoB bookkeeping).
_STAT_KEYS = ("Armour", "Evasion", "Energy Shield", "Spirit", "Ward")
_COLOUR_RE = re.compile(r"\^(?:x[0-9A-Fa-f]{6}|[0-9])")
_TAG_RE = re.compile(r"^\{([^}]*)\}")
# A unique's roll range, "+(80-100) to all Attributes"; PoB keeps the roll in a {range:0.5} tag.
_ROLL_RE = re.compile(r"\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
_DEFAULT_ROLL = 0.5             # PoB's default when an item has no range tag


def _decode(text: str, limit: int = _MAX_XML) -> str | None:
    """A PoB code -> its XML, or None if the text isn't one. With a small `limit` only the
    start of the XML is decompressed (enough to recognise a code)."""
    code = re.sub(r"\s+", "", text or "")
    if len(code) < _MIN_CODE_LEN or not _CODE_RE.match(code):
        return None
    code = code.replace("-", "+").replace("_", "/").rstrip("=")
    try:
        raw = base64.b64decode(code + "=" * (-len(code) % 4), validate=True)
        d = zlib.decompressobj()
        xml = d.decompress(raw, limit)
        if d.unconsumed_tail and limit == _MAX_XML:
            return None
        return xml.decode("utf-8", errors="replace")
    except (binascii.Error, ValueError, zlib.error):
        return None


def looks_like_code(text: str) -> bool:
    """Cheap enough for the GUI thread: only the first kilobyte is decompressed."""
    xml = _decode(text, limit=1024)
    return xml is not None and "<PathOfBuilding" in xml[:500]


def _resolve_rolls(line: str, roll: float) -> str:
    """'+(80-100) to all Attributes' with roll 0.5 -> '+90 to all Attributes'."""
    def pick(m):
        lo, hi = float(m.group(1)), float(m.group(2))
        decimals = max(len(g.partition(".")[2]) for g in m.groups())
        v = round(lo + (hi - lo) * roll, decimals)
        return f"{v:.{decimals}f}" if decimals else str(int(v))
    return _ROLL_RE.sub(pick, line)


def parse_code(text: str) -> dict:
    """A PoB export code -> a build dict (see module docstring)."""
    xml = _decode(text)
    if xml is None:
        raise BuildError("That isn't a Path of Building code. In Path of Building use Import/Export Build → "
                         "Generate, then copy the code.")
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as e:
        raise BuildError(f"That Path of Building code is damaged ({e}).")
    if root.tag == "PathOfBuilding":
        raise BuildError("That's a Path of Exile 1 build. Only Path of Building for PoE2 codes are supported.")
    if root.tag != "PathOfBuilding2":
        raise BuildError("That code doesn't hold a Path of Building build.")
    build = parse_xml(root, re.sub(r"\s+", "", text))
    # The id comes from the build itself, not the code's text: the same build copied with the
    # other base64 alphabet or padding is the same saved build.
    build["slug"] = "pob-" + hashlib.sha1(xml.encode("utf-8")).hexdigest()[:12]
    return build


# ----- parsing -----
def _clean(text: str) -> str:
    return _COLOUR_RE.sub("", text or "").strip()


def _item(text: str) -> dict:
    """A PoB item's text block -> {name, unique, mods, stats, level, runes}."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    rarity = ""
    if lines and lines[0].lower().startswith("rarity:"):
        rarity = lines.pop(0).split(":", 1)[1].strip().upper()
    # rare and unique items have a name line and a base line; normal and magic ones only one
    names = lines[:2] if rarity in ("RARE", "UNIQUE", "RELIC") else lines[:1]
    lines = lines[len(names):]
    name = " · ".join(names)
    has_implicits = any(ln.startswith("Implicits:") for ln in lines)
    selected = ""
    stats, runes, mods, level = [], [], [], ""
    in_mods = not has_implicits
    for ln in lines:
        if not in_mods:
            key, _, value = ln.partition(":")
            value = value.strip()
            if key == "Implicits":
                in_mods = True
            elif key == "LevelReq":
                level = value
            elif key == "Rune":
                runes.append(value)
            elif key == "Selected Variant":
                selected = value
            elif key in _STAT_KEYS and value not in ("", "0"):
                stats.append(f"{key}: {value}")
            continue
        tags = []
        while (m := _TAG_RE.match(ln)):
            tags.append(m.group(1))
            ln = ln[m.end():]
        variants = next((t.split(":", 1)[1] for t in tags if t.startswith("variant:")), None)
        if variants is not None and selected and selected not in variants.split(","):
            continue        # a mod of another version of this unique
        roll = next((t.split(":", 1)[1] for t in tags if t.startswith("range:")), "")
        try:
            roll = min(1.0, max(0.0, float(roll)))
        except ValueError:
            roll = _DEFAULT_ROLL
        ln = _resolve_rolls(ln, roll)
        if ln:
            mods.append(ln)
    return {"name": name, "unique": rarity in ("UNIQUE", "RELIC"), "mods": mods, "stats": stats,
            "level": level, "runes": runes}


def _sets(parent, tag: str) -> list:
    """The named sets under a section; old saves keep a single unnamed set on the section itself."""
    if parent is None:
        return []
    sets = parent.findall(tag)
    return sets or [parent]


def _gear(item_set, items: dict) -> list[dict]:
    slots = []
    for s in item_set.findall("Slot"):
        key, wset = _SLOT_MAP.get(s.get("name", ""), (None, 0))
        text = items.get(s.get("itemId", "0"))
        if key and text:
            slots.append((key, wset, text))
    swap = any(wset == 2 for _k, wset, _t in slots)
    gear = []
    for key, wset, text in sorted(slots, key=lambda x: (_SLOT_ORDER[x[0]], x[1])):
        label = _SLOT_LABEL[key] + (f" (set {wset})" if wset and swap else "")
        it = _item(text)
        if it["name"]:
            gear.append({"slot": key, "label": label, "icon": "", **it})
    return gear


def _is_support(gem) -> bool:
    return gem.get("skillId", "").startswith("Support") or "SupportGem" in gem.get("gemId", "")


def _gems(skill_set) -> list[dict]:
    out = []
    for group in skill_set.findall("Skill"):
        if group.get("enabled", "true") == "false":
            continue
        gems = [g for g in group.findall("Gem") if g.get("enabled", "true") != "false" and g.get("nameSpec")]
        actives = [g for g in gems if not _is_support(g)]
        sups = [{"name": g.get("nameSpec"), "icon": ""} for g in gems if _is_support(g)]
        for i, g in enumerate(actives):
            try:
                level = int(g.get("level") or 0)
            except ValueError:
                level = 0
            out.append({"name": g.get("nameSpec"), "level": level, "icon": "",
                        "supports": sups if i == 0 else [], "weapon_set": None})
    return out


def _passives(spec) -> dict:
    if spec is None:
        return {"points": 0, "notables": [], "ascendancy": [], "jewels": 0}
    nodes = [n for n in (spec.get("nodes") or "").split(",") if n.strip()]
    jewels = [s for s in spec.iter("Socket") if s.get("itemId", "0") not in ("", "0")]
    return {"points": len(nodes), "notables": [], "ascendancy": [], "jewels": len(jewels)}


def _notes(text: str) -> list[dict]:
    out = []
    for ln in (text or "").splitlines():
        ln = _clean(ln)
        if not ln:
            continue
        if ln[:2] in ("- ", "* ", "• "):
            out.append({"t": "li", "text": ln[2:].strip()})
        else:
            out.append({"t": "p", "text": ln})
    return [{"t": "title", "text": "Notes"}] + out if out else []


def _pick(sets: list, i: int):
    return sets[min(i, len(sets) - 1)] if sets else None


def _main_skill(build_el, skill_sets: list, active_set) -> str:
    groups = (active_set if active_set is not None else _pick(skill_sets, 0))
    groups = groups.findall("Skill") if groups is not None else []
    try:
        group = groups[int(build_el.get("mainSocketGroup") or 1) - 1]
    except (ValueError, IndexError):
        return ""
    return next((g.get("nameSpec") for g in group.findall("Gem")
                 if g.get("nameSpec") and not _is_support(g)), "")


def _active(sets: list, parent, attr: str):
    want = parent.get(attr) if parent is not None else None
    return next((s for s in sets if s.get("id") == want), None)


def parse_xml(root, code: str) -> dict:
    build_el = root.find("Build")
    if build_el is None:
        raise BuildError("That Path of Building code has no build in it.")
    tree, skills, items_el = root.find("Tree"), root.find("Skills"), root.find("Items")
    specs = tree.findall("Spec") if tree is not None else []
    skill_sets = _sets(skills, "SkillSet")
    item_sets = _sets(items_el, "ItemSet")
    items = {i.get("id"): i.text or "" for i in (items_el.findall("Item") if items_el is not None else [])}

    # One stage per tree / skill set / item set: PoB guides usually keep one of each per stage
    # ("Act 1", "Act 3", "Endgame"…). A section with fewer sets reuses its last one.
    count = max(len(specs), len(skill_sets), len(item_sets), 1)
    variants = []
    for i in range(count):
        spec, ss, its = _pick(specs, i), _pick(skill_sets, i), _pick(item_sets, i)
        # take the title from a section that has a set for every stage
        title = next((t for sets in (specs, item_sets, skill_sets) if len(sets) == count
                      for t in [(sets[i].get("title") or "").strip()] if t), "")
        variants.append({"id": str(i + 1), "title": title or (f"Stage {i + 1}" if count > 1 else "Build"),
                         "description": [],
                         "gear": _gear(its, items) if its is not None else [],
                         "gems": _gems(ss) if ss is not None else [],
                         "passives": _passives(spec),
                         "notes": {"equipment": [], "gems": [], "tree": []}})

    cls = build_el.get("className") or ""
    asc = build_el.get("ascendClassName") or ""
    if asc == "None":
        asc = ""
    main = _main_skill(build_el, skill_sets, _active(skill_sets, skills, "activeSkillSet"))
    who = asc or cls
    name = f"{main} {who}".strip() if main else (f"{who} build" if who else "Path of Building build")
    level = build_el.get("level") or ""
    notes = root.find("Notes")
    return {"slug": "pob-" + hashlib.sha1(code.encode()).hexdigest()[:12], "url": "", "name": name,
            "author": "Path of Building", "class": cls, "ascendancy": asc,
            "tags": [f"Level {level}"] if level else [], "updated": "", "fetched": int(time.time()),
            "overview": _notes(notes.text if notes is not None else ""), "variants": variants, "pob": code}
