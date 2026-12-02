"""Great/low XP zones and recommended entering levels (from the Mobalytics campaign XP guide)."""
from __future__ import annotations

import json
from dataclasses import dataclass

from .guide import BUNDLED_DIR, normalize


@dataclass
class ZoneXpInfo:
    rating: str | None        # "great" | "low" | None
    note: str                 # rating note or milestone
    enter_level: int | None   # recommended character level when entering


class XpZones:
    def __init__(self, data: dict | None):
        self.source = (data or {}).get("source", "")
        self._acts: dict[int, dict] = {}
        for act, d in (data or {}).get("acts", {}).items():
            self._acts[int(act)] = {
                "great": {normalize(k): v for k, v in d.get("great", {}).items()},
                "low": {normalize(k): v for k, v in d.get("low", {}).items()},
                "enter": {normalize(k): v for k, v in d.get("enter_level", {}).items()},
                "milestones": {normalize(k): v for k, v in d.get("milestones", {}).items()},
                "end_note": d.get("end_note", ""),
            }

    @classmethod
    def load(cls, game: str) -> "XpZones":
        p = BUNDLED_DIR / f"{game}_xp_zones.json"
        try:
            return cls(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return cls(None)

    def lookup(self, zone: str, act: int | None) -> ZoneXpInfo:
        n = normalize(zone)
        acts = [self._acts[act]] if act in self._acts else list(self._acts.values())
        for d in acts:
            if n in d["great"]:
                return ZoneXpInfo("great", d["great"][n], d["enter"].get(n))
            if n in d["low"]:
                return ZoneXpInfo("low", d["low"][n], d["enter"].get(n))
            if n in d["enter"] or n in d["milestones"]:
                return ZoneXpInfo(None, d["milestones"].get(n, ""), d["enter"].get(n))
        return ZoneXpInfo(None, "", None)

    def end_note(self, act: int) -> str:
        return self._acts.get(act, {}).get("end_note", "")
