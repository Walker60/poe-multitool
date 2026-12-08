"""Map an entered zone to the right guide section.

The guide lists zone *visits* in order and towns appear many times, so we keep
a cursor (the section currently shown). Re-entering the cursor's zone stays put;
otherwise we pick the first later visit with unchecked steps, and look back only
when the zone has no later visit.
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
        """All required steps are checked. Optional steps don't count (people who hide them
        never tick them), unless a section has nothing but optional steps."""
        steps = [st for st in s.steps if not st.optional] or s.steps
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
        if self.cursor in cands:
            return self.current  # re-entering the zone we're on (portal, death), done or not
        done = lambda i: self.section_complete(self.guide.sections[i])
        after = [i for i in cands if i > self.cursor]
        before = [i for i in cands if i < self.cursor]
        if after:
            # The next unfinished visit ahead, else the next visit ahead.
            pick = next((i for i in after if not done(i)), after[0])
        else:
            # No visit ahead: an earlier unchecked visit (e.g. skipped), else the latest one.
            pick = next((i for i in before if not done(i)), before[-1])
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
