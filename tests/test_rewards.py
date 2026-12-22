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
from multitool.tools.rewards.labels import Tag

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


@pytest.mark.parametrize("text,want", [
    ("Skill Level 20: Rain of Blades", ("Rain of Blades", 20)),
    ("SKILL LEVEL 20; Hollow Shell", ("Hollow Shell", 20)), ("Skill Level 5 Voltaic Barrier", ("Voltaic Barrier", 5)),
    ("lx Swift Alloy", None), ("Skilled Hands", None),
])
def test_skill_reward(text, want):
    assert detect.skill_reward(text) == want


def test_skill_lines_are_gems_with_their_level():
    gems = NameIndex()
    gems.add("Rain of Blades", "gem")
    lines = [line("Skill Level 20: Rain of Blad3s", 100, 100, 200, 20),
             line("lx Exalted Orb", 150, 150, 150, 20)]
    got = detect.remnant_rewards(lines, _names(), gems=gems)
    assert [(r.name, r.kind, r.extra.get("level")) for r in got] == [
        ("Rain of Blades", "gem", 20), ("Exalted Orb", "exchange", None)]


def test_gem_query_asks_for_the_level():
    q = pricing.gem_query("Rain of Blades", 20)["query"]
    assert q["type"] == "Rain of Blades"
    assert q["filters"]["misc_filters"]["filters"]["gem_level"] == {"min": 20}


@pytest.mark.parametrize("text", ["Divine Orb", "Omen of Light", "Astramentis", "Unique"])
def test_named_rewards_are_not_generic(text):
    assert not detect.is_generic(text)


# ----- the reference screenshots, at every screen size -----
REMNANT_WANT = {
    "remnant_1.png": [("Swift Alloy", 1), ("Cyclonic Alloy", 1), ("Orb of Alchemy", 1), ("Expansive Alloy", 1),
                      ("Protective Alloy", 1), ("Adaptive Alloy", 1), ("Runic Alloy", 2)],
    "remnant_2.png": [("The Greatwolf's Rune of Willpower", 1), ("The Greatwolf's Rune of Claws", 1)],
    "remnant_3.png": [("Ancient Rune of Decay", 1), ("Ancient Rune of Discovery", 1),
                      ("Ancient Rune of Shattering", 1), ("Ancient Rune of the Titan", 1),
                      ("Ancient Rune of Detonation", 1)],
    "remnant_4.png": [("Rain of Blades", 1), ("Wardbound Minions", 1), ("Voltaic Barrier", 1),
                      ("Hollow Shell", 1), ("Explosive Transmutation", 1), ("Animus Splinters", 1),
                      ("Saqawal's Rune of Memory", 1)],
}
# "Skill Level 20: <gem>" rewards: gems, priced on the trade site at that level
REMNANT_GEMS = {"Rain of Blades", "Wardbound Minions", "Voltaic Barrier", "Hollow Shell",
                "Explosive Transmutation", "Animus Splinters"}
# (col, row, width, height) in grid cells
RITUAL_WANT = {
    "ritual_1.png": [(0, 0, 2, 4), (2, 0, 2, 2), (2, 2, 2, 3), (0, 4, 2, 2), (0, 6, 1, 1), (1, 6, 1, 1),
                     (0, 7, 2, 2), (0, 9, 1, 1)],
    "ritual_2.png": [(0, 0, 2, 3), (2, 0, 2, 3), (0, 3, 2, 4), (2, 3, 2, 3), (2, 6, 2, 3), (0, 7, 2, 3),
                     (2, 9, 1, 1), (3, 9, 1, 1)],
    "ritual_3.png": [(0, 0, 2, 2), (0, 2, 1, 2), (0, 4, 2, 1), (0, 5, 2, 1), (0, 6, 1, 1), (0, 7, 2, 3)],
    "ritual_4.png": [(0, 0, 2, 1), (0, 1, 1, 1), (0, 2, 2, 2), (0, 4, 2, 1), (0, 5, 1, 1), (0, 6, 2, 1),
                     (0, 7, 1, 1)],
    # many omens around big uniques, two of them greyed out
    "ritual_5.png": [(0, 0, 2, 2), (2, 0, 1, 4), (3, 0, 2, 4), (5, 0, 1, 1), (5, 1, 1, 1), (0, 2, 1, 1),
                     (1, 2, 1, 1), (5, 2, 1, 1), (0, 3, 1, 1), (1, 3, 1, 1), (0, 4, 1, 1), (1, 4, 1, 1),
                     (2, 4, 2, 4), (4, 4, 2, 3), (0, 5, 2, 3), (4, 7, 1, 1), (0, 8, 1, 1), (1, 8, 2, 2),
                     (3, 8, 1, 1), (4, 8, 1, 1), (0, 9, 1, 1), (3, 9, 1, 1), (4, 9, 1, 1)],
    "ritual_6.png": [(0, 0, 2, 2), (2, 0, 2, 2), (0, 2, 2, 3), (2, 2, 2, 2), (2, 4, 1, 1), (0, 5, 2, 3),
                     (2, 5, 1, 1), (2, 6, 1, 1), (2, 7, 1, 1), (0, 8, 2, 2)],
    "ritual_7.png": [(0, 0, 2, 2), (2, 0, 2, 3), (0, 2, 2, 4), (2, 3, 2, 3), (0, 6, 2, 2), (2, 6, 1, 1),
                     (2, 7, 1, 1), (0, 8, 2, 2)],
    "ritual_8.png": [(0, 0, 1, 1), (1, 0, 1, 1), (2, 0, 2, 2), (0, 1, 2, 3), (2, 2, 2, 2), (0, 4, 2, 3),
                     (2, 4, 2, 3), (0, 7, 2, 3)],
    # 0 tribute: every item greyed out; two on red slots (the character can't use them), and two
    # with an emblem over their bottom-right ornament
    "ritual_9.png": [(0, 0, 2, 3), (2, 0, 2, 3), (5, 0, 2, 4), (0, 3, 2, 4), (2, 3, 1, 4), (3, 3, 2, 4),
                     (0, 7, 2, 2), (2, 7, 2, 3), (0, 9, 1, 1)],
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
    from multitool.tools.rewards.icons import IconLibrary
    tool.icons = IconLibrary(tmp_path / "rewards_icons", bundled=None)   # not the repo's shipped pictures
    idx = NameIndex()
    for name, _ in sum(REMNANT_WANT.values(), []):
        if name not in REMNANT_GEMS:
            idx.add(name, "exchange")
    for name in ("Celestial Alloy", "Runic Alloy", "Swift Alloy", "Orb of Augmentation", "Exalted Orb"):
        idx.add(name, "exchange")                   # near misses to tell apart
    for name in ("Explosive Transmutation", "Hollow Shell"):
        idx.add(name, "exchange")                   # gem lines must still be read as gems
    gems = NameIndex()
    for name in REMNANT_GEMS | {"Rain of Arrows", "Voltaic Mark", "Explosive Shot"}:
        gems.add(name, "gem")
    monkeypatch.setattr(tool, "_name_index", lambda league, cancelled: idx)
    monkeypatch.setattr(tool, "_gem_index", lambda: gems)
    monkeypatch.setattr(tool, "_load_omen_icons", lambda *a: None)
    monkeypatch.setattr(tool, "_load_unique_icons", lambda *a: None)       # no poe.ninja in tests
    monkeypatch.setattr(tool, "_download_unique_icons", lambda *a: None)
    return tool


@pytest.mark.parametrize("w,h,scale", SCREENS)
@pytest.mark.parametrize("name", sorted(REMNANT_WANT))
def test_remnant_rewards_at_every_screen_size(tmp_path, monkeypatch, qapp, name, w, h, scale):
    _need_ocr()
    tool = _tool(tmp_path, monkeypatch)
    result = tool._analyse(_frame(name, w, h, scale), "L", tool._gen)
    assert result.kind == detect.REMNANT
    assert [(r.name, r.count) for r in result.rewards] == REMNANT_WANT[name]
    for r in result.rewards:
        assert (r.kind == "gem") == (r.name in REMNANT_GEMS)
        if r.kind == "gem":
            assert r.extra["level"] == 20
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
    rects = [it.rect for it in detect.ritual_items(frame, grid, detect.load_corners(layout),
                                                   spec["corner"], grid.cell / spec["cell"])]
    cells = [(round((r.x - grid.x) / grid.cell), round((r.y - grid.y) / grid.cell),
              round(r.w / grid.cell), round(r.h / grid.cell)) for r in rects]
    assert cells == RITUAL_WANT[name]


NINJA_ART = FIXTURES / "ninja"      # a few unique pictures as poe.ninja serves them


def _ninja_library(tmp_path, names=None):
    """A picture library knowing the poe.ninja unique pictures in NINJA_ART, drawn as Ritual slots."""
    import json
    from multitool.tools.economy.ninja import icon_cells
    from multitool.tools.rewards.icons import IconLibrary
    layout = detect.load_layout()
    spec = layout.windows[detect.RITUAL]
    lib = IconLibrary(tmp_path / "icons", bundled=None)
    for e in json.loads((NINJA_ART / "index.json").read_text(encoding="utf-8")):
        if names is None or e["name"] in names:
            assert lib.add_ninja_unique(e["name"], e["base"], (NINJA_ART / e["file"]).read_bytes(),
                                        icon_cells(e["icon"]), detect.load_corners(layout),
                                        spec["corner"] / spec["cell"])
    return lib


_items: dict = {}


def _fixture_items(name):
    """(cells (col, row, w, h), ornamented, picture) for every item in a Ritual reference screenshot
    (read once: Windows OCR on a 4K picture is slow)."""
    if name not in _items:
        _items[name] = _read_fixture_items(name)
    return [(c, orn, img.copy()) for c, orn, img in _items[name]]


def _read_fixture_items(name):
    from multitool.core import capture, ocr
    layout = detect.load_layout()
    spec = layout.windows[detect.RITUAL]
    frame = capture.load(FIXTURES / name)
    a = detect.find_anchor(ocr.recognize(frame, max(1.0, 1440 / frame.shape[0])), layout, frame.shape[0])
    grid = detect.refine_grid(frame, detect.ritual_grid(a, layout))
    out = []
    for it in detect.ritual_items(frame, grid, detect.load_corners(layout), spec["corner"],
                                  grid.cell / spec["cell"]):
        r = it.rect
        cells = (round((r.x - grid.x) / grid.cell), round((r.y - grid.y) / grid.cell),
                 round(r.w / grid.cell), round(r.h / grid.cell))
        out.append((cells, it.ornamented, frame[r.y:r.bottom, r.x:r.right].copy()))
    return out


def test_icon_cells_are_read_from_the_picture_url():
    from multitool.tools.economy.ninja import icon_cells
    url = ("https://web.poecdn.com/gen/image/WzI1LDE0LHsiZiI6IjJESXRlbXMvQmVsdHMvVW5pcXVlcy9HbmFzaGluZ1"
           "Nhc2giLCJ3IjoyLCJoIjoxLCJzY2FsZSI6MSwicmVhbG0iOiJwb2UyIn1d/c996ea805c/GnashingSash.png")
    assert icon_cells(url) == (2, 1)
    assert icon_cells("https://web.poecdn.com/image/Art/2DItems/Belt.png") is None
    assert icon_cells("https://web.poecdn.com/gen/image/WzI1notbase64/x.png") is None


def test_unique_art_lists_each_unique_once(monkeypatch):
    from multitool.tools.economy import ninja
    lines = {"UniqueAccessories": [
        {"name": "Soul Tether", "baseType": "Long Belt", "icon": "https://x/a.png"},
        {"name": "Soul Tether", "baseType": "Long Belt", "icon": "https://x/b.png", "corrupted": True},
        {"name": "No Picture", "baseType": "Ring"},
        "junk"]}

    class Fake:
        def category(self, league, api_type, cancelled=None, endpoint=""):
            if api_type == "UniqueWeapons":
                raise ninja.TradeError("down")
            return {"lines": lines.get(api_type, [])}

    arts = ninja.unique_art(Fake(), "L")
    assert [(a.name, a.base, a.icon) for a in arts] == [("Soul Tether", "Long Belt", "https://x/a.png")]


def test_uniques_are_recognised_from_poe_ninja_pictures(qapp, tmp_path):
    _need_ocr()
    lib = _ninja_library(tmp_path)
    got = {cells[:2]: lib.match(img, cells[2:], orn)[0] for cells, orn, img in _fixture_items("ritual_2.png")}
    names = {at: k.name if k else None for at, k in got.items()}
    assert names == {(0, 0): "Gloamgown", (2, 0): "Wandering Reliquary", (0, 3): "Fairgraves' Curse",
                     (2, 3): "Icetomb", (2, 6): "Feathered Fortress", (0, 7): "Arvil's Wheel",
                     (2, 9): None, (3, 9): None}                  # the omens aren't uniques
    assert got[(0, 0)].base == "Elementalist Robe" and got[(0, 0)].kind == "unique"


def test_greyed_out_and_red_slot_uniques_are_recognised(qapp, tmp_path):
    _need_ocr()
    lib = _ninja_library(tmp_path)
    got = {c[:2]: lib.match(img, c[2:], orn)[0] for c, orn, img in _fixture_items("ritual_9.png")}
    names = {at: k.name if k else None for at, k in got.items()}
    assert names == {(0, 0): None,              # Guiding Palm of the Eye or of the Mind: same picture
                     (2, 0): "Rearguard", (5, 0): "Shyaba",                     # red slots
                     (0, 3): None,              # not one of the pictures here
                     (2, 3): "Tyranny's Grip", (3, 3): "Dionadair", (0, 7): "Mask of the Sanguimancer",
                     (2, 7): "Edyrn's Tusks", (0, 9): None}


def _ninja_drawn(name, slot, greyed):
    """poe.ninja's picture of a unique drawn as the Ritual window would show it, at 4K size."""
    import json
    from multitool.core import capture
    from multitool.tools.economy.ninja import icon_cells
    from multitool.tools.rewards.icons import SLOTS, decode_png, draw_slot
    layout = detect.load_layout()
    spec = layout.windows[detect.RITUAL]
    e = next(e for e in json.loads((NINJA_ART / "index.json").read_text(encoding="utf-8")) if e["name"] == name)
    cells = icon_cells(e["icon"])
    img = draw_slot(decode_png((NINJA_ART / e["file"]).read_bytes()), SLOTS[slot], greyed,
                    detect.load_corners(layout), cells, spec["corner"] / spec["cell"])
    return capture.resize(img, cells[0] * 105, cells[1] * 105), cells


def test_learned_uniques_are_recognised_greyed_out_or_on_the_other_slot_colour(qapp, tmp_path):
    _need_ocr()
    from multitool.tools.rewards.icons import IconLibrary
    lib = IconLibrary(tmp_path, bundled=None)
    greyed = {c[:2]: img for c, _, img in _fixture_items("ritual_9.png")}
    colour = {c[:2]: img for c, _, img in _fixture_items("ritual_2.png")}
    lib.learn(greyed[(2, 0)], "Rearguard", "unique", "Fur Quiver")      # greyed out, on red
    lib.learn(greyed[(2, 7)], "Edyrn's Tusks", "unique")                 # greyed out, on navy
    lib.learn(colour[(0, 0)], "Gloamgown", "unique", "Elementalist Robe")  # in colour, on navy
    for name, slot, grey in [("Rearguard", "navy", False), ("Edyrn's Tusks", "red", False),
                             ("Gloamgown", "red", True), ("Gloamgown", "navy", True)]:
        seen, cells = _ninja_drawn(name, slot, grey)
        known, _ = lib.match(seen, cells, True)
        assert known is not None and known.name == name, (name, slot, grey)


def test_colour_blind_matching_never_names_another_item(qapp, tmp_path):
    _need_ocr()
    from multitool.tools.rewards.icons import IconLibrary
    lib = IconLibrary(tmp_path, bundled=None)
    for n in ("ritual_2.png", "ritual_5.png", "ritual_7.png"):          # none of ritual_9's uniques
        for c, orn, img in _fixture_items(n):
            lib.learn(img, f"{n} {c}", "unique" if orn else "exchange")
    for c, orn, img in _fixture_items("ritual_9.png"):
        assert lib.match(img, c[2:], orn)[0] is None, c
    # the greyed omen has the shape of two omens that differ only in their glow's colour
    omens = IconLibrary(tmp_path / "omens", bundled=None)
    omens.learn(dict((c[:2], img) for c, _, img in _fixture_items("ritual_9.png"))[(0, 9)], "grey", "exchange")
    assert omens.match(dict((c[:2], img) for c, _, img in _fixture_items("ritual_5.png"))[(5, 2)])[0] is None
    assert omens.match(dict((c[:2], img) for c, _, img in _fixture_items("ritual_7.png"))[(2, 7)])[0] is None


def test_poe_ninja_pictures_need_the_same_size_and_a_clear_win(qapp, tmp_path):
    _need_ocr()
    lib = _ninja_library(tmp_path)
    items = {cells[:2]: (cells[2:], orn, img) for cells, orn, img in _fixture_items("ritual_5.png")}
    size, orn, img = items[(4, 4)]          # a body armour poe.ninja doesn't list: looks a bit like Bristleboar
    assert lib.match(img, size, orn)[0] is None
    robe = dict((c[:2], img) for c, _, img in _fixture_items("ritual_2.png"))[(0, 0)]
    assert lib.match(robe, (2, 3), True)[0].name == "Gloamgown"
    assert lib.match(robe, (2, 2), True)[0] is None                  # wrong size: not tried
    assert lib.match(robe, (2, 3), False)[0] is None                 # not a unique's slot: not tried


def test_unique_pictures_are_downloaded_once_then_loaded_from_disk(tmp_path, monkeypatch, qapp):
    import json
    from multitool.tools.economy.ninja import UniqueArt, icon_cells
    from multitool.tools.rewards import tool as tool_mod
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.app import AppContext
    from multitool.core.settings import Settings
    from multitool.tools.rewards.icons import IconLibrary
    ctx = AppContext.__new__(AppContext)
    ctx.settings, ctx.hotkeys = Settings(), None
    t = tool_mod.RewardsTool(ctx)
    t.icons = IconLibrary(tmp_path / "rewards_icons", bundled=None)
    entries = json.loads((NINJA_ART / "index.json").read_text(encoding="utf-8"))[:3]
    arts = [UniqueArt(e["name"], e["base"], e["icon"], icon_cells(e["icon"])) for e in entries]
    pngs = {e["icon"]: (NINJA_ART / e["file"]).read_bytes() for e in entries}
    fetched = []
    monkeypatch.setattr(tool_mod, "unique_art", lambda ninja, league, cancelled=None: arts)
    monkeypatch.setattr(tool_mod, "fetch_icon", lambda url: fetched.append(url) or pngs[url])
    monkeypatch.setattr(t._icon_pool, "start", lambda job: job())       # run it here
    t._download_unique_icons("L")
    assert len(fetched) == 3 and t.icons.ninja_unique_count == 3 and not t._downloading
    t._download_unique_icons("L")
    assert len(fetched) == 3                                            # already on disk
    t.icons = IconLibrary(tmp_path / "rewards_icons", bundled=None)       # a restart
    t._load_unique_icons("L", lambda: False)
    assert t.icons.ninja_unique_count == 3 and len(fetched) == 3
    t.shutdown()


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
        items = detect.ritual_items(img, grid, detect.load_corners(layout), 12, u)
        return [img[it.rect.y:it.rect.bottom, it.rect.x:it.rect.right].copy() for it in items]

    big, small = items(1.0), items(0.5)
    lib = IconLibrary(tmp_path, bundled=None)
    lib.learn(big[0], "Some Robe", "unique", "Silk Robe")
    lib.learn(big[6], "Omen of Something", "exchange")
    known, _ = lib.match(small[0])
    assert known is not None and (known.name, known.base) == ("Some Robe", "Silk Robe")
    assert lib.match(small[6])[0].name == "Omen of Something"
    assert lib.match(small[7])[0].name == "Omen of Something"       # the same omen again
    assert lib.match(small[2])[0] is None                            # never seen: ask the game
    again = IconLibrary(tmp_path, bundled=None)                      # survives a restart
    assert again.learned_count == 2
    again.clear_learned()
    assert IconLibrary(tmp_path, bundled=None).learned_count == 0


def test_learned_uniques_export_to_the_bundled_pictures(qapp, tmp_path):
    from multitool.core import capture
    from multitool.tools.rewards.icons import IconLibrary, export_learned, read_index
    img = capture.load(FIXTURES / "ritual_2.png")
    robe, omen, ring = img[100:180, 100:160].copy(), img[300:340, 300:340].copy(), img[200:240, 500:540].copy()
    learned, shipped = tmp_path / "learned", tmp_path / "shipped"
    lib = IconLibrary(learned, bundled=None)
    lib.learn(robe, "Some Robe", "unique", "Silk Robe")
    lib.learn(robe, "Some Robe", "unique", "Silk Robe")                # learned twice: shipped once
    lib.learn(omen, "Omen of Something", "exchange")                  # not a unique: stays local
    assert export_learned(learned, shipped) == ["Some Robe"]
    assert [(e["name"], e["base"]) for e in read_index(shipped)] == [("Some Robe", "Silk Robe")]
    assert export_learned(learned, shipped) == []                     # already shipped
    lib.learn(ring, "Some Ring", "unique", "Gold Ring")
    assert export_learned(learned, shipped) == ["Some Ring"]
    assert [e["name"] for e in read_index(shipped)] == ["Some Ring", "Some Robe"]
    assert export_learned(learned, shipped, replace=True) == ["Some Robe", "Some Ring"]
    assert len(list(shipped.glob("*.png"))) == 2                      # replaced, not piled up

    fresh = IconLibrary(tmp_path / "new_install", bundled=shipped)    # a new download
    assert (fresh.bundled_count, fresh.learned_count) == (2, 0)
    known, _ = fresh.match(robe)
    assert known is not None and (known.name, known.base, known.source) == ("Some Robe", "Silk Robe", "bundled")
    fresh.clear_learned()                                             # "Forget" keeps shipped pictures
    assert fresh.bundled_count == 2 and read_index(shipped)



def test_export_ships_the_newest_picture_and_dry_run_matches(qapp, tmp_path):
    import json
    from multitool.core import capture
    from multitool.tools.rewards.icons import IconLibrary, export_learned, read_index
    img = capture.load(FIXTURES / "ritual_2.png")
    bad, good = img[300:340, 300:340].copy(), img[100:180, 100:160].copy()
    learned, shipped = tmp_path / "learned", tmp_path / "shipped"
    lib = IconLibrary(learned, bundled=None)
    lib.learn(bad, "Some Robe", "unique", "Silk Robe")
    lib.learn(good, "Some Robe", "unique", "Silk Robe")               # re-learned: this one ships
    lib.learn(good, "Lost Ring", "unique", "Gold Ring")
    entries = json.loads((learned / "index.json").read_text(encoding="utf-8"))
    (learned / entries[-1]["file"]).unlink()                          # its picture went missing
    assert export_learned(learned, shipped, dry_run=True) == ["Some Robe"]
    assert not shipped.exists()                                       # dry run changes nothing
    assert export_learned(learned, shipped) == ["Some Robe"]
    file = read_index(shipped)[0]["file"]
    assert (shipped / file).read_bytes() == (learned / entries[1]["file"]).read_bytes()


def test_bad_index_entries_are_skipped_and_forgotten(qapp, tmp_path):
    import json
    from multitool.core import capture
    from multitool.tools.rewards.icons import IconLibrary, export_learned, read_index
    learned = tmp_path / "learned"
    learned.mkdir()
    for f in ("nameless.png", "numbered.png"):
        (learned / f).write_bytes(b"x")
    (learned / "index.json").write_text(json.dumps(
        [{"name": "", "file": "nameless.png"}, {"name": 123, "file": "numbered.png"}, "junk"]),
        encoding="utf-8")
    assert read_index(learned) == []
    assert export_learned(learned, tmp_path / "shipped") == []        # no TypeError
    lib = IconLibrary(learned, bundled=None)
    lib.learn(capture.load(FIXTURES / "ritual_2.png")[100:180, 100:160].copy(), "Some Robe", "unique")
    lib.clear_learned()
    assert list(learned.glob("*.png")) == []                          # nothing left behind


def test_learning_with_a_locked_index_keeps_the_earlier_items(qapp, tmp_path, monkeypatch):
    from pathlib import Path
    from multitool.core import capture, jsonfile
    from multitool.tools.rewards.icons import IconLibrary, read_index
    robe = capture.load(FIXTURES / "ritual_2.png")[100:180, 100:160].copy()
    lib = IconLibrary(tmp_path, bundled=None)
    lib.learn(robe, "Some Robe", "unique")
    index = tmp_path / "index.json"
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(
        PermissionError("in use")) if self == index else real(self, *a, **k))
    monkeypatch.setattr(jsonfile, "READ_RETRY_S", 0)
    lib.learn(robe, "Other Robe", "unique")
    monkeypatch.setattr(Path, "read_text", real)
    assert [e["name"] for e in read_index(tmp_path)] == ["Some Robe"]
    assert len(list(tmp_path.glob("*.png"))) == 1            # the unsaved picture isn't left behind


def test_index_paths_outside_the_folder_are_never_touched(qapp, tmp_path):
    import json
    from multitool.tools.rewards.icons import IconLibrary, export_learned, read_index
    learned, outside = tmp_path / "learned", tmp_path / "keep.png"
    learned.mkdir()
    outside.write_bytes(b"precious")
    (learned / "index.json").write_text(json.dumps([
        {"name": "a", "kind": "unique", "file": str(outside)},
        {"name": "b", "kind": "unique", "file": "../keep.png"}]), encoding="utf-8")
    assert read_index(learned) == []
    assert export_learned(learned, tmp_path / "shipped") == []
    IconLibrary(learned, bundled=None).clear_learned()
    assert outside.read_bytes() == b"precious"

# ----- pricing -----
class _Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def _trade_cache(tmp_path, monkeypatch):
    """Every test gets its own empty trade-price cache, never the real one on disk."""
    cache = pricing.TradeCache(tmp_path / "trade_cache.json")
    monkeypatch.setattr(pricing, "TRADE_CACHE", cache)
    return cache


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



def test_uniques_are_priced_from_poe_ninja_item_overview(monkeypatch):
    from multitool.tools.economy import ninja as ninja_mod
    core = {"primary": "divine", "rates": {"exalted": 250.0, "chaos": 20.0}}
    overviews = {
        "UniqueArmours": {"core": core, "lines": [
            {"name": "Pragmatism", "baseType": "Maji Platemail", "primaryValue": 40, "listingCount": 275},
            {"name": "Pragmatism", "baseType": "Runemastered Explorer Armour", "primaryValue": 80,
             "listingCount": 2},
            {"name": "Temporalis", "baseType": "Silk Robe", "primaryValue": 0.5, "listingCount": 9,
             "corrupted": True},
            {"name": "Temporalis", "baseType": "Silk Robe", "primaryValue": 2, "listingCount": 3}]},
        "UniqueAccessories": {"core": {"primary": "exalted", "rates": {}}, "lines": [
            {"name": "Astramentis", "baseType": "Stellar Amulet", "primaryValue": 35, "listingCount": 50}]},
    }
    asked = []

    def request(url, **k):
        asked.append(url)
        assert "/stash/current/item/overview?" in url
        kind = url.split("type=")[1]
        if kind not in overviews:
            raise ninja_mod.TradeError("missing", status=404)
        return overviews[kind]
    monkeypatch.setattr(ninja_mod.net, "request", request)
    n = ninja_mod.Ninja()
    p = pricing.ninja_unique_price(n, "Standard", "Pragmatism", "Runemastered Explorer Armour")
    assert (p.exalted, p.source) == (80 * 250, "ninja") and p.url.endswith("/standard/unique-armours")
    assert pricing.ninja_unique_price(n, "Standard", "Pragmatism").exalted == 40 * 250    # most listed
    assert pricing.ninja_unique_price(n, "Standard", "Pragmatism", "Other Base").exalted == 40 * 250
    assert pricing.ninja_unique_price(n, "Standard", "Temporalis", "Silk Robe").exalted == 2 * 250
    assert pricing.ninja_unique_price(n, "Standard", "astramentis").exalted == 35   # already in exalted
    assert pricing.ninja_unique_price(n, "Standard", "Not A Unique") is None
    before = len(asked)
    pricing.ninja_unique_price(n, "Standard", "Pragmatism")
    assert len(asked) == before                                       # overviews are cached

def test_trade_price_without_listings(monkeypatch):
    monkeypatch.setattr(pricing.tradeapi, "search", lambda *a, **k: {"id": "x", "result": []})
    p = pricing.trade_price(pricing.Rates(_FakeNinja({})), "L", "Nothing")
    assert p.exalted is None and p.note == "no listings"


def _counting_trade(monkeypatch, result=("1",), amount=(10, "exalted")):
    calls = []

    def search(league, query, cancelled=None):
        calls.append((league, query))
        return {"id": "abc", "result": list(result)}

    monkeypatch.setattr(pricing.tradeapi, "search", search)
    monkeypatch.setattr(pricing.tradeapi, "fetch_listings", lambda sid, ids, c=None: [
        {"listing": {"price": {"amount": amount[0], "currency": amount[1]}}} for _ in ids])
    return calls


def test_trade_prices_are_cached_for_two_days(tmp_path, monkeypatch):
    calls = _counting_trade(monkeypatch)
    clock = _Clock()
    cache = pricing.TradeCache(tmp_path / "c.json", clock)
    rates = pricing.Rates(_FakeNinja({}))
    first = pricing.trade_price(rates, "L", "Headhunter", "Leather Belt", cache=cache)
    again = pricing.trade_price(rates, "L", "Headhunter", "Leather Belt", cache=cache)
    assert len(calls) == 1 and first.exalted == again.exalted == 10
    pricing.trade_price(rates, "Other", "Headhunter", "Leather Belt", cache=cache)
    pricing.trade_price(rates, "L", "Headhunter", "Heavy Belt", cache=cache)
    assert len(calls) == 3                          # another league or base is another search
    clock.now += pricing.TRADE_CACHE_SECONDS + 1
    pricing.trade_price(rates, "L", "Headhunter", "Leather Belt", cache=cache)
    assert len(calls) == 4                          # expired: fetched again


def test_trade_cache_keeps_no_listings_but_not_errors(tmp_path, monkeypatch):
    cache = pricing.TradeCache(tmp_path / "c.json", _Clock())
    rates = pricing.Rates(_FakeNinja({}))
    calls = _counting_trade(monkeypatch, result=())
    for _ in range(2):
        assert pricing.trade_price(rates, "L", "Nothing", cache=cache).note == "no listings"
    assert len(calls) == 1

    def fail(*a, **k):
        raise pricing.tradeapi.net.TradeError("Rate limited by the trade site: retry in 5s")

    monkeypatch.setattr(pricing.tradeapi, "search", fail)
    with pytest.raises(pricing.tradeapi.net.TradeError):
        pricing.trade_price(rates, "L", "Mageblood", cache=cache)
    assert len(cache) == 1

    calls = _counting_trade(monkeypatch, amount=(1, "nonsense"))   # can't convert: not cached
    for _ in range(2):
        assert pricing.trade_price(rates, "L", "Odd", cache=cache).note == "no priced listings"
    assert len(calls) == 2


def test_trade_cache_survives_a_restart_and_drops_expired(tmp_path, monkeypatch):
    _counting_trade(monkeypatch)
    clock, file = _Clock(), tmp_path / "c.json"
    rates = pricing.Rates(_FakeNinja({}))
    pricing.trade_price(rates, "L", "Headhunter", cache=pricing.TradeCache(file, clock))
    calls = _counting_trade(monkeypatch)
    reopened = pricing.TradeCache(file, clock)
    assert pricing.trade_price(rates, "L", "Headhunter", cache=reopened).exalted == 10
    assert calls == [] and len(reopened) == 1
    clock.now += pricing.TRADE_CACHE_SECONDS + 1
    assert len(pricing.TradeCache(file, clock)) == 0
    reopened.clear()
    assert len(pricing.TradeCache(file, _Clock())) == 0


def test_price_age():
    now = 10 * 86400.0
    assert pricing.fmt_age(pricing.Price(5.0, "ninja"), now) == ""
    assert pricing.fmt_age(pricing.Price(5.0, "trade", fetched=now - 3600), now) == ""
    assert pricing.fmt_age(pricing.Price(5.0, "trade", fetched=now - 86400 - 60), now) == "1d old"
    assert pricing.fmt_age(pricing.Price(5.0, "trade", fetched=now - 2.5 * 86400), now) == "2d old"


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


def test_uniques_are_ignored_by_default(tmp_path, monkeypatch, qapp):
    from multitool.tools.rewards.tool import IGNORE, PRICE
    from multitool.core.settings import DEFAULTS
    assert DEFAULTS["rewards"]["uniques"] == IGNORE
    tool = _tool(tmp_path, monkeypatch)
    assert tool._uniques() == IGNORE
    tool.settings.set("rewards.uniques", PRICE)
    assert tool._uniques() == PRICE
    tool.shutdown()


@pytest.mark.parametrize("kind", [detect.RITUAL, detect.REMNANT])
def test_rewards_get_tags_and_no_total(tmp_path, monkeypatch, qapp, kind):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    monkeypatch.setattr(tool.overlay, "show", lambda: None)
    anchor = detect.Anchor(kind, line("x", 100, 100, 50, 20), 1.0)
    rewards = [detect.Reward("", 1, Rect(100, 200, 50, 20), "Divine Orb", "exchange"),
               detect.Reward("", 2, Rect(100, 250, 50, 20), "Exalted Orb", "exchange")]
    tool._game = Rect(0, 0, 1920, 1080)
    monkeypatch.setattr(tool, "_price", lambda *a: None)
    tool._on_analysed(tool._gen, Analysis(kind, anchor, rewards), "")
    tool._on_priced(tool._gen, 0, pricing.Price(200.0, "ninja"), "")
    tool._on_priced(tool._gen, 1, pricing.Price(1.0, "ninja"), "")
    assert [(t.text, t.best) for t in tool.overlay.tags] == [("200 ex", True), ("2.0 ex", False)]
    assert not hasattr(tool.overlay, "total")
    tool.shutdown()


def _ritual_tags(tmp_path, monkeypatch, rewards, hover_learn=True):
    """A tool showing tags for these Ritual rewards, with nothing priced or hovered for real."""
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    tool.settings.set("rewards.hover_learn", hover_learn)
    tool.settings.set("rewards.uniques", "price")
    monkeypatch.setattr(tool.overlay, "show", lambda: None)
    monkeypatch.setattr(tool, "_price", lambda *a: None)
    monkeypatch.setattr(tool, "league", lambda: "Standard")
    monkeypatch.setattr("multitool.tools.rewards.tool.QTimer.singleShot", lambda *a: None)
    tool._game = Rect(0, 0, 1920, 1080)
    anchor = detect.Anchor(detect.RITUAL, line("FAVOURS", 100, 50, 50, 20), 1.0)
    tool._on_analysed(tool._gen, Analysis(detect.RITUAL, anchor, rewards), "")
    return tool


def _picture(x, y, w=105, h=105):
    return detect.Reward("", 1, Rect(x, y, w, h), icon=np.zeros((4, 4, 3), np.uint8))


@pytest.mark.parametrize("note,want", [
    ("no listings", "Nobody is selling Headhunter, Leather Belt on the trade site in Standard"),
    ("no priced listings", "no listing has a price"),
    ("Rate limited by the trade site", "Couldn't price Headhunter, Leather Belt: Rate limited"),
])
def test_unpriced_tag_says_why(tmp_path, monkeypatch, qapp, note, want):
    r = detect.Reward("", 1, Rect(100, 200, 105, 105), "Headhunter", "unique", "Leather Belt")
    tool = _ritual_tags(tmp_path, monkeypatch, [r])
    tool._on_priced(tool._gen, 0, pricing.Price(None, "trade", note), "")
    (tag,) = tool.overlay.tags
    assert tag.text == "?" and want in tag.reason
    tool.shutdown()


def test_priced_tag_has_no_reason(tmp_path, monkeypatch, qapp):
    r = detect.Reward("", 1, Rect(100, 200, 105, 105), "Omen of Light", "exchange")
    tool = _ritual_tags(tmp_path, monkeypatch, [r])
    tool._on_priced(tool._gen, 0, pricing.Price(3.0, "ninja"), "")
    assert tool.overlay.tags[0].reason == ""
    tool.shutdown()


def test_wanted_rewards_are_highlighted(tmp_path, monkeypatch, qapp):
    rewards = [detect.Reward("", 1, Rect(100, 200, 105, 105), "Omen of Light", "exchange"),
               detect.Reward("", 1, Rect(205, 200, 105, 105), "Headhunter", "unique", "Leather Belt")]
    tool = _ritual_tags(tmp_path, monkeypatch, rewards)
    tool.settings.set("rewards.wanted", ["  omen of light ", "Mageblood"])
    tool._on_priced(tool._gen, 0, pricing.Price(3.0, "ninja"), "")
    light, hh = tool.overlay.tags
    assert light.wanted and light.text.startswith("★") and not hh.wanted
    ov = tool.overlay
    ov._game, ov._dpr = tool._game, 1.0
    ov.resize(1920, 1080)
    assert not ov.grab().isNull()                  # paints the highlight without trouble
    tool.shutdown()


def test_wanted_unique_is_kept_when_uniques_are_ignored(tmp_path, monkeypatch, qapp):
    tool = _ritual_tags(tmp_path, monkeypatch, [_picture(100, 200)])
    tool.settings.set("rewards.uniques", "off")
    tool.settings.set("rewards.wanted", ["Headhunter"])
    monkeypatch.setattr(tool.data, "find_base", lambda name: name)
    monkeypatch.setattr(tool.icons, "learn", lambda *a: None)
    text = "\n".join(["Item Class: Belts", "Rarity: Unique", "Headhunter", "Leather Belt", "--------",
                      "Item Level: 80", ""])
    tool._learned(tool._gen, text)
    (tag,) = tool.overlay.tags
    assert tag.wanted and "Headhunter" in tag.text
    tool.shutdown()


def test_names_only_names_everything_and_prices_nothing(tmp_path, monkeypatch, qapp):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    tool.settings.set("rewards.uniques", "off")
    tool.settings.set("rewards.names_only", True)
    tool.settings.set("rewards.wanted", ["Headhunter"])
    monkeypatch.setattr(tool.overlay, "show", lambda: None)
    monkeypatch.setattr(tool, "league", lambda: "Standard")
    monkeypatch.setattr(tool, "_run", lambda fn, done: pytest.fail("priced something"))
    tool._game = Rect(0, 0, 1920, 1080)
    anchor = detect.Anchor(detect.RITUAL, line("FAVOURS", 100, 50, 50, 20), 1.0)
    rewards = [detect.Reward("", 1, Rect(100, 200, 105, 105), "Omen of Light", "exchange"),
               detect.Reward("", 1, Rect(205, 200, 105, 105), "Headhunter", "unique", "Leather Belt")]
    tool._on_analysed(tool._gen, Analysis(detect.RITUAL, anchor, rewards), "")
    light, hh = tool.overlay.tags
    assert (light.text, light.sub, light.reason, light.wanted) == ("Omen of Light", "", "", False)
    assert hh.text == "★ Headhunter" and hh.wanted and hh.sub == ""
    assert light.wrap and hh.wrap                  # names wrap to fit the item
    ov = tool.overlay
    ov._game, ov._dpr, ov.side = tool._game, 1.0, "inside"
    ov.resize(1920, 1080)
    (b1, _), (b2, _) = ov._boxes()
    assert b1.right() <= b2.left() + 1             # side-by-side cells don't overlap
    assert not ov.grab().isNull()
    tool.shutdown()


def test_identify_only_uniques_are_not_priced(tmp_path, monkeypatch, qapp):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    tool.settings.set("rewards.uniques", "identify")
    monkeypatch.setattr(tool.overlay, "show", lambda: None)
    monkeypatch.setattr(tool, "league", lambda: "Standard")
    monkeypatch.setattr(pricing, "trade_price", lambda *a, **k: pytest.fail("searched the trade site"))
    monkeypatch.setattr(tool, "_run", lambda fn, done: done(fn(), ""))
    tool._game = Rect(0, 0, 1920, 1080)
    anchor = detect.Anchor(detect.RITUAL, line("FAVOURS", 100, 50, 50, 20), 1.0)
    rewards = [detect.Reward("", 1, Rect(100, 200, 105, 105), "Headhunter", "unique", "Leather Belt")]
    tool._on_analysed(tool._gen, Analysis(detect.RITUAL, anchor, rewards), "")
    (tag,) = tool.overlay.tags
    assert tag.text == "Headhunter" and "not priced" in tag.sub and "not price checked" in tag.reason
    tool.shutdown()



@pytest.mark.parametrize("listed", [True, False])
def test_ritual_uniques_are_priced_on_poe_ninja_only(tmp_path, monkeypatch, qapp, listed):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    tool.settings.set("rewards.uniques", "price")
    monkeypatch.setattr(tool, "league", lambda: "Standard")
    monkeypatch.setattr(pricing, "trade_price", lambda *a, **k: pytest.fail("searched the trade site"))
    asked = {}
    monkeypatch.setattr(pricing, "ninja_unique_price", lambda ninja, league, name, base, c=None:
                        asked.update(name=name, base=base) or (pricing.Price(500.0, "ninja") if listed else None))
    got = {}
    monkeypatch.setattr(tool, "_run", lambda fn, done: done(fn(), ""))
    tool.signals.priced.connect(lambda gen, i, p, e: got.update({i: p}))
    r = detect.Reward("", 1, Rect(0, 0, 9, 9), "Headhunter", "unique", "Leather Belt")
    tool._analysis = Analysis(detect.RITUAL, detect.Anchor(detect.RITUAL, line("x", 0, 0, 9, 9), 1.0), [r])
    tool._price(tool._gen, 0, r)
    assert asked == {"name": "Headhunter", "base": "Leather Belt"}
    assert got[0].exalted == (500.0 if listed else None)
    assert got[0].source == "ninja" and (listed or got[0].note == "not on poe.ninja")
    tool.shutdown()

def test_old_cached_price_is_flagged(tmp_path, monkeypatch, qapp):
    import time
    r = detect.Reward("", 1, Rect(100, 200, 105, 105), "Headhunter", "unique", "Leather Belt")
    tool = _ritual_tags(tmp_path, monkeypatch, [r])
    tool._on_priced(tool._gen, 0, pricing.Price(50.0, "trade", fetched=time.time() - 60), "")
    assert "old" not in tool.overlay.tags[0].sub and tool.overlay.tags[0].reason == ""
    tool._on_priced(tool._gen, 0, pricing.Price(50.0, "trade", fetched=time.time() - 90000), "")
    (tag,) = tool.overlay.tags
    assert tag.sub.endswith("1d old") and "over a day ago" in tag.reason
    tool._on_priced(tool._gen, 0, pricing.Price(None, "trade", "no listings",
                                                fetched=time.time() - 90000), "")
    (tag,) = tool.overlay.tags
    assert "Nobody is selling" in tag.reason and "over a day ago" in tag.reason
    tool.shutdown()


def test_unknown_picture_says_why(tmp_path, monkeypatch, qapp):
    tool = _ritual_tags(tmp_path, monkeypatch, [_picture(100, 200)], hover_learn=False)
    assert "switched off" in tool.overlay.tags[0].reason
    tool.shutdown()

    from multitool.core import gamewindow, sendkeys
    monkeypatch.setattr(sendkeys, "game_is_foreground", lambda: True)
    monkeypatch.setattr(gamewindow, "set_cursor", lambda *a: None)
    tool = _ritual_tags(tmp_path, monkeypatch, [_picture(100, 200), _picture(205, 200)])
    assert [t.text for t in tool.overlay.tags] == ["…", "…"]       # being learned: no reason yet
    tool._learned(tool._gen, "", "No item copied.")
    assert "didn't copy the item" in tool.overlay.tags[0].reason
    tool._learned(tool._gen, "not an item")
    assert "wasn't an item" in tool.overlay.tags[1].reason
    tool.shutdown()


def test_unidentified_unique_says_why_and_is_not_learned(tmp_path, monkeypatch, qapp):
    tool = _ritual_tags(tmp_path, monkeypatch, [_picture(100, 200)])
    monkeypatch.setattr(tool.data, "find_base", lambda name: name)
    learned = []
    monkeypatch.setattr(tool.icons, "learn", lambda *a: learned.append(a))
    text = "\n".join(["Item Class: Belts", "Rarity: Unique", "Leather Belt", "--------",
                      "Item Level: 80", "--------", "Unidentified", ""])
    tool._learned(tool._gen, text)
    tool._on_priced(tool._gen, 0, pricing.Price(None, "trade", "no listings"), "")
    tag = tool.overlay.tags[0]
    assert tag.text == "?" and "unidentified" in tag.reason and "Leather Belt" in tag.reason
    assert learned == []
    tool.shutdown()


def test_reason_shows_while_the_cursor_is_over_the_tag(tmp_path, monkeypatch, qapp):
    from multitool.core import gamewindow
    tool = _ritual_tags(tmp_path, monkeypatch, [_picture(100, 200), _picture(205, 200)])
    tool._learn_queue.clear()
    ov = tool.overlay
    ov._game, ov._dpr, ov.u, ov.side = tool._game, 1.0, 2.0, "inside"
    ov.resize(1920, 1080)
    monkeypatch.setattr(ov, "isVisible", lambda: True)
    ov.set_tags([Tag(Rect(100, 200, 105, 105), "?", reason="Nobody is selling it."),
                 Tag(Rect(205, 200, 105, 105), "3 ex")])
    boxes = [b for b, _ in ov._boxes()]
    cursor = {}
    monkeypatch.setattr(gamewindow, "cursor_pos", lambda: cursor.get("at"))
    for at, want in [((boxes[0].center().x(), boxes[0].center().y()), 0),
                     ((boxes[1].center().x(), boxes[1].center().y()), None),  # priced: nothing to say
                     ((105, 205), None)]:                                     # the item, not its tag
        cursor["at"] = (round(at[0]), round(at[1]))
        tool._check_hover()
        assert ov.hovered == want
    cursor["at"] = None
    tool._check_hover()
    assert ov.hovered is None
    ov.hover_at(boxes[0].center().x(), boxes[0].center().y())
    assert not ov.grab().isNull()                  # paints the reason box without trouble
    tool.shutdown()


def test_rune_remnant_rewards_only_use_poe_ninja(tmp_path, monkeypatch, qapp):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    monkeypatch.setattr(tool.overlay, "show", lambda: None)
    monkeypatch.setattr(pricing, "trade_price", lambda *a, **k: pytest.fail("asked the trade site"))
    monkeypatch.setattr(pricing, "ninja_price", lambda ninja, rates, league, name, *a:
                        pricing.Price(5.0, "ninja") if name == "Swift Alloy" else None)
    got = {}
    monkeypatch.setattr(tool, "_run", lambda fn, done: done(fn(), ""))
    tool.signals.priced.connect(lambda gen, i, p, e: got.update({i: p}))
    tool._game = Rect(0, 0, 1920, 1080)
    rewards = [detect.Reward("", 1, Rect(0, 0, 9, 9), "Swift Alloy", "exchange"),
               detect.Reward("", 1, Rect(0, 20, 9, 9), "Some Unlisted Thing", "exchange")]
    tool._analysis = Analysis(detect.REMNANT, detect.Anchor(detect.REMNANT, line("x", 0, 0, 9, 9), 1.0),
                              rewards)
    for i, r in enumerate(rewards):
        tool._price(tool._gen, i, r)
    assert got[0].exalted == 5.0
    assert got[1].exalted is None and got[1].note == "not on poe.ninja"
    tool.shutdown()


def test_rune_remnant_skill_gems_use_the_trade_site(tmp_path, monkeypatch, qapp):
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    monkeypatch.setattr(pricing, "ninja_price", lambda *a, **k: pytest.fail("asked poe.ninja"))
    asked = {}
    monkeypatch.setattr(pricing, "trade_price", lambda rates, league, name, *a, query=None, **k:
                        asked.update(name=name, query=query) or pricing.Price(2.0, "trade"))
    monkeypatch.setattr(tool, "_run", lambda fn, done: done(fn(), ""))
    r = detect.Reward("", 1, Rect(0, 0, 9, 9), "Rain of Blades", "gem", extra={"level": 20})
    tool._analysis = Analysis(detect.REMNANT, detect.Anchor(detect.REMNANT, line("x", 0, 0, 9, 9), 1.0), [r])
    tool._price(tool._gen, 0, r)
    assert asked["name"] == "Rain of Blades"
    assert asked["query"] == pricing.gem_query("Rain of Blades", 20)
    tool.shutdown()


@pytest.mark.parametrize("mode", ["identify", "price", "off"])
def test_ritual_uniques_can_be_switched_off(tmp_path, monkeypatch, qapp, mode):
    from multitool.core import capture
    tool = _tool(tmp_path, monkeypatch)
    tool.settings.set("rewards.uniques", mode)
    uniques = mode != "off"
    items = [detect.RitualItem(Rect(0, 0, 20, 20), True), detect.RitualItem(Rect(20, 0, 10, 10), False)]
    monkeypatch.setattr(detect, "refine_grid", lambda frame, grid: detect.Grid(0, 0, 10, 12, 10))
    monkeypatch.setattr(detect, "ritual_items", lambda *a: items)
    frame = np.zeros((100, 100, 3), np.uint8)
    a = detect.Anchor(detect.RITUAL, line("FAVOURS", 0, 0, 9, 9), 1.0)
    rewards, _ = tool._ritual(frame, a, "L", tool._gen)
    assert [r.rect for r in rewards] == [it.rect for it in items if uniques or not it.ornamented]
    tool.shutdown()


# ----- closing the tags when the window closes or changes -----
def _watched(name):
    """The watched areas of a reference picture, cut out of it."""
    from multitool.core import capture, ocr
    frame = capture.load(FIXTURES / name)
    layout = detect.load_layout()
    a = detect.find_anchor(ocr.recognize(frame, 1.0), layout, frame.shape[0])
    areas = detect.watch_areas(a, layout, frame.shape[1], frame.shape[0])
    return frame, a, areas, [frame[r.y:r.bottom, r.x:r.right] for r in areas]


@pytest.mark.parametrize("name", ["ritual_1.png", "remnant_1.png"])
def test_watched_areas_ignore_rendering_noise(qapp, name):
    _need_ocr()
    _, a, _, crops = _watched(name)
    rng = np.random.default_rng(0)
    for c in crops:
        noisy = np.clip(c.astype(int) + rng.integers(-4, 5, c.shape), 0, 255).astype(np.uint8)
        assert not detect.looks_changed(c, c, a.u)
        assert not detect.looks_changed(c, noisy, a.u)


def test_reroll_and_purchase_are_noticed(qapp):
    # ritual_1 and ritual_2 are one window before and after: rerolls 2 -> 1, tribute 4,092 -> 3,092.
    # The second screenshot is the same window 55 px right and 8 px up (the grids match exactly).
    _need_ocr()
    from multitool.core import capture
    _, a, areas, before = _watched("ritual_1.png")
    later = capture.load(FIXTURES / "ritual_2.png")
    after = [later[r.y - 8:r.bottom - 8, r.x + 55:r.right + 55] for r in areas]
    assert not detect.looks_changed(before[0], after[0], a.u)    # still the Favours window
    assert detect.looks_changed(before[1], after[1], a.u)        # but rerolled and bought from


@pytest.mark.parametrize("name", ["ritual_1.png", "remnant_1.png"])
def test_closed_window_is_noticed(qapp, name):
    _need_ocr()
    frame, a, areas, crops = _watched(name)
    world = frame[-crops[0].shape[0]:, :crops[0].shape[1]]       # what is behind: anything else
    assert detect.looks_changed(crops[0], world, a.u)


def test_tags_close_when_the_window_changes_but_not_while_hovering(tmp_path, monkeypatch, qapp):
    from multitool.core import capture, gamewindow, sendkeys
    from multitool.tools.rewards.tool import Analysis
    tool = _tool(tmp_path, monkeypatch)
    frame = np.full((400, 600, 3), 40, np.uint8)
    frame[50:80, 100:300] = 200                                  # the window's title
    area = Rect(50, 200, 400, 150)                               # its item grid
    anchor = detect.Anchor(detect.RITUAL, line("FAVOURS", 100, 50, 200, 30), 1.0)
    tool._game = Rect(1000, 500, 600, 400)
    tool._analysis = Analysis(detect.RITUAL, anchor, [], area)
    tool._watch = [(Rect(100, 50, 200, 30), frame[50:80, 100:300].copy())]
    screen = {"frame": frame}
    monkeypatch.setattr(capture, "grab", lambda r: screen["frame"][r.y - 500:r.bottom - 500,
                                                                   r.x - 1000:r.right - 1000])
    monkeypatch.setattr(sendkeys, "game_is_foreground", lambda: True)
    monkeypatch.setattr(tool.overlay, "isVisible", lambda: True)
    cursor = {"at": (1000 + 10, 500 + 10)}
    monkeypatch.setattr(gamewindow, "cursor_pos", lambda: cursor["at"])
    closed = []
    monkeypatch.setattr(tool, "clear", lambda: closed.append(True))

    for _ in range(3):
        tool._check_focus()
    assert not closed                                            # nothing changed

    screen["frame"] = np.full_like(frame, 40)                    # the window closed
    cursor["at"] = (1000 + 100, 500 + 250)                       # but the mouse is over the grid
    for _ in range(3):
        tool._check_focus()
    assert not closed                                            # a tooltip could be covering it

    cursor["at"] = (1000 + 10, 500 + 10)
    tool._check_focus()
    assert not closed                                            # once could be a flicker
    tool._check_focus()
    assert closed
    tool.shutdown()
