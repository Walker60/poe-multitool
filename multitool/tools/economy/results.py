"""Turn trade-site listings into rows and a price summary (no Qt, so it is easy to test)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from statistics import median

CURRENCY_NAMES = {"exalted": "Exalted", "chaos": "Chaos", "divine": "Divine", "alch": "Alchemy",
                  "vaal": "Vaal", "annul": "Annulment", "mirror": "Mirror", "regal": "Regal",
                  "aug": "Augmentation", "transmute": "Transmutation", "chance": "Chance",
                  "gcp": "Gemcutter's", "fusing": "Fusing", "jeweller": "Jeweller's", "scour": "Scouring",
                  "wisdom": "Wisdom"}
NO_LISTINGS = "No listings match. Try turning off a mod or lowering a minimum."


def fmt(v: float | None) -> str:
    """Exact number for display and editing: 61, 12.5; empty for None."""
    return "" if v is None else f"{v:g}"


def currency_name(cur: str) -> str:
    return CURRENCY_NAMES.get(cur, cur)


def ago(iso: str, now: datetime | None = None) -> str:
    """'2024-12-01T10:00:00Z' -> '3 hours ago'. Times without a zone are taken as UTC."""
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, TypeError, AttributeError):
        return ""
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    s = max(0, int(((now or datetime.now(timezone.utc)) - t).total_seconds()))
    for unit, size in (("day", 86400), ("hour", 3600), ("min", 60)):
        if s >= size:
            n = s // size
            return f"{n} {unit}{'s' if n != 1 and unit != 'min' else ''} ago"
    return "just now"


@dataclass
class ListingRow:
    amount: float | None
    currency: str
    online: bool
    afk: bool
    ilvl: str
    indexed: str

    @property
    def price_text(self) -> str:
        return f"{fmt(self.amount)} {currency_name(self.currency)}" if self.amount is not None else "—"


def listing_rows(listings: list[dict]) -> list[ListingRow]:
    rows = []
    for entry in listings:
        listing = entry.get("listing") or {}
        price = listing.get("price") or {}
        status = (listing.get("account") or {}).get("online")
        rows.append(ListingRow(
            amount=price.get("amount"), currency=price.get("currency", ""), online=bool(status),
            afk=bool(status) and status.get("status") == "afk",
            ilvl=str((entry.get("item") or {}).get("ilvl", "")), indexed=listing.get("indexed", "")))
    return rows


def price_summary(rows: list[ListingRow]) -> str:
    """Median and lowest price in the currency most listings use."""
    if not rows:
        return NO_LISTINGS
    prices = [(r.currency, r.amount) for r in rows if r.amount is not None]
    if not prices:
        return ""
    cur = Counter(c for c, _ in prices).most_common(1)[0][0]    # ties: first seen (cheapest) wins
    vals = [a for c, a in prices if c == cur]
    name = currency_name(cur)
    return (f"Median {fmt(round(median(vals), 2))} {name} · lowest {fmt(min(vals))} "
            f"({len(vals)} of {len(rows)} priced in {name})")
