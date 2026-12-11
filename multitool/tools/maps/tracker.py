"""Timing of atlas maps and map sessions (pure logic, no Qt).

Every call takes `now` (seconds since the epoch) so it can be tested with made-up times.

A map is identified by its instance seed: going back into the same map (through a portal) loads
it with the same seed, and its timer picks up where it stopped. Maps are timed whether or not a
session is running, but only a session keeps them; without one only the last map is remembered
(so popping out to the hideout and back still continues it).
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass

from multitool.core.logparse import is_atlas_map


@dataclass
class MapRun:
    seed: int
    name: str
    code: str
    level: int
    seconds: float = 0.0
    first_entered: float = 0.0


class MapTracker:
    def __init__(self):
        self.current: MapRun | None = None      # the map you're in, or the last one (paused)
        self.in_map = False
        self._segment_start: float | None = None
        self._runs: dict[int, MapRun] = {}       # by seed: the session's maps, or just the last one
        self.session: dict | None = None         # {"id", "started", "outside_seconds", "runs": [MapRun]}
        self._outside_start: float | None = None
        self._saved_run: MapRun | None = None    # the map you were in when the last session ended

    # ----- log events -----
    def enter(self, name: str, code: str, level: int, seed: int, now: float) -> None:
        """You entered an area (a map or anywhere else)."""
        self._close(now)
        if not is_atlas_map(code):
            self.in_map = False
            if self.session is not None:
                self._outside_start = now
            return
        run = self._runs.get(seed) if seed else None
        if run is None:
            run = MapRun(seed, name, code, level, 0.0, now)
            if self.session is None:
                self._runs = {}                  # outside a session only the last map is kept
            else:
                self.session["runs"].append(run)
            if seed:
                self._runs[seed] = run
        self.current = run
        self.in_map = True
        self._segment_start = now

    def stop(self, now: float) -> None:
        """The game closed: nothing is being timed any more."""
        self._close(now)
        self.in_map = False

    def _close(self, now: float) -> None:
        """Add the running map or outside stretch to its total."""
        if self._segment_start is not None and self.current is not None:
            self.current.seconds += max(0.0, now - self._segment_start)
        self._segment_start = None
        if self._outside_start is not None and self.session is not None:
            self.session["outside_seconds"] += max(0.0, now - self._outside_start)
        self._outside_start = None

    # ----- live values -----
    def map_elapsed(self, now: float) -> float:
        if self.current is None:
            return 0.0
        running = now - self._segment_start if self._segment_start is not None else 0.0
        return self.current.seconds + max(0.0, running)

    def outside_elapsed(self, now: float) -> float:
        if self.session is None:
            return 0.0
        running = now - self._outside_start if self._outside_start is not None else 0.0
        return self.session["outside_seconds"] + max(0.0, running)

    # ----- sessions -----
    def start_session(self, now: float) -> None:
        if self.session is not None:
            return
        self._close(now)
        self.session = {"id": uuid.uuid4().hex[:12], "name": "", "started": now, "outside_seconds": 0.0,
                        "runs": []}
        if self.in_map and self.current is not None:
            # the map you're in counts, with the time already spent in it, unless the last
            # session already has that time: then it counts from now on
            if self.current is self._saved_run:
                c = self.current
                self.current = MapRun(c.seed, c.name, c.code, c.level, 0.0, now)
            self.session["runs"].append(self.current)
            self._runs = {self.current.seed: self.current} if self.current.seed else {}
            self._segment_start = now
        else:
            self._runs = {}
            self._outside_start = now

    def end_session(self, now: float) -> dict | None:
        """End the session and return its record (None if none was running)."""
        if self.session is None:
            return None
        self._close(now)
        record = self.snapshot(now, ended=now)
        self.session = None
        # The session's record has this map's time: a session started in it later counts afresh.
        # Only the last map is kept, as outside any session, so no other of its runs comes back.
        self._saved_run = self.current
        c = self.current
        self._runs = {c.seed: c} if c is not None and c.seed else {}
        if self.in_map:
            self._segment_start = now            # the map timer keeps running
        return record

    def snapshot(self, now: float, ended: float | None = None) -> dict | None:
        """The running session as a record, with the stretches still running counted up to now.
        `ended` is None for a session still running ("updated" says when it was taken)."""
        s = self.session
        if s is None:
            return None
        maps = []
        for run in s["runs"]:
            d = asdict(run)
            if run is self.current:
                d["seconds"] = self.map_elapsed(now)
            maps.append(d)
        return {"id": s["id"], "name": s["name"], "started": s["started"], "ended": ended, "updated": now,
                "outside_seconds": self.outside_elapsed(now), "maps": maps}


def session_stats(session: dict, now: float | None = None) -> dict:
    """Figures for one session record. A running one (ended None) counts up to `now`."""
    maps = [m for m in session.get("maps", []) if isinstance(m, dict)]
    end = session.get("ended") or now or session.get("updated") or session.get("started", 0)
    times = [float(m.get("seconds", 0)) for m in maps]
    groups: dict[str, list[float]] = {}
    for m, t in zip(maps, times):
        groups.setdefault(str(m.get("name") or "?"), []).append(t)
    by_name = [(name, len(ts), sum(ts) / len(ts), min(ts)) for name, ts in sorted(groups.items())]
    return {
        "map_count": len(maps),
        "total_seconds": max(0.0, end - session.get("started", end)),
        "outside_seconds": float(session.get("outside_seconds", 0)),
        "map_seconds": sum(times),
        "avg_map_seconds": sum(times) / len(times) if times else 0.0,
        "runs": maps,
        "by_name": by_name,
    }


def session_label(session: dict, when: str) -> str:
    """A session's name, or `when` (its start time, formatted) if it has none."""
    return (session.get("name") or "").strip() or when


def fmt_duration(seconds: float) -> str:
    """75 -> '1:15', 3725 -> '1:02:05'."""
    s = int(max(0, seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
