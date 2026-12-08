import json
from pathlib import Path

import pytest

from multitool.tools.economy import tradedata
from multitool.tools.economy.itemparse import parse
from multitool.tools.economy.query import build_query, build_search

STATS = Path("C:/tmp/stats.json")
ITEMS = Path("C:/tmp/items.json")

RING = """Item Class: Rings
Rarity: Rare
Doom Knot
Amethyst Ring
--------
Requires: Level 60
--------
Item Level: 82
--------
{ Implicit Modifier — Resistance }
+13(7-13)% to Chaos Resistance (implicit)
--------
{ Prefix Modifier "Hale" (Tier: 3) — Life }
+25(20-30) to maximum Life
{ Suffix Modifier "of the Lightning" (Tier: 2) — Elemental, Lightning, Resistance }
+38(36-40)% to Lightning Resistance
{ Suffix Modifier "of the Narwhal" (Tier: 1) — Elemental, Cold, Resistance }
+30(26-30)% to Cold Resistance
{ Prefix Modifier "Rich" (Tier: 1) — Drops }
14(12-15)% increased Rarity of Items found
"""


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    if not (STATS.exists() and ITEMS.exists()):
        pytest.skip("trade data snapshot not available")
    d = tradedata.TradeData.__new__(tradedata.TradeData)
    d.stats, d.stats_loose, d.stat_text, d.bases, d.leagues, d.loaded_at = {}, {}, {}, set(), ["Standard"], 0
    d._index_stats(json.loads(STATS.read_text()))
    d.bases = {e["type"] for g in json.loads(ITEMS.read_text())["result"] for e in g["entries"] if e.get("type")}
    return d


def test_parse_ring(data):
    item = parse(RING, data.find_base)
    assert (item.rarity, item.name, item.base, item.ilvl) == ("Rare", "Doom Knot", "Amethyst Ring", 82)
    assert [m.kind for m in item.mods] == ["implicit", "explicit", "explicit", "explicit", "explicit"]
    assert item.mods[1].values == [25.0] and item.mods[1].tier == 3 and item.mods[1].ranges == [(20, 30)]


def test_search_filters(data):
    s = build_search(parse(RING, data.find_base), data, 90)
    assert all(f.stat_id for f in s.filters) and not s.unmatched
    pseudo = [f for f in s.filters if f.kind == "pseudo"]
    assert [p.label for p in pseudo] == ["68% total Elemental Resistance"] or \
        any("Elemental Resistance" in p.label for p in pseudo)
    ele = next(p for p in pseudo if "Elemental" in p.label)
    assert ele.min == 61 and ele.enabled
    # parts of an enabled pseudo start switched off
    assert not any(f.enabled for f in s.filters if f.label.endswith("Cold Resistance"))
    q = build_query(s.base, s.filters, True)["query"]
    assert q["type"] == "Amethyst Ring" and q["status"] == {"option": "online"}
    ids = [f["id"] for f in q["stats"][0]["filters"]]
    assert "pseudo.pseudo_total_elemental_resistance" in ids


def test_magic_base_lookup(data):
    assert data.find_base("Hale Amethyst Ring of the Narwhal") == "Amethyst Ring"


CURRENCY = """Item Class: Stackable Currency
Rarity: Currency
Chaos Orb
--------
Stack Size: 5/20
--------
Reforges a rare item with new random modifiers
"""

EX = Path("C:/tmp/ex.json")


def test_currency_detection_and_stack():
    from multitool.tools.economy.tool import looks_like_currency
    item = parse(CURRENCY)
    assert (item.name, item.stack) == ("Chaos Orb", 5) and looks_like_currency(item)
    assert not looks_like_currency(parse(RING))


def test_ninja_quote():
    from multitool.tools.economy import ninja
    if not EX.exists():
        pytest.skip("exchange snapshot not available")
    data = json.loads(EX.read_text())
    meta = next(i for i in data["items"] if i["id"] == "exalted")
    line = next(l for l in data["lines"] if l["id"] == "exalted")
    q = ninja.build_quote(data, line, meta, ninja.CATEGORIES[0])
    assert q.values["Exalted Orb"] == pytest.approx(q.values["Divine Orb"] * data["core"]["rates"]["exalted"])
    assert ninja.best_unit(q) == "Exalted Orb" or q.values[ninja.best_unit(q)] >= 1
    hist = ninja.history_prices(q, "Exalted Orb")
    assert len(hist) == len(q.history) and hist[-1] == pytest.approx(q.values["Exalted Orb"])
    assert ninja.page_url("Forbidden Rites", "currency") == "https://poe.ninja/poe2/economy/forbiddenrites/currency"


def test_loose_stat_match():
    """Item text can differ from the trade site's in case and plurals."""
    d = tradedata.TradeData.__new__(tradedata.TradeData)
    d.stats, d.stats_loose, d.stat_text = {}, {}, {}
    d._index_stats({"result": [{"entries": [
        {"id": "explicit.stat_3703496511", "text": "Intimidate Enemies on Block for # second"}]}]})
    t, vals = tradedata.normalise("Intimidate enemies on block for 8 seconds")
    assert vals == [8.0]
    assert d.lookup("explicit", t, "Shields") == "explicit.stat_3703496511"
