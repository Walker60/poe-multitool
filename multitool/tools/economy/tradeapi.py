"""Thin client for the official PoE2 trade site (https://www.pathofexile.com/trade2).

Everything here blocks, so callers run it on a worker thread. Requests are paced by net.LIMITER using
the X-Rate-Limit headers the site sends; each endpoint family has its own bucket.
"""
from __future__ import annotations

import urllib.parse
from typing import Callable

from . import net

BASE = "https://www.pathofexile.com"
FALLBACK_LEAGUES = ["Standard", "Hardcore"]
FETCH_CHUNK = 10            # the fetch endpoint takes at most this many listing ids per call
SITE = net.Site(name="the trade site", title="Trade site", default_retry=10)

# Rate-limit buckets: the site applies separate policies to these endpoint families.
SEARCH, FETCH, DATA = "trade-search", "trade-fetch", "trade-data"


def _request(url: str, bucket: str, body: dict | None = None, cancelled: Callable[[], bool] | None = None):
    return net.request(url, site=SITE, bucket=bucket, body=body, cancelled=cancelled)


def search_wait() -> float:
    """Seconds before a search (search + fetch requests) can be sent without breaking the limits."""
    return max(net.LIMITER.wait_time(SEARCH), net.LIMITER.wait_time(FETCH))


def fetch_stats() -> dict:
    return _request(f"{BASE}/api/trade2/data/stats", DATA)


def fetch_items() -> dict:
    return _request(f"{BASE}/api/trade2/data/items", DATA)


def fetch_leagues() -> list[str]:
    data = _request(f"{BASE}/api/trade2/data/leagues", DATA)
    names = [x["id"] for x in data.get("result", []) if x.get("realm", "poe2") == "poe2"]
    return names or list(FALLBACK_LEAGUES)


def search(league: str, query: dict, cancelled: Callable[[], bool] | None = None) -> dict:
    return _request(f"{BASE}/api/trade2/search/poe2/{urllib.parse.quote(league)}", SEARCH, query, cancelled)


def fetch_listings(search_id: str, ids: list[str], cancelled: Callable[[], bool] | None = None) -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(ids), FETCH_CHUNK):
        chunk = ids[i:i + FETCH_CHUNK]
        url = f"{BASE}/api/trade2/fetch/{','.join(chunk)}?query={urllib.parse.quote(search_id)}&realm=poe2"
        out.extend(x for x in _request(url, FETCH, cancelled=cancelled).get("result", []) if x)
    return out


def trade_url(league: str, search_id: str) -> str:
    return f"{BASE}/trade2/search/poe2/{urllib.parse.quote(league)}/{search_id}"
