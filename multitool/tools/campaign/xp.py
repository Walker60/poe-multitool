"""PoE experience-penalty math.

No penalty while |player_level - area_level| <= safe_range(player_level), where
safe_range(L) = 3 + floor(L / 16). Same rule in PoE1 and PoE2.
"""
from __future__ import annotations

MAX_LEVEL = 100


def safe_range(player_level: int) -> int:
    return 3 + player_level // 16


def has_penalty(player_level: int, area_level: int) -> bool:
    return abs(player_level - area_level) > safe_range(player_level)


def levels_outside(player_level: int, area_level: int) -> int:
    """How many levels beyond the safe range the character is (0 = no penalty)."""
    return max(0, abs(player_level - area_level) - safe_range(player_level))


def penalty_estimate(outside: int) -> str:
    """Rough XP loss by levels outside the safe range (Mobalytics campaign XP guide).
    The exact PoE2 multiplier isn't published in text, so this is a band, not a number."""
    if outside <= 0:
        return ""
    if outside == 1:
        return "~5–10%"
    if outside <= 3:
        return "~20–50%"
    return "60%+"


def min_level(area_level: int) -> int:
    """Lowest character level with no XP penalty in an area of this level."""
    for lvl in range(1, MAX_LEVEL + 1):
        if area_level - lvl <= safe_range(lvl):
            return lvl
    return MAX_LEVEL


def max_level(area_level: int) -> int:
    """Highest character level with no XP penalty in an area of this level."""
    best = 1
    for lvl in range(1, MAX_LEVEL + 1):
        if lvl - area_level <= safe_range(lvl):
            best = lvl
    return best
