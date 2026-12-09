"""Parsing of PoE / PoE2 Client.txt lines (pure functions, no Qt)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_SCENE_RE = re.compile(r"\[SCENE\] Set Source \[(?P<name>[^\]]+)\]")
_GEN_RE = re.compile(r'Generating level (?P<level>\d+) area "(?P<code>[^"]+)"')
_LEVEL_RE = re.compile(r": (?P<char>[^\s:()]+) \((?P<cls>[^)]+)\) is now level (?P<level>\d+)")
_ACT_CODE_RE = re.compile(r"^(?:C_)?G(?P<act>\d+)_", re.IGNORECASE)
# Everything after the "[INFO Client 1234] " prefix; chat and game messages are INFO lines.
_INFO_RE = re.compile(r"\[INFO Client \d+\] (?P<body>.*)$")
_NAME = r"[^\s:()<>@#$%&]+"
_DEATH_RE = re.compile(rf"^: (?P<char>{_NAME}) has been slain\.")
_PRESENCE_RE = re.compile(rf"^: (?P<char>{_NAME}) has (?:joined|left) the area\.")
# "#Name: hi" global, "$" trade, "%" party, "&" guild, no prefix = local; an optional
# "<GUILD> " tag before the name. Whispers ("@From X:" / "@To X:") never carry your own name.
_CHAT_RE = re.compile(rf"^(?P<channel>[#$%&]?)(?:<[^>]*> ?)?(?P<char>{_NAME}): ")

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


@dataclass(frozen=True)
class DeathEvent:
    """A character died: taken as yours unless the name was seen joining your area."""
    character: str


@dataclass(frozen=True)
class ChatEvent:
    """A chat message: from you or from anyone else, the line doesn't say which."""
    channel: str        # "" local, "#" global, "$" trade, "%" party, "&" guild
    character: str


@dataclass(frozen=True)
class PresenceEvent:
    """Another player joined or left your area: this name is not one of yours."""
    character: str


Event = SceneEvent | AreaEvent | LevelEvent | DeathEvent | ChatEvent | PresenceEvent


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
    m = _INFO_RE.search(line)
    if not m:
        return None
    body = m.group("body").rstrip()     # Client.txt lines end in "\r\n"
    if body.startswith(": "):
        if body.endswith("has been slain."):
            d = _DEATH_RE.match(body)
            return DeathEvent(d.group("char")) if d else None
        p = _PRESENCE_RE.match(body)
        return PresenceEvent(p.group("char")) if p else None
    c = _CHAT_RE.match(body)
    return ChatEvent(c.group("channel"), c.group("char")) if c else None


def act_from_area_code(code: str | None) -> int | None:
    """'G2_4_1' -> 2. Returns None for codes that don't encode an act
    (hideouts, interludes, maps)."""
    if not code:
        return None
    m = _ACT_CODE_RE.match(code)
    return int(m.group("act")) if m else None
