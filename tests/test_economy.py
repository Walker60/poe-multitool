import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from multitool.tools.economy import net, ninja, tradedata
from multitool.tools.economy.itemparse import _header_kind, parse
from multitool.tools.economy.query import build_query, build_search
from multitool.tools.economy.results import ago, listing_rows, price_summary

# Small slices of real trade-site / poe.ninja responses (see the stats, items and exchange files).
FIXTURES = Path(__file__).parent / "fixtures" / "economy"


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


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
def data():
    d = tradedata.TradeData.__new__(tradedata.TradeData)
    d.stats, d.stats_loose, d.stat_ids, d.bases, d.leagues = {}, {}, set(), set(), ["Standard"]
    d._apply(_fixture("stats.json"), _fixture("items.json"), ["Standard"])
    return d


def test_parse_ring(data):
    item = parse(RING, data.find_base)
    assert (item.rarity, item.name, item.base, item.ilvl) == ("Rare", "Doom Knot", "Amethyst Ring", 82)
    assert [m.kind for m in item.mods] == ["implicit", "explicit", "explicit", "explicit", "explicit"]
    assert item.mods[1].values == [25.0] and item.mods[1].tier == 3
    assert item.mods[1].raw == "+25 to maximum Life"


def test_search_filters(data):
    s = build_search(parse(RING, data.find_base), data, 90)
    assert all(f.stat_id for f in s.filters) and not s.unmatched
    pseudo = [f for f in s.filters if f.kind == "pseudo"]
    ele = next(p for p in pseudo if "Elemental" in p.label)
    assert ele.label == "68% total Elemental Resistance" and ele.min == 61 and ele.enabled
    # parts of an enabled pseudo start switched off
    assert not any(f.enabled for f in s.filters if f.label.endswith("Cold Resistance"))
    q = build_query(s.base, s.filters, True)["query"]
    assert q["type"] == "Amethyst Ring" and q["status"] == {"option": "online"}
    ids = [f["id"] for f in q["stats"][0]["filters"]]
    assert "pseudo.pseudo_total_elemental_resistance" in ids


def test_magic_base_lookup(data):
    assert data.find_base("Hale Amethyst Ring of the Narwhal") == "Amethyst Ring"


UNID_UNIQUE = """Item Class: Rings
Rarity: Unique
Gold Ring
--------
Item Level: 70
--------
Unidentified
"""


def test_unidentified_unique_searches_by_base(data):
    s = build_search(parse(UNID_UNIQUE, data.find_base), data, 90)
    assert s.base.name == "" and s.base.base == "Gold Ring"
    q = build_query(s.base, s.filters, True)["query"]
    assert "name" not in q and q["type"] == "Gold Ring"
    assert q["filters"]["type_filters"]["filters"]["rarity"] == {"option": "unique"}


def test_identified_unique_keeps_name(data):
    text = UNID_UNIQUE.replace("Gold Ring\n", "Andvarius\nGold Ring\n", 1).replace("Unidentified\n", "")
    s = build_search(parse(text, data.find_base), data, 90)
    assert s.base.name == "Andvarius"
    assert build_query(s.base, s.filters, True)["query"]["name"] == "Andvarius"


def test_header_kind_ignores_affix_name():
    assert _header_kind('Prefix Modifier "Runic" (Tier: 2) — Defences') == ("explicit", 2)
    assert _header_kind('Suffix Modifier "of the Crafted" — Life') == ("explicit", None)
    assert _header_kind("Implicit Modifier — Resistance") == ("implicit", None)
    assert _header_kind('Fractured Prefix Modifier "Hale" (Tier: 1) — Life') == ("fractured", 1)


CURRENCY = """Item Class: Stackable Currency
Rarity: Currency
Chaos Orb
--------
Stack Size: 5/20
--------
Reforges a rare item with new random modifiers
"""


def test_currency_detection_and_stack():
    from multitool.tools.economy.tool import looks_like_currency
    item = parse(CURRENCY)
    assert (item.name, item.stack) == ("Chaos Orb", 5) and looks_like_currency(item)
    assert not looks_like_currency(parse(RING))


def _quote(item_id: str):
    ex = _fixture("exchange_currency.json")
    meta = next(i for i in ex["items"] if i["id"] == item_id)
    line = next(ln for ln in ex["lines"] if ln["id"] == item_id)
    return ex, ninja.build_quote(ex, line, meta, ninja.CATEGORIES[0])


def test_ninja_quote():
    ex, q = _quote("alch")
    assert q.values["Exalted Orb"] == pytest.approx(q.values["Divine Orb"] * ex["core"]["rates"]["exalted"])
    assert q.values[ninja.best_unit(q)] >= 1
    hist = ninja.history_prices(q, "Exalted Orb")
    assert len(hist) == len(q.history) and hist[-1] == pytest.approx(q.values["Exalted Orb"])
    assert ninja.page_url("Forbidden Rites", "currency") == "https://poe.ninja/poe2/economy/forbiddenrites/currency"


@pytest.mark.parametrize("item_id, name", [("divine", "Divine Orb"), ("exalted", "Exalted Orb"),
                                           ("chaos", "Chaos Orb")])
def test_ninja_never_prices_item_in_itself(item_id, name):
    _, q = _quote(item_id)
    assert name not in q.values and q.values
    assert ninja.best_unit(q) != name


def test_loose_stat_match():
    """Item text can differ from the trade site's in case and plurals."""
    d = tradedata.TradeData.__new__(tradedata.TradeData)
    d.stats, d.stats_loose, d.stat_ids = {}, {}, set()
    d._index_stats({"result": [{"entries": [
        {"id": "explicit.stat_3703496511", "text": "Intimidate Enemies on Block for # second"}]}]})
    t, vals = tradedata.normalise("Intimidate enemies on block for 8 seconds")
    assert vals == [8.0]
    assert d.lookup("explicit", t, "Shields") == "explicit.stat_3703496511"


def test_check_payload_rejects_bad_shape():
    good = {"stats": _fixture("stats.json"), "items": _fixture("items.json"), "leagues": ["Standard"]}
    tradedata.check_payload(good)
    with pytest.raises(net.TradeError):
        tradedata.check_payload({**good, "stats": {"error": "nope"}})
    with pytest.raises(net.TradeError):
        tradedata.check_payload({**good, "items": {"result": [{"entries": "x"}]}})


# ----- rate limits -----
HEADERS = {"X-Rate-Limit-Policy": "trade-search-request-limit", "X-Rate-Limit-Rules": "Ip,Account",
           "X-Rate-Limit-Ip": "8:10:60,15:60:120", "X-Rate-Limit-Ip-State": "3:10:0,5:60:0",
           "X-Rate-Limit-Account": "3:5:60", "X-Rate-Limit-Account-State": "1:5:30"}


def test_parse_rate_limits():
    limits = net.parse_rate_limits(HEADERS)
    assert limits == [net.Limit(8, 10, 60, 3, 0), net.Limit(15, 60, 120, 5, 0), net.Limit(3, 5, 60, 1, 30)]
    lower = {k.lower(): v for k, v in HEADERS.items()}
    assert net.parse_rate_limits(lower) == limits
    assert net.parse_rate_limits({}) == [] and net.parse_rate_limits(None) == []
    assert net.parse_rate_limits({"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "junk"}) == []


class _Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_rate_limiter_paces_and_blocks():
    clock = _Clock()
    lim = net.RateLimiter(clock)
    assert lim.wait_time("s") == 0
    for _ in range(3):
        lim.record("s")
    lim.update("s", {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "3:10:60",
                     "X-Rate-Limit-Ip-State": "3:10:0"})
    assert lim.wait_time("s") == pytest.approx(10)       # 3 of 3 used: wait for the oldest to expire
    clock.t += 10.5
    assert lim.wait_time("s") == 0
    # The server counted hits we didn't make (e.g. the browser): catch up with its count.
    lim.update("s", {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "3:10:60",
                     "X-Rate-Limit-Ip-State": "3:10:0"})
    assert lim.wait_time("s") == pytest.approx(10)
    # An active restriction blocks the bucket even when our own count is fine.
    lim.update("t", {"X-Rate-Limit-Rules": "Ip", "X-Rate-Limit-Ip": "8:10:60",
                     "X-Rate-Limit-Ip-State": "1:10:45"})
    assert lim.wait_time("t") == pytest.approx(45)
    lim.block("u", 12)
    assert lim.wait_time("u") == pytest.approx(12) and lim.wait_time("other") == 0


def test_request_refuses_while_blocked_without_sending():
    lim = net.RateLimiter()
    lim.block("b", 60)
    site = net.Site("the test site", "Test site", 10)
    with pytest.raises(net.TradeError) as err:
        net.request("http://127.0.0.1:9/never", site=site, bucket="b", limiter=lim)
    assert err.value.retry_after == 60 and net.is_rate_limited(str(err.value))
    with pytest.raises(net.Cancelled):
        net.request("http://127.0.0.1:9/never", site=site, bucket="b", limiter=lim, cancelled=lambda: True)


# ----- results -----
def _listing(amount, cur, online="online", ilvl=80, indexed="2024-12-01T10:00:00Z"):
    account = {"online": {"status": online} if online == "afk" else ({} if online is None else {"x": 1})}
    price = {"amount": amount, "currency": cur} if amount is not None else None
    return {"listing": {"price": price, "account": account, "indexed": indexed}, "item": {"ilvl": ilvl}}


def test_price_summary():
    rows = listing_rows([_listing(1, "exalted"), _listing(3, "exalted"), _listing(2, "exalted"),
                         _listing(1, "divine", online="afk"), _listing(None, "")])
    assert rows[3].afk and rows[0].online and rows[4].price_text == "—"
    assert rows[0].price_text == "1 Exalted" and rows[0].ilvl == "80"
    assert price_summary(rows) == "Median 2 Exalted · lowest 1 (3 of 5 priced in Exalted)"
    assert price_summary([]).startswith("No listings match")
    assert price_summary(listing_rows([_listing(None, "")])) == ""
    # A tie goes to the currency seen first (listings are sorted cheapest first).
    tie = listing_rows([_listing(1, "exalted"), _listing(1, "divine")])
    assert "Exalted" in price_summary(tie)


def test_ago():
    now = datetime(2024, 12, 1, 13, 0, tzinfo=timezone.utc)
    assert ago("2024-12-01T10:00:00Z", now) == "3 hours ago"
    assert ago("2024-12-01T10:00:00", now) == "3 hours ago"      # no zone: taken as UTC
    assert ago("2024-11-30T13:00:00Z", now) == "1 day ago"
    assert ago("garbage", now) == "" and ago(None, now) == ""


def test_price_check_copier_releases_our_hotkeys(monkeypatch):
    # Compare's default hotkey is Ctrl+Alt+C, the keystroke that copies the item: unless our
    # hotkeys are released while it is sent, Windows hands it to us instead of the game.
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from multitool.core import itemcopy, sendkeys
    calls = []

    class Hotkeys:
        suspended = False

        def suspend(self):
            calls.append("suspend")

        def resume(self):
            calls.append("resume")

    monkeypatch.setattr(sendkeys, "release_modifiers", lambda: None)
    monkeypatch.setattr(sendkeys, "ctrl_alt_chord", lambda k: calls.append("send " + k) or True)
    copier = itemcopy.ItemCopier(Hotkeys())
    copier.copy(lambda _t: None, lambda _e: None)
    assert calls == ["suspend", "send C"]


def test_price_check_tool_passes_the_hotkeys_to_its_copier(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from multitool.app import AppContext
    from multitool.core.settings import Settings
    from multitool.tools.economy.tool import EconomyTool
    ctx = AppContext.__new__(AppContext)
    ctx.settings, ctx.hotkeys = Settings(), object()
    tool = EconomyTool(ctx)
    assert tool.copier._hotkeys is ctx.hotkeys
    tool.shutdown()


def test_empty_stats_download_is_rejected():
    payload = {"stats": {"result": []}, "items": _fixture("items.json"), "leagues": ["Standard"]}
    with pytest.raises(net.TradeError):
        tradedata.check_payload(payload)


def test_flasks_use_global_stats():
    assert {"Life Flasks", "Mana Flasks"} <= tradedata.GLOBAL_CLASSES


def test_worker_runs_jobs_in_order_and_reports_errors():
    import threading
    from multitool.tools.economy.net import Cancelled, TradeError
    from multitool.tools.economy.tool import _Worker
    w, got, finished = _Worker(), [], threading.Event()

    def cancelled():
        raise Cancelled()

    def failed():
        raise TradeError("rate limited")

    w.start(lambda: 1, lambda r, e: got.append((r, e)))
    w.start(cancelled, lambda r, e: got.append("cancelled"))   # finishes silently
    w.start(failed, lambda r, e: got.append((r, e)))
    w.start(lambda: {}["x"], lambda r, e: (got.append((r, e.startswith("Unexpected trade site response"))), finished.set()))
    assert finished.wait(5)
    assert got == [(1, ""), (None, "rate limited"), (None, True)]
    w.close()
    w.start(lambda: 2, lambda r, e: got.append(r))             # ignored once closing
    assert len(got) == 3


def test_ninja_sparkline_gaps_are_filled():
    # poe.ninja sends null for days an item didn't trade (seen on Greater Orb of Augmentation).
    from multitool.tools.economy.ninja import build_quote
    data = {"core": {"items": [{"id": "divine", "name": "Divine Orb"}], "primary": "divine", "rates": {}}}
    line = {"id": "x", "primaryValue": 0.002, "sparkline": {"totalChange": -90.0,
                                                            "data": [None, 0, None, 25.0, -90.0]}}
    q = build_quote(data, line, {"id": "x", "name": "X"}, ("Currency", "Currency", "currency"))
    assert q.history == [0.0, 0.0, 25.0, -90.0]
