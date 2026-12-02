"""Zone layout images: bundled under data/zones/<act>/, indexed by data/zone_images.json."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .guide import BUNDLED_DIR, normalize


@lru_cache(maxsize=1)
def _index() -> dict[str, list[Path]]:
    try:
        raw = json.loads((BUNDLED_DIR / "zone_images.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {normalize(zone): [BUNDLED_DIR / "zones" / f for f in files]
            for zone, files in raw.items()}


def images_for(zone: str) -> list[Path]:
    """Layout images for a zone name (empty if none). Order is display order."""
    return [p for p in _index().get(normalize(zone), []) if p.exists()]


@lru_cache(maxsize=1)
def _tips() -> dict:
    try:
        raw = json.loads((BUNDLED_DIR / "zone_tips.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"general": {}, "zones": {}}
    general = raw.pop("_general", {})
    return {"general": general, "zones": {normalize(k): v for k, v in raw.items()}}


def tips_for(zone: str) -> list[str]:
    return list(_tips()["zones"].get(normalize(zone), []))


def act_tips(act: int) -> list[str]:
    return list(_tips()["general"].get(str(act), []))
