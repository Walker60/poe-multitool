import json
import re

import pytest

from multitool.tools.regex import generators as gen
from multitool.tools.regex import moddata
from multitool.tools.regex.presets import PresetStore


# ---------- number helpers ----------
@pytest.mark.parametrize("value,round10,expected", [
    ("5", False, "([5-9]|\\d..?)"),
    ("25", False, "(2[5-9]|[3-9].|\\d..)"),
    ("30", False, "([3-9].|\\d..)"),
    ("95", False, "(9[5-9]|\\d..)"),
    ("27", True, "([2-9].|\\d..)"),
    ("7", True, "."),
    ("", False, ""),
    ("120", False, "(1[2-9].|[2-9]..)"),
    ("100", False, "[1-9].."),
    ("105", False, "(1(0[5-9]|[1-9].)|[2-9]..)"),
])
def test_at_least(value, round10, expected):
    assert gen.at_least(value, round10) == expected


def test_mod_value_regex():
    # value..max both <= 99: explicit ranges, '.' becomes \d, then the "(" of the roll range
    assert gen.mod_value_regex("15", "30", False) == "(1[5-9]|2\\d|30)\\("
    assert gen.mod_value_regex("5", "9", False) == "[5-9]\\("
    # value above max falls back to "at least"
    assert gen.mod_value_regex("40", "30", False) == "([4-9]\\d|\\d\\d\\d)\\("
    # round10 rounds the minimum down and the maximum up, so no roll up to the max is lost
    assert gen.mod_value_regex("25", "35", True) == "[2-3]\\d\\("
    assert gen.mod_value_regex("85", "99", True) == "[8-9]\\d\\("


@pytest.mark.parametrize("lo,hi,expected", [
    (3, 5, '"er [3-5]\\)"'),
    (12, 16, '"er 1[23456]\\)"'),
    (3, 12, '"er ([3-9]|1[012])\\)"'),
    (1, 16, None),
])
def test_waystone_tier(lo, hi, expected):
    assert gen._tier(lo, hi) == expected
    if expected:
        rx = re.compile(expected.strip('"'))
        for t in range(1, 17):
            assert bool(rx.search(f"Waystone (Tier {t})")) == (lo <= t <= hi), t


def test_value_position_and_mod_regex():
    before = {"id": 1, "name": "Monsters take ##% reduced Extra Damage", "regex": "tak",
              "ranges": [[15, 30]]}
    after = {"id": 2, "name": "##% increased Monster Damage", "regex": "mage$", "ranges": [[5, 24]]}
    assert gen.value_position(before) == "before"
    assert gen.value_position(after) == "after"
    assert gen.mod_regex(before, None, False) == "tak"
    assert gen.mod_regex(before, 20, False) == "tak.*(2\\d|30)\\("
    assert gen.mod_regex(after, 10, False) == "(1\\d|2[0-4])\\(.*mage$"
    assert gen.accepts_value(before)
    assert not gen.accepts_value({"id": 3, "name": "Monsters are Armoured", "regex": "oure",
                                  "ranges": []})


# ---------- vendor ----------
def test_vendor_or_group():
    cfg = gen.default_config("vendor")
    cfg["groups"][0].update(quality=True, sockets=True, res_fire=True, res_cold=True)
    assert gen.vendor(cfg) == '"y: \\+|ts: S|(re|ld) res"'


def test_vendor_and_group_and_multiple_groups():
    g1 = {**gen.new_vendor_group(), "condition": "AND", "move30": True, "rare": True}
    g2 = {**gen.new_vendor_group(), "rings": True, "amulets": True}
    cfg = {"groups": [g1, g2], "custom": "!corr"}
    assert gen.vendor(cfg) == '"y: r" "30% i.+mov" "s: (am|ri)" !corr'


@pytest.mark.parametrize("flags,expected", [
    ({"move30": True, "move20": True}, "([32]0)% i.+mov"),
    ({"move25": True, "move10": True}, "(10|25)% i.+mov"),
    ({"move30": True, "move25": True, "move20": True, "move15": True, "move10": True},
     "\\d+% i.+mov"),
])
def test_vendor_movement(flags, expected):
    assert gen.vendor_group_terms({**gen.new_vendor_group(), **flags}) == [expected]


def test_vendor_mods_and_attributes():
    g = {**gen.new_vendor_group(), "fire_damage": True, "cold_damage": True, "strength": True,
         "intelligence": True, "skill_minion": True}
    assert gen.vendor_group_terms(g) == ["\\d (co|f).+da", "^\\+.*ion skills$", "o (all a|str|int)"]
    assert gen.vendor_group_terms({**gen.new_vendor_group(), "elemental": True,
                                   "fire_damage": True}) == ["\\d [cfl].+da"]


@pytest.mark.parametrize("lo,hi,expected", [
    (0, 0, None),
    (0, 99, "m level: (\\d{1,2})\\b"),
    (60, 60, "m level: (60)\\b"),
    (5, 25, "m level: ([5-9]|1\\d|2[0-5])\\b"),
    (65, 0, "m level: (6[5-9]|[7-8]\\d|9[0-9])\\b"),
    (10, 30, "m level: (1\\d|[2-2]\\d|30)\\b"),  # the site emits [2-2] too
])
def test_level_regex(lo, hi, expected):
    assert gen.level_regex(lo, hi, "m level: ") == expected


# ---------- waystone ----------
def test_waystone_tier_revives_state():
    cfg = gen.default_config("waystone")
    assert gen.waystone(cfg, {}) == ""
    cfg.update(tier=[5, 12], revives=[0, 2], corrupted=True)
    assert gen.waystone(cfg, {}) == '"er ([5-9]|1[012])\\)" "le: [0-2]" corr'
    cfg.update(tier=[14, 16], revives=[0, 6], corrupted=False, uncorrupted=True, delirious=True)
    assert gen.waystone(cfg, {}) == '"er 1[456]\\)" delir !corr'


def test_waystone_stats_and_mods():
    mods = {1: {"id": 1, "name": "Monsters take ##% reduced Extra Damage", "regex": "tak",
                "ranges": [[15, 30]]},
            2: {"id": 2, "name": "Area has patches of Ignited Ground", "regex": "gn", "ranges": []},
            3: {"id": 3, "name": "Monsters are Armoured", "regex": "oure", "ranges": []}}
    cfg = gen.default_config("waystone")
    cfg.update(rarity={"rare": True}, item_rarity="30", pack_size="15",
               wanted=[{"id": 1, "value": None}, {"id": 3, "value": None}],
               unwanted=[{"id": 2, "value": None}])
    assert gen.waystone(cfg, mods) == ('"y: r" "tak|oure" "!gn" "m rar.*([3-9].|\\d..)%" '
                                       '"k s.*(1[5-9]|[2-9].|\\d..)%"')
    cfg["wanted_match"] = "all"
    assert '"tak" "oure"' in gen.waystone(cfg, mods)


# ---------- tablet ----------
def test_tablet():
    mods = {7: {"id": 7, "name": "##% increased Monster Rarity", "regex": "rity$",
                "ranges": [[15, 20]]}}
    cfg = gen.default_config("tablet")
    cfg.update(rarity={"magic": True, "rare": True}, types={"breach": True, "ritual": True},
               uses_enabled=True, uses_min=5, affixes=[{"id": 7, "value": 18}])
    assert gen.tablet(cfg, mods) == r'"y: (m|r)" "(tual|eac)" "([5-9]|1[0-8]) us" "(1[8-9]|20)\(.*rity$"'
    cfg["match"] = "all"
    assert gen.tablet(cfg, mods).endswith(r'"(1[8-9]|20)\(.*rity$"')
    cfg["uses_min"] = 12
    assert '"(1[2-8]) us"' in gen.tablet(cfg, mods)


def test_price():
    assert gen.price_regex({"enabled": True, "min": "0", "max": "999", "currency": "divine"}) == \
        '"\\s(0|[1-9]\\d{0,2}) divine"'
    assert gen.price_regex({"enabled": True, "min": "5", "max": "20", "currency": "exalted"}) == \
        '"\\s([5-9]|1\\d|20) exalted"'
    assert gen.price_regex({"enabled": False}) is None


# ---------- relic ----------
def test_relic():
    mods = {1: {"id": 1, "name": "#% increased maximum Life", "regex": "lif", "ranges": [[5, 25]]},
            2: {"id": 2, "name": "#% increased Honour restored", "regex": "ored", "ranges": [[6, 45]]},
            3: {"id": 3, "name": "Something suffix", "regex": "suf", "ranges": []}}
    cfg = gen.default_config("relic")
    cfg.update(prefixes=[{"id": 1, "value": None}, {"id": 2, "value": None}],
               suffixes=[{"id": 3, "value": None}])
    assert gen.relic(cfg, mods) == '"lif|ored|suf"'
    cfg["match"] = "both"
    assert gen.relic(cfg, mods) == '"lif|ored" "suf"'


# ---------- mod data ----------
def test_parse_token():
    tok = {"id": 5, "regex": "hr", "rawText": "Monsters have (30-79)% increased Stun Threshold\n"
                                             "+15 to [Strength|Strength] and (1-2) more"}
    m = moddata.parse_token(tok)
    assert m["name"] == "Monsters have ##% increased Stun Threshold|# to Strength|Strength and ## more"
    assert m["ranges"] == [[30, 79], [1, 2]]


def test_bundled_data_loads():
    for kind in moddata.KINDS:
        d = json.loads((moddata.BUNDLED_DIR / f"{kind}.json").read_text(encoding="utf-8"))
        assert len(d["mods"]) > 10
        assert all(m["regex"] and m["name"] for m in d["mods"])
    relic = json.loads((moddata.BUNDLED_DIR / "relic.json").read_text(encoding="utf-8"))["mods"]
    assert {m["affix"] for m in relic} == {"PREFIX", "SUFFIX"}


def test_download_with_fake_fetch():
    calls = []

    def fetch(url):
        calls.append(url)
        if url.endswith("current.json"):
            return {"current": {"poe2": {"patch": "9.9", "commit": "abc"}}}
        if "Relic" in url:
            return [{"id": 1, "name": "#% x", "regex": "x", "ranges": [[1, 2]], "values": [],
                     "affix": "PREFIX"}]
        return {"tokens": [{"id": 2, "regex": "y", "rawText": "(1-2) y", "options": {}}]}

    data = moddata.download(fetch)
    assert data["patch"] == "9.9" and len(data["waystone"]) == 1
    assert all("generated/poe2/9.9/" in u for u in calls[1:])


# ---------- presets ----------
def test_presets_groups_entries_and_order(tmp_path, qapp):
    p = tmp_path / "presets.json"
    s = PresetStore(p)
    g = s.add_group("Maps")
    a = s.add_entry(g["id"], "Juicy", '"m rar"')
    b = s.add_entry(g["id"], "No ignite", '"!gn"')
    s.move_entry(g["id"], b["id"], -1)
    s.update_entry(g["id"], a["id"], name="Juicy+")
    s2 = PresetStore(p)
    assert [e["name"] for e in s2.group(g["id"])["entries"]] == ["No ignite", "Juicy+"]
    s2.remove_entry(g["id"], b["id"])
    assert [e["name"] for e in PresetStore(p).group(g["id"])["entries"]] == ["Juicy+"]


def test_presets_per_character(tmp_path, qapp):
    s = PresetStore(tmp_path / "presets.json")
    maps, vend = s.add_group("Maps"), s.add_group("Vendor")
    s.show_group("Alice", maps["id"])
    s.show_group("Alice", vend["id"])
    s.show_group("Bob", vend["id"])
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["Maps", "Vendor"]
    assert [g["name"] for g in s.overlay_groups("Bob")] == ["Vendor"]
    assert s.active_group("Alice")["name"] == "Maps"  # first shown group gets highlighted
    s.set_active("Alice", vend["id"])
    s.set_active("Alice", "not-shown")  # ignored
    assert s.active_group("Alice")["name"] == "Vendor"
    s.hide_group("Alice", vend["id"])
    assert s.active_group("Alice") is None
    s.remove_group(maps["id"])
    assert s.overlay_groups("Alice") == [] and s.overlay_groups("Bob")[0]["name"] == "Vendor"
    assert s.known_characters() == ["Alice", "Bob"]
    assert s.overlay_groups("Nobody") == []


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_builders_smoke(qapp):
    from multitool.tools.regex.builders import BUILDERS
    data = moddata.ModData()
    for cls in BUILDERS:
        b = cls(data.mods)
        assert b.regex() == ""
        cfg = b.read()
        b.write(cfg)
        assert b.read() == cfg
    # a vendor builder round-trips multi-group state
    from multitool.tools.regex.builders import VendorBuilder
    v = VendorBuilder(data.mods)
    v._checks[("quality",)].setChecked(True)
    v._add_group()
    v._checks[("rings",)].setChecked(True)
    assert v.regex() == '"y: \\+" "s: ri"'
    cfg = v.read()
    v2 = VendorBuilder(data.mods)
    v2.write(cfg)
    assert v2.regex() == '"y: \\+" "s: ri"'


def test_tool_slots_and_paste(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.app import AppContext
    from multitool.core import sendkeys
    from multitool.tools.regex.tool import RegexTool
    sent = []
    monkeypatch.setattr(sendkeys, "game_is_foreground", lambda: True)
    monkeypatch.setattr(sendkeys, "release_modifiers", lambda: sent.append("release"))
    monkeypatch.setattr(sendkeys, "ctrl_chord", lambda k: sent.append("ctrl+" + k))
    registered = {}

    class FakeHotkeys:
        errors = {}

        def register(self, name, seq, cb):
            registered[name] = (seq, cb)
            return True

        def unregister(self, name):
            registered.pop(name, None)

        def unregister_all(self):
            registered.clear()

    ctx = AppContext.__new__(AppContext)
    from multitool.core.log_watcher import LogWatcher
    from multitool.core.settings import Settings
    ctx.settings, ctx.log, ctx.hotkeys, ctx.tools = Settings(), LogWatcher(), FakeHotkeys(), []
    tool = RegexTool(ctx)
    ctx.log.level_up.emit("Alice", "Witch", 90, True)
    assert tool.character() == "Alice"
    g = tool.presets.add_group("Maps")
    tool.presets.add_entry(g["id"], "One", "one")
    tool.presets.add_entry(g["id"], "Two", "two")
    tool.show_group(g["id"])
    tool._update_slots()
    assert not registered  # overlay hidden -> number keys stay free
    tool.overlay.show()
    tool._update_slots()
    assert registered["regex_slot_1"][0] == "Shift+1" and len(registered) == 10
    registered["regex_slot_2"][1]()
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtTest import QTest
    QTest.qWait(150)
    assert QGuiApplication.clipboard().text() == "two"
    assert sent == ["release", "ctrl+F", "ctrl+V"]
    tool.toggle_active(g["id"])  # un-highlight -> keys released
    tool._update_slots()
    assert not registered
    # another character sees its own (empty) overlay
    ctx.log.level_up.emit("Bob", "Monk", 12, False)
    assert tool.overlay_groups() == []
    tool.set_character("Alice")
    assert [x["name"] for x in tool.overlay_groups()] == ["Maps"]
    tool.overlay.hide()
