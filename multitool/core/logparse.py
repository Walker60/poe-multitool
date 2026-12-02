"""Parsing of PoE / PoE2 Client.txt lines (pure functions, no Qt)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_SCENE_RE = re.compile(r"\[SCENE\] Set Source \[(?P<name>[^\]]+)\]")
_GEN_RE = re.compile(r'Generating level (?P<level>\d+) area "(?P<code>[^"]+)"')
_LEVEL_RE = re.compile(r": (?P<char>[^\s:()]+) \((?P<cls>[^)]+)\) is now level (?P<level>\d+)")
_ACT_CODE_RE = re.compile(r"^(?:C_)?G(?P<act>\d+)_", re.IGNORECASE)

IGNORED_SCENES = {"(null)", "(unknown)", ""}


@dataclass(frozen=True)
class SceneEvent:
    name: str


@dataclass(frozen=True)
class AreaEvent:
    code: str
    level: int


@dataclass(frozen=True)
class LevelEvent:
    character: str
    char_class: str
    level: int


Event = SceneEvent | AreaEvent | LevelEvent


def parse_line(line: str) -> Event | None:
    if "[SCENE]" in line:
        m = _SCENE_RE.search(line)
        if m and m.group("name").strip() not in IGNORED_SCENES:
            return SceneEvent(m.group("name").strip())
        return None
    if "Generating level" in line:
        m = _GEN_RE.search(line)
        if m:
            return AreaEvent(m.group("code"), int(m.group("level")))
        return None
    if "is now level" in line:
        m = _LEVEL_RE.search(line)
        if m:
            return LevelEvent(m.group("char"), m.group("cls"), int(m.group("level")))
    return None


def act_from_area_code(code: str | None) -> int | None:
    """'G2_4_1' -> 2. Returns None for codes that don't encode an act
    (hideouts, interludes, maps)."""
    if not code:
        return None
    m = _ACT_CODE_RE.match(code)
    return int(m.group("act")) if m else None
