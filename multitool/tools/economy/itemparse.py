"""Parse the text PoE2 copies for an item (Ctrl+C, or Ctrl+Alt+C with ranges and tiers)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .tradedata import normalise

SEP = "--------"
SUFFIX_KIND = {"implicit": "implicit", "rune": "rune", "enchant": "enchant", "crafted": "crafted",
               "fractured": "fractured", "desecrated": "desecrated"}
RANGE_RE = re.compile(r"(-?\d+(?:\.\d+)?)\((-?\d+(?:\.\d+)?)-(-?\d+(?:\.\d+)?)\)")
SUFFIX_RE = re.compile(r"\s*\((implicit|rune|enchant|crafted|fractured|desecrated)\)\s*$", re.I)
PROPERTY_RE = re.compile(r"^[A-Za-z][A-Za-z '\-]{0,40}:\s")
SKIP_LINES = {"corrupted", "unidentified", "mirrored", "unmodifiable", "split"}


@dataclass
class ModLine:
    raw: str
    template: str                 # '#% to Cold Resistance'
    values: list[float]
    kind: str = "explicit"        # explicit / implicit / rune / enchant / crafted / fractured / desecrated
    tier: int | None = None
    ranges: list[tuple[float, float]] = field(default_factory=list)
    stat_id: str | None = None    # filled in by the query builder

    @property
    def value(self) -> float | None:
        if not self.values:
            return None
        return sum(self.values) / len(self.values)


@dataclass
class ParsedItem:
    item_class: str = ""
    rarity: str = ""
    name: str = ""
    base: str = ""
    ilvl: int = 0
    corrupted: bool = False
    stack: int = 1
    mods: list[ModLine] = field(default_factory=list)

    @property
    def title(self) -> str:
        return self.name if self.name and self.name != self.base else self.base


def _header_kind(header: str) -> tuple[str, int | None]:
    low = header.lower()
    tier = re.search(r"\(tier:\s*(\d+)\)", low)
    kind = "explicit"
    for word in ("implicit", "desecrated", "fractured", "crafted", "enchant", "rune"):
        if word in low.split("—")[0].split("–")[0]:
            kind = word
            break
    return kind, int(tier.group(1)) if tier else None


def parse(text: str, find_base=lambda line: line) -> ParsedItem | None:
    text = text.replace("\r\n", "\n").strip()
    if not text.startswith("Item Class:"):
        return None
    sections = [[ln.strip() for ln in s.split("\n") if ln.strip()] for s in text.split(SEP)]
    sections = [s for s in sections if s]
    head = sections[0]
    item = ParsedItem(item_class=head[0].split(":", 1)[1].strip())
    for ln in head[1:]:
        if ln.startswith("Rarity:"):
            item.rarity = ln.split(":", 1)[1].strip()
    names = [ln for ln in head[1:] if not ln.startswith("Rarity:")]
    if item.rarity in ("Rare", "Unique") and len(names) >= 2:
        item.name, item.base = names[0], names[1]
    elif names:
        item.name = names[0]
        item.base = find_base(names[0])
    for sec in sections[1:]:
        if sec[0].startswith("Item Level:"):
            m = re.search(r"\d+", sec[0])
            item.ilvl = int(m.group(0)) if m else 0
            continue
        m = re.match(r"Stack Size:\s*([\d,]+)", sec[0])
        if m:
            item.stack = int(m.group(1).replace(",", "")) or 1
            continue
        if any(ln.lower() == "corrupted" for ln in sec):
            item.corrupted = True
        _parse_mod_section(sec, item)
    return item


def _parse_mod_section(sec: list[str], item: ParsedItem) -> None:
    braced = any(ln.startswith("{") for ln in sec)
    kind, tier = "explicit", None
    for ln in sec:
        if ln.startswith("{") and ln.endswith("}"):
            kind, tier = _header_kind(ln[1:-1])
            continue
        if ln.lower() in SKIP_LINES or ln.startswith(("Requires", "Requirements")):
            continue
        suffix = SUFFIX_RE.search(ln)
        line_kind = SUFFIX_KIND[suffix.group(1).lower()] if suffix else kind
        if suffix:
            ln = ln[:suffix.start()]
        if not braced and not suffix and (PROPERTY_RE.match(ln) or not re.search(r"\d", ln)):
            continue
        if not braced and not suffix and not re.search(r"\d", ln):
            continue
        ranges = [(float(a), float(b)) for _, a, b in RANGE_RE.findall(ln)]
        ln = RANGE_RE.sub(lambda m: m.group(1), ln)
        template, values = normalise(ln)
        item.mods.append(ModLine(raw=ln, template=template, values=values, kind=line_kind,
                                 tier=tier, ranges=ranges))
