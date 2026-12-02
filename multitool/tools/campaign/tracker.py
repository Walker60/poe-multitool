"""Map an entered zone to the right guide section.

The guide lists zone *visits* in order and towns appear many times, so we keep
a cursor (the section currently shown) and pick the first matching visit at or
after it that still has unchecked steps.
"""
from __future__ import annotations

from typing import Callable

from .guide import Guide, Section, normalize


class Tracker:
    def __init__(self, guide: Guide, is_done: Callable[[str], bool], cursor: int = 0):
        if not guide.sections:
            raise ValueError("guide has no sections")   # guide.load() never returns one
        self.guide = guide
        self.is_done = is_done
        self.cursor = max(0, min(cursor, len(guide.sections) - 1))
        self.off_guide_zone: str | None = None
        self._index: dict[str, list[int]] = {}
        for s in guide.sections:
            for n in s.match_names():
                self._index.setdefault(n, []).append(s.index)

    @property
    def current(self) -> Section:
        return self.guide.sections[self.cursor]

    def section_complete(self, s: Section) -> bool:
        steps = s.steps
        return bool(steps) and all(self.is_done(st.id) for st in steps)

    def candidates(self, zone_name: str, act: int | None = None) -> list[int]:
        idx = self._index.get(normalize(zone_name), [])
        if act is not None:
            in_act = [i for i in idx if self.guide.sections[i].act == act]
            if in_act:
                idx = in_act
        return sorted(set(idx))

    def enter_zone(self, zone_name: str, act: int | None = None) -> Section | None:
        """Move the cursor for a newly entered zone. Returns the section, or None
        if the zone isn't in the guide (cursor unchanged, off_guide_zone set)."""
        cands = self.candidates(zone_name, act)
        if not cands:
            self.off_guide_zone = zone_name
            return None
        self.off_guide_zone = None
        if self.cursor in cands and not self.section_complete(self.current):
            return self.current  # re-entering the zone we're already on
        after = [i for i in cands if i >= self.cursor]
        pick = next((i for i in after if not self.section_complete(self.guide.sections[i])), None)
        if pick is None:
            # Everything ahead is done: earlier unchecked visit (e.g. skipped), else next/nearest.
            pick = next((i for i in cands if not self.section_complete(self.guide.sections[i])), None)
        if pick is None:
            pick = after[0] if after else min(cands, key=lambda i: abs(i - self.cursor))
        self.cursor = pick
        return self.current

    def step(self, delta: int) -> Section:
        self.cursor = max(0, min(self.cursor + delta, len(self.guide.sections) - 1))
        self.off_guide_zone = None
        return self.current

    def go_to(self, index: int) -> Section:
        return self.step(index - self.cursor)

    def next_section(self) -> Section | None:
        i = self.cursor + 1
        return self.guide.sections[i] if i < len(self.guide.sections) else None
