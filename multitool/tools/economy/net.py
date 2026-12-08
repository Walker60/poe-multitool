"""Blocking HTTP shared by the trade-site and poe.ninja clients, with rate-limit pacing.

The official trade site sends its limits with every response:

    X-Rate-Limit-Rules: Ip
    X-Rate-Limit-Ip: 8:10:60,15:60:120          max hits : period (s) : penalty (s)
    X-Rate-Limit-Ip-State: 1:10:0,1:60:0        current hits : period (s) : active restriction (s)

We remember the limits per endpoint bucket, count our own requests in each window, and wait (or refuse,
when the wait is long) before a request would go over. A 429, or an active restriction in the state
header, blocks the bucket until it expires, so no request is sent while we are locked out.
"""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from dataclasses import dataclass
from typing import Callable

USER_AGENT = "MultiTool/0.1 (PoE2 price check overlay)"
TIMEOUT = 15                # seconds per request
MAX_PACE_SLEEP = 5.0        # wait this long in the worker; longer waits are reported instead
SLEEP_STEP = 0.1            # how often a sleeping request checks whether it was superseded
HISTORY_SECONDS = 600       # forget our own requests older than this


class TradeError(Exception):
    def __init__(self, message: str, retry_after: int = 0, status: int = 0):
        super().__init__(message)
        self.retry_after = retry_after
        self.status = status


class Cancelled(Exception):
    """The job asking for this request was superseded; nothing was sent."""


@dataclass(frozen=True)
class Site:
    name: str               # used mid-sentence: "Can't reach the trade site"
    title: str              # used to start a sentence: "Trade site error 500"
    default_retry: int      # seconds to wait after a 429 without a usable Retry-After


@dataclass(frozen=True)
class Limit:
    max_hits: int
    period: int
    penalty: int
    hits: int = 0           # hits the server has counted in the current window
    restricted: int = 0     # seconds of an active lock-out, 0 if none


def _triples(raw: str) -> list[tuple[int, int, int]]:
    out = []
    for part in raw.split(","):
        bits = part.strip().split(":")
        if len(bits) == 3 and all(b.strip().isdigit() for b in bits):
            out.append(tuple(int(b) for b in bits))
    return out


def parse_rate_limits(headers) -> list[Limit]:
    """All rate-limit rules in a response's headers (any mapping with .items())."""
    if headers is None:
        return []
    h = {str(k).lower(): str(v) for k, v in headers.items()}
    limits: list[Limit] = []
    for rule in (r.strip() for r in h.get("x-rate-limit-rules", "").split(",")):
        if not rule:
            continue
        rules = _triples(h.get(f"x-rate-limit-{rule.lower()}", ""))
        state = _triples(h.get(f"x-rate-limit-{rule.lower()}-state", ""))
        for i, (max_hits, period, penalty) in enumerate(rules):
            hits, _, restricted = state[i] if i < len(state) else (0, period, 0)
            limits.append(Limit(max_hits, period, penalty, hits, restricted))
    return limits


def retry_after_seconds(headers) -> int:
    raw = (headers.get("Retry-After") or "").strip() if headers is not None else ""
    return int(raw) if raw.isdigit() else 0     # may also be an HTTP date; callers fall back


class RateLimiter:
    """Thread-safe request pacing per bucket (one bucket per trade-site endpoint family)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._limits: dict[str, list[tuple[int, int]]] = {}    # bucket -> [(max_hits, period)]
        self._hits: dict[str, deque[float]] = {}
        self._blocked: dict[str, float] = {}

    def wait_time(self, bucket: str) -> float:
        """Seconds until a request in this bucket may be sent (0 = now)."""
        with self._lock:
            now = self._clock()
            wait = self._blocked.get(bucket, 0.0) - now
            hits = self._hits.get(bucket) or ()
            for max_hits, period in self._limits.get(bucket, []):
                recent = [t for t in hits if t > now - period]
                if max_hits > 0 and len(recent) >= max_hits:
                    wait = max(wait, recent[-max_hits] + period - now)
            return max(0.0, wait)

    def record(self, bucket: str) -> None:
        with self._lock:
            now = self._clock()
            hits = self._hits.setdefault(bucket, deque())
            hits.append(now)
            while hits and hits[0] < now - HISTORY_SECONDS:
                hits.popleft()

    def update(self, bucket: str, headers) -> None:
        """Learn the bucket's limits from a response and catch up with hits we didn't make
        (the browser's trade site shares the same IP limits)."""
        limits = parse_rate_limits(headers)
        if not limits:
            return
        with self._lock:
            now = self._clock()
            self._limits[bucket] = [(lim.max_hits, lim.period) for lim in limits]
            hits = self._hits.setdefault(bucket, deque())
            for lim in limits:
                local = sum(1 for t in hits if t > now - lim.period)
                for _ in range(max(0, lim.hits - local)):
                    hits.append(now)
                if lim.restricted:
                    self._blocked[bucket] = max(self._blocked.get(bucket, 0.0), now + lim.restricted)

    def block(self, bucket: str, seconds: float) -> None:
        with self._lock:
            until = self._clock() + seconds
            self._blocked[bucket] = max(self._blocked.get(bucket, 0.0), until)


LIMITER = RateLimiter()
RATE_LIMITED = "Rate limited by "


def _rate_limited(site: Site, wait: float) -> TradeError:
    secs = max(1, math.ceil(wait))
    return TradeError(f"{RATE_LIMITED}{site.name}: retry in {secs}s", secs, 429)


def is_rate_limited(message: str) -> bool:
    """Whether an error message (as passed through Qt signals) came from a rate limit."""
    return message.startswith(RATE_LIMITED)


def request(url: str, *, site: Site, bucket: str, body: dict | None = None, binary: bool = False,
            timeout: float = TIMEOUT, cancelled: Callable[[], bool] | None = None,
            limiter: RateLimiter = LIMITER):
    """GET (or POST `body` as JSON) and return parsed JSON, or bytes when `binary`.

    Raises TradeError on failure, Cancelled when `cancelled()` turns true before anything is sent."""
    first = True
    while True:
        if cancelled is not None and cancelled():
            raise Cancelled()
        wait = limiter.wait_time(bucket)
        if wait <= 0:
            break
        if first and wait > MAX_PACE_SLEEP:
            raise _rate_limited(site, wait)
        first = False
        time.sleep(min(SLEEP_STEP, wait))

    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": USER_AGENT}
    if not binary:
        headers["Accept"] = "application/json"
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    limiter.record(bucket)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            limiter.update(bucket, r.headers)
            raw = r.read()
            return raw if binary else json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        limiter.update(bucket, e.headers)
        if e.code == 429:
            wait = retry_after_seconds(e.headers) or limiter.wait_time(bucket) or site.default_retry
            limiter.block(bucket, wait)
            raise _rate_limited(site, wait)
        detail = ""
        try:
            err = json.loads(e.read().decode("utf-8")).get("error", {})
            detail = err.get("message", "") if isinstance(err, dict) else ""
        except Exception:
            pass
        msg = f"{site.title} error {e.code}"
        raise TradeError(f"{msg}: {detail}" if detail else msg, status=e.code)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TradeError(f"Can't reach {site.name} ({getattr(e, 'reason', e)})")
    except ValueError:
        raise TradeError(f"{site.title} returned something unexpected")
