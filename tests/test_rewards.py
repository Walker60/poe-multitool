"""Reward Prices: window detection, name matching, Ritual items and pictures, pricing, tag layout.

The reference screenshots in tests/fixtures/rewards (4K, from the game) are scaled and placed in
frames of other sizes and aspect ratios, and must give the same rewards at every size. Those tests
use the real Windows OCR and skip where it isn't available; the rest stub OCR with OcrLine lists.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from multitool.core.gamewindow import Rect
from multitool.core.ocr import OcrLine
from multitool.tools.rewards import detect, pricing
from multitool.tools.rewards.detect import NameIndex, split_count

FIXTURES = Path(__file__).parent / "fixtures" / "rewards"
# (frame width, frame height, scale of the 4K reference): screen sizes and aspect ratios.
SCREENS = [(3840, 2160, 1.0), (2560, 1440, 2 / 3), (3440, 1440, 2 / 3), (5120, 1440, 2 / 3),
           (1920, 1080, 0.5), (1366, 768, 768 / 2160)]


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def line(text, x, y, w, h):
    return OcrLine(text, Rect(round(x), round(y), round(w), round(h)), h)


# ----- text -----
@pytest.mark.parametrize("text,want", [
    ("3x Exalted Orb", ("Exalted Orb", 3)), ("Exalted Orb x3", ("Exalted Orb", 3)),
    ("12 Chaos Orb", ("Chaos Orb", 12)), ("Divine Orb (2)", ("Divine Orb", 2)),
    ("Omen of Light", ("Omen of Light", 1)), ("2 × Regal Orb", ("Regal Orb", 2)),
    ("lx Swift Alloy", ("Swift Alloy", 1)), ("Ix Orb of Alchemy", ("Orb of Alchemy", 1)),   # OCR's "1x"
])
def test_split_count(text, want):
    assert split_count(text) == want


def _names():
    idx = NameIndex()
    for n in ("Exalted Orb", "Divine Orb", "Chaos Orb", "Omen of Light", "Greater Rune of Leadership",
              "Exotic Coinage"):
        idx.add(n, "exchange")
    idx.add("Astramentis", "unique", "Stellar Amulet")
    return idx


def test_name_index_tolerates_ocr_slips():
    idx = _names()
    assert idx.match("Exalted 0rb", 0.8)[:2] == ("Exalted Orb", "exchange")
    assert idx.match("DIVINE ORB", 0.8)[0] == "Divine Orb"
    assert idx.match("Astramentls", 0.8)[1:3] == ("unique", "Stellar Amulet")
    assert idx.match("Click to claim", 0.8) is None


def test_exchange_name_wins_over_unique_of_same_name():
    idx = NameIndex()
    idx.add("Same", "unique", "Ring")
    idx.add("Same", "exchange")
    assert idx.match("Same", 0.8)[1] == "exchange"


# ----- finding the windows from OCR lines -----
def test_remnant_found_by_its_aligned_reward_lines():
    layout = detect.load_layout()
    lines = [line("Ruwesbape CobOim", 366, 49, 340, 48),                    # the title: unreadable
             line("lx Swift Alloy", 801, 146, 226, 39), line("2x Runic Alloy", 786, 716, 241, 39),
             line("Unique Spear", 800, 526, 227, 36),                         # rows 95 px apart
             line("3x Exalted Orb", 20, 900, 200, 39)]                       # chat elsewhere
    a = detect.find_anchor(lines, layout, 1307)
    assert a is not None and a.kind == detect.REMNANT
    assert a.title.rect.right == 1027 and a.title.rect.y == 146
    assert a.u == pytest.approx(2.0, rel=0.02)


def test_no_window_without_reward_lines_or_title():
    layout = detect.load_layout()
    assert detect.find_anchor([line("Inventory", 0, 0, 100, 20),
                               line("Unique Spear", 0, 40, 100, 20)], layout, 1080) is None


def test_ritual_found_from_the_button_when_the_title_is_missed():
    layout = detect.load_layout()
    by_title = detect.find_anchor([line("FAVOURS", 665, 51, 189, 36)], layout, 1611)
    by_button = detect.find_anchor([line("OFFER TRIBUTE TO THE KING", 570, 1520, 392, 19)], layout, 1611)
    for a in (by_title, by_button):
        assert a.kind == detect.RITUAL and a.u == pytest.approx(2.0, rel=0.01)
        assert a.title.rect.x + a.title.rect.w / 2 == pytest.approx(759.5, abs=1)
        assert a.title.rect.y == pytest.approx(51, abs=1)


def test_remnant_rewards_from_lines():
    lines = [line("lx Exalted Orb", 100, 100, 150, 20), line("2x Divine Orb", 110, 150, 140, 20),
             line("ozg", 0, 150, 50, 30)]                                   # rune glyphs read as text
    got = detect.remnant_rewards(lines, _names())
    assert [(r.name, r.count) for r in got] == [("Exalted Orb", 1), ("Divine Orb", 2)]


@pytest.mark.parametrize("text", ["Unique Talisman", "Unique Spear", "UNIQUE BELT", "2x Unique Ring",
                                  "Uniqe Belt"])
def test_generic_unique_rewards_are_ignored(text):
    assert detect.is_generic(text)
    idx = _names()
    idx.add("Unique Belt", "exchange")     # even if something by that name were known
    lines = [line(text, 100, 100, 120, 16), line("Divine Orb", 100, 112, 80, 16)]
    got = detect.remnant_rewards(lines, idx)
    assert [r.name for r in got] == ["Divine Orb"]        # not joined, not priced


@pytest.mark.parametrize("text", ["Divine Orb", "Omen of Light", "Astramentis", "Unique"])
def test_named_rewards_are_not_generic(text):
    assert not detect.is_generic(text)


# ----- the reference screenshots, at every screen size -----
REMNANT_WANT = {
    "remnant_1.png": [("Swift Alloy", 1), ("Cyclonic Alloy", 1), ("Orb of Alchemy", 1), ("Expansive Alloy", 1),
                      ("Protective Alloy", 1), ("Adaptive Alloy", 1), ("Runic Alloy", 2)],
    "remnant_2.png": [("The Greatwolf's Rune of Willpower", 1), ("The Greatwolf's Rune of Claws", 1)],
}
# (col, row, width, height) in grid cells
RITUAL_WANT = {
    "ritual_1.png": [(0, 0, 2, 4), (2, 0, 2, 2), (2, 2, 2, 3), (0, 4, 2, 2), (0, 6, 1, 1), (1, 6, 1, 1),
                     (0, 7, 2, 2), (0, 9, 1, 1)],
    "ritual_2.png": [(0, 0, 2, 3), (2, 0, 2, 3), (0, 3, 2, 4), (2, 3, 2, 3), (2, 6, 2, 3), (0, 7, 2, 3),
                     (2, 9, 1, 1), (3, 9, 1, 1)],
    "ritual_3.png": [(0, 0, 2, 2), (0, 2, 1, 2), (0, 4, 2, 1), (0, 5, 2, 1), (0, 6, 1, 1), (0, 7, 2, 3)],
    "ritual_4.png": [(0, 0, 2, 1), (0, 1, 1, 1), (0, 2, 2, 2), (0, 4, 2, 1), (0, 5, 1, 1), (0, 6, 2, 1),
                     (0, 7, 1, 1)],
}


def _need_ocr():
    from multitool.core import ocr
    try:
        ocr._get_engine()
    except Exception as e:
        pytest.skip(f"Windows OCR unavailable: {e}")


_frames: dict = {}


def _frame(name, w, h, scale):
    """The reference picture scaled, centred in a w×h frame of dark game background."""
    key = (name, w, h, scale)
    if key not in _frames:
        from multitool.core import capture
        img = capture.load(FIXTURES / name)
        if scale != 1:
            img = capture.resize(img, round(img.shape[1] * scale), round(img.shape[0] * scale))
        frame = np.full((h, w, 3), (18, 22, 26), np.uint8)
        y, x = (h - img.shape[0]) // 2, (w - img.shape[1]) // 2
        frame[y:y + img.shape[0], x:x + img.shape[1]] = img
        _frames[key] = frame
    return _frames[key]


def _tool(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.app import AppContext
    from multitool.core.settings import Settings
    from multitool.tools.rewards.tool import RewardsTool
    ctx = AppContext.__new__(AppContext)
    ctx.settings, ctx.hotkeys = Settings(), None
    tool = RewardsTool(ctx)
    idx = NameIndex()
    for name, _ in sum(REMNANT_WANT.values(), []):
        idx.add(name, "exchange")
    for name in ("Celestial Alloy", "Runic Alloy", "Swift Alloy", "Orb of Augmentation", "Exalted Orb"):
        idx.add(name, "exchange")                   # near misses to tell apart
    monkeypatch.setattr(tool, "_name_index", lambda league, cancelled: idx)
    monkeypatch.setattr(tool, "_load_omen_icons", lambda *a: None)
    return tool


@pytest.mark.parametrize("w,h,scale", SCREENS)
@pytest.mark.parametrize("name", sorted(REMNANT_WANT))
def test_remnant_rewards_at_every_screen_size(tmp_path, monkeypatch, qapp, name, w, h, scale):
    _need_ocr()
    tool = _tool(tmp_path, monkeypatch)
    result = tool._analyse(_frame(name, w, h, scale), "L", tool._gen)
    assert result.kind == detect.REMNANT
    assert [(r.name, r.count) for r in result.rewards] == REMNANT_WANT[name]
    assert result.anchor.u == pytest.approx(2 * scale, rel=0.1)
    tool.shutdown()


@pytest.mark.parametrize("w,h,scale", SCREENS)
@pytest.mark.parametrize("name", sorted(RITUAL_WANT))
def test_ritual_items_at_every_screen_size(qapp, name, w, h, scale):
    _need_ocr()
    from multitool.core import ocr
    layout = detect.load_layout()
    frame = _frame(name, w, h, scale)
    a = detect.find_anchor(ocr.recognize(frame, max(1.0, 1440 / h)), layout, h)
    assert a is not None and a.kind == detect.RITUAL
    grid = detect.refine_grid(frame, detect.ritual_grid(a, layout))
    assert grid.cell == pytest.approx(105.2 * scale, rel=0.01)
    spec = layout.windows[detect.RITUAL]
    rects = detect.ritual_items(frame, grid, detect.load_corners(layout), spec["corner"],
                                grid.cell / spec["cell"])
    cells = [(round((r.x - grid.x) / grid.cell), round((r.y - grid.y) / grid.cell),
              round(r.w / grid.cell), round(r.h / grid.cell)) for r in rects]
    assert cells == RITUAL_WANT[name]


def test_learned_picture_is_recognised_at_another_resolution(qapp, tmp_path):
    from multitool.core import capture
    from multitool.tools.rewards.icons import IconLibrary
    layout = detect.load_layout()

    def items(scale):
        img = capture.load(FIXTURES / "ritual_2.png")
        if scale != 1:
            img = capture.resize(img, round(img.shape[1] * scale), round(img.shape[0] * scale))
        u = 2 * scale
        a = detect.find_anchor([line("FAVOURS", 720 * scale, 43 * scale, 189 * scale, 36 * scale)],
                               layout, img.shape[0])
        grid = detect.refine_grid(img, detect.ritual_grid(a, layout))
        rects = detect.ritual_items(img, grid, detect.load_corners(layout), 12, u)
        return [img[r.y:r.bottom, r.x:r.right].copy() for r in rects]

    big, small = items(1.0), items(0.5)
    lib = IconLibrary(tmp_path)
    lib.learn(big[0], "Some Robe", "unique", "Silk Robe")
    lib.learn(big[6], "Omen of Something", "exchange")
    known, _ = lib.match(small[0])
    assert known is not None and (known.name, known.base) == ("Some Robe", "Silk Robe")
    assert lib.match(small[6])[0].name == "Omen of Something"
    assert lib.match(small[7])[0].name == "Omen of Something"       # the same omen again
    assert lib.match(small[2])[0] is None                            # never seen: ask the game
    again = IconLibrary(tmp_path)                                    # survives a restart
    assert again.learned_count == 2
    again.clear_learned()
    assert IconLibrary(tmp_path).learned_count == 0


# ----- pricing -----
class _FakeQuote:
    def __init__(self, values, slug="omens"):
        self.values, self.slug = values, slug


class _FakeNinja:
    def __init__(self, quotes):
        self.quotes = quotes

    def category(self, league, api_type, cancelled=None):
        if api_type == "Currency":
            return {"items": [{"id": "divine", "name": "Divine Orb"}, {"id": "chaos", "name": "Chaos Orb"}]}
        return None

    def lookup(self, league, name, class_hint="", cancelled=None):
        return self.quotes.get(name)


def test_ninja_and_trade_prices_in_exalted(monkeypatch):
    ninja = _FakeNinja({"Divine Orb": _FakeQuote({"Exalted Orb": 200.0}),
                        "Chaos Orb": _FakeQuote({"Exalted Orb": 10.0}),
                        "Omen of Light": _FakeQuote({"Exalted Orb": 35.0})})
    rates = pricing.Rates(ninja)
    assert rates.divine("L") == 200
    assert pricing.ninja_price(ninja, rates, "L", "Omen of Light").exalted == 35
    assert pricing.ninja_price(ninja, rates, "L", "Nope") is None

    sent = {}

    def search(league, query, cancelled=None):
        sent.update(query)
        return {"id": "abc", "result": [str(i) for i in range(6)]}

    amounts = [(1, "divine"), (150, "exalted"), (30, "chaos"), (2, "divine"), (5, "divine"), (9, "divine")]
    monkeypatch.setattr(pricing.tradeapi, "search", search)
    monkeypatch.setattr(pricing.tradeapi, "fetch_listings", lambda sid, ids, c=None: [
        {"listing": {"price": {"amount": a, "currency": c}}} for a, c in amounts])
    p = pricing.trade_price(rates, "L", "Astramentis", "Stellar Amulet")
    assert sent["query"]["name"] == "Astramentis" and sent["query"]["type"] == "Stellar Amulet"
    # 150, 200, 300, 400, 1000 (cheapest five of six) -> median 300
    assert p.source == "trade" and p.exalted == 300 and p.url.endswith("/abc")


def test_trade_price_without_listings(monkeypatch):
    monkeypatch.setattr(pricing.tradeapi, "search", lambda *a, **k: {"id": "x", "result": []})
    p = pricing.trade_price(pricing.Rates(_FakeNinja({})), "L", "Nothing")
    assert p.exalted is None and p.note == "no listings"


@pytest.mark.parametrize("ex,div,want", [(None, 200, "?"), (35, 200, "35 ex"), (2.5, 200, "2.5 ex"),
                                         (0.3, 200, "0.30 ex"), (300, 200, "1.5 div"), (300, None, "300 ex")])
def test_fmt_price(ex, div, want):
    assert pricing.fmt_price(ex, div) == want


# ----- tags -----
def test_tag_box_sides():
    from multitool.tools.rewards.labels import tag_box
    item = Rect(100, 100, 50, 20)
    assert tag_box(item, 40, 10, "right", 4) == (154, 105)          # right of a text line
    assert tag_box(item, 40, 10, "inside", 4) == (105, 106)         # bottom of a picture


def test_tool_registers_its_hotkey_and_defaults(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.app import AppContext
    from multitool.core.settings import DEFAULTS, Settings
    from multitool.tools.rewards.tool import RewardsTool
    used = [v for k, v in DEFAULTS["hotkeys"].items() if v and k != "rewards_check"]
    assert DEFAULTS["hotkeys"]["rewards_check"] not in used
    ctx = AppContext.__new__(AppContext)
    ctx.settings, ctx.hotkeys = Settings(), None
    tool = RewardsTool(ctx)
    assert [a.key for a in tool.hotkey_actions()] == ["rewards_check", "rewards_clear"]
    assert tool.settings_widget() is not None and tool.page() is not None
    tool.shutdown()
