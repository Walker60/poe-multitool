"""Thin client for the official PoE2 trade site (https://www.pathofexile.com/trade2).

Everything here blocks, so callers run it on a worker thread.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://www.pathofexile.com"
USER_AGENT = "MultiTool/0.1 (PoE2 price check overlay)"
FALLBACK_LEAGUES = ["Standard", "Hardcore"]


class TradeError(Exception):
    def __init__(self, message: str, retry_after: int = 0):
        super().__init__(message)
        self.retry_after = retry_after


def _request(url: str, body: dict | None = None, timeout: int = 20):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = json.loads(e.read().decode("utf-8")).get("error", {}).get("message", "")
        except Exception:
            pass
        if e.code == 429:
            raw = (e.headers.get("Retry-After") or "").strip()
            wait = int(raw) if raw.isdigit() else 10   # may also be an HTTP date
            raise TradeError(f"Rate limited by the trade site: retry in {wait}s", wait)
        raise TradeError(f"Trade site error {e.code}: {detail}" if detail else f"Trade site error {e.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise TradeError(f"Can't reach the trade site ({getattr(e, 'reason', e)})")
    except ValueError:
        raise TradeError("The trade site returned something unexpected")


def fetch_stats() -> dict:
    return _request(f"{BASE}/api/trade2/data/stats")


def fetch_items() -> dict:
    return _request(f"{BASE}/api/trade2/data/items")


def fetch_leagues() -> list[str]:
    data = _request(f"{BASE}/api/trade2/data/leagues")
    names = [x["id"] for x in data.get("result", []) if x.get("realm", "poe2") == "poe2"]
    return names or list(FALLBACK_LEAGUES)


def search(league: str, query: dict) -> dict:
    return _request(f"{BASE}/api/trade2/search/poe2/{urllib.parse.quote(league)}", query)


def fetch_listings(search_id: str, ids: list[str]) -> list[dict]:
    out: list[dict] = []
    for i in range(0, len(ids), 10):
        chunk = ids[i:i + 10]
        url = f"{BASE}/api/trade2/fetch/{','.join(chunk)}?query={search_id}&realm=poe2"
        out.extend(x for x in _request(url).get("result", []) if x)
    return out


def trade_url(league: str, search_id: str) -> str:
    return f"{BASE}/trade2/search/poe2/{urllib.parse.quote(league)}/{search_id}"
