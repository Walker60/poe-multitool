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
def test_presets_library_groups_and_order(tmp_path, qapp):
    p = tmp_path / "presets.json"
    s = PresetStore(p)
    juicy = s.add_preset("Juicy", '"m rar"')
    ign = s.add_preset("No ignite", '"!gn"')
    g = s.add_group("Maps")
    s.add_to_group(g["id"], juicy["id"])
    s.add_to_group(g["id"], ign["id"])
    s.add_to_group(g["id"], ign["id"])  # already there: ignored
    s.place_in_group(g["id"], ign["id"], 0, g["id"])     # dragged to the top
    s.update_preset(juicy["id"], name="Juicy+")
    s2 = PresetStore(p)
    assert [e["name"] for e in s2.entries(g["id"])] == ["No ignite", "Juicy+"]
    assert [x["name"] for x in s2.groups_using(juicy["id"])] == ["Maps"]
    s2.remove_from_group(g["id"], ign["id"])
    assert [e["name"] for e in PresetStore(p).entries(g["id"])] == ["Juicy+"]
    assert len(PresetStore(p).presets) == 2  # removing from a group keeps the preset
    s2.remove_preset(juicy["id"])
    s3 = PresetStore(p)
    assert s3.entries(g["id"]) == [] and [x["name"] for x in s3.presets] == ["No ignite"]
    s3.remove_group(g["id"])
    assert len(PresetStore(p).presets) == 1  # deleting a group keeps its presets


def test_presets_old_format_is_migrated(tmp_path, qapp):
    p = tmp_path / "presets.json"
    p.write_text(json.dumps({"groups": [
        {"id": "g1", "name": "Maps", "entries": [{"id": "a", "name": "A", "regex": "aa"},
                                                  {"id": "b", "name": "B", "regex": "bb"}]},
        {"id": "g2", "name": "More", "entries": [{"id": "a", "name": "A2", "regex": "a2"}]}],
        "characters": {"Alice": {"groups": ["g2", "g1"], "active": "g1"}}}), encoding="utf-8")
    s = PresetStore(p)
    assert [x["name"] for x in s.presets] == ["A", "B", "A2"]
    assert len({x["id"] for x in s.presets}) == 3  # a clashing id gets a new one
    assert [e["regex"] for e in s.entries("g1")] == ["aa", "bb"]
    assert [e["regex"] for e in s.entries("g2")] == ["a2"]
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["More", "Maps"]
    assert s.active_group("Alice")["id"] == "g1"
    s.rename_group("g1", "Maps!")  # saves in the new format
    saved = json.loads(p.read_text(encoding="utf-8"))
    assert "entries" not in saved["groups"][0] and len(saved["presets"]) == 3
    assert [e["regex"] for e in PresetStore(p).entries("g1")] == ["aa", "bb"]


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
    s.place_char_group("Alice", vend["id"], 0, "Alice")
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["Vendor", "Maps"]
    s.hide_group("Alice", vend["id"])
    assert s.active_group("Alice") is None
    s.remove_group(maps["id"])
    assert s.overlay_groups("Alice") == [] and s.overlay_groups("Bob")[0]["name"] == "Vendor"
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
    from multitool.core.characters import CharacterStore
    ctx.settings, ctx.log, ctx.hotkeys, ctx.tools = Settings(), LogWatcher(), FakeHotkeys(), []
    ctx.characters = CharacterStore(ctx.settings)
    ctx.log.character_changed.connect(ctx.characters.on_character_changed)  # as AppContext does
    tool = RegexTool(ctx)
    ctx.log.character_changed.emit("Alice", "Witch", 90, True)
    assert tool.character() == "Alice"
    g = tool.presets.add_group("Maps")
    one = tool.presets.add_preset("One", "one")
    tool.presets.add_to_group(g["id"], one["id"])
    two = tool.presets.add_preset("Two", "two")
    tool.presets.add_to_group(g["id"], two["id"])
    tool.show_group(g["id"])
    tool.overlay.refresh()              # a hidden overlay is rebuilt when it is shown
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel
    names = [lbl for lbl in tool.overlay.findChildren(QLabel)
             if lbl.objectName() in ("GroupName", "EntryName")]
    assert names and all(lbl.textFormat() == Qt.PlainText for lbl in names)  # user text, not HTML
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
    assert sent == ["release", "ctrl+F", "release", "ctrl+V"]  # Shift may still be held at the paste
    tool.toggle_active(g["id"])  # un-highlight -> keys released
    tool._update_slots()
    assert not registered
    # another character sees its own (empty) overlay
    ctx.log.character_changed.emit("Bob", "Monk", 12, False)
    assert tool.overlay_groups() == []
    ctx.characters.set_current("Alice")
    assert [x["name"] for x in tool.overlay_groups()] == ["Maps"]
    tool.overlay.hide()


# ---------- review fixes ----------
def test_descending_roll_range_uses_the_larger_bound():
    # "less"/"reduced" mods store their range high-first, e.g. Curses (50-20)
    mod = {"id": 1, "name": "##% less effect of Curses on Monsters", "regex": "ses",
           "ranges": [[50, 20]]}
    assert gen.roll_bounds(mod) == (20, 50)
    rx = re.compile(gen.mod_regex(mod, 20, False).split(".*")[0])
    for n in range(20, 51):
        assert rx.search(f" {n}(20-50)%"), n
    assert not rx.search(" 19(20-50)%")


def test_blank_min_tier_means_tier_one():
    assert gen._tier(0, 5) == gen._tier(1, 5) == r'"er [1-5]\)"'
    assert gen._tier(0, 0) is None and gen._tier(0, 16) is None
    assert gen._tier(3, 0) == gen._tier(3, 16)


def test_at_least_four_digits():
    for v in ("1000", "1500", "2345"):
        rx = re.compile(" " + gen.at_least(v, False).replace(".", r"\d") + "%")
        for n in list(range(0, 3000, 7)) + [9999, 12345]:
            assert bool(rx.search(f" {n}%")) == (n >= int(v)), (v, n)


def test_level_regex_edges():
    assert gen.level_regex(100, 0, "m level: ") == r"m level: (100)\b"
    assert gen.level_regex(5, 9, "m level: ") == r"m level: ([5-9])\b"  # no dead |0[0-9]
    assert gen.level_regex(0, 9, "m level: ") == r"m level: (\d)\b"


def test_level_regex_brute_force():
    los = list(range(0, 101, 3)) + [9, 10, 11, 99, 100]
    his = list(range(0, 101, 4)) + [9, 10, 11, 99, 100]
    for lo in los:
        for hi in his:
            rx = gen.level_regex(lo, hi, "m level: ")
            if rx is None:
                continue
            r, top = re.compile(rx), (max(99, lo) if hi == 0 else hi)
            for n in range(1, 101):
                assert bool(r.search(f"m level: {n}")) == (lo <= n <= top), (lo, hi, n, rx)


def test_mod_value_and_tier_brute_force():
    for mx in range(1, 100, 3):
        for v in range(0, mx + 1, 2):
            exact = re.compile(gen.mod_value_regex(str(v), str(mx), False))
            rounded = re.compile(gen.mod_value_regex(str(v), str(mx), True))
            for n in range(0, mx + 1):
                assert bool(exact.search(f" {n}(1-{mx})")) == (n >= v), (v, mx, n)
                if n >= v:
                    assert rounded.search(f" {n}(1-{mx})"), (v, mx, n)
    for lo in range(0, 17):
        for hi in range(0, 17):
            t = gen._tier(lo, hi)
            top = 16 if hi == 0 else hi
            for n in range(1, 17):
                want = max(lo, 1) <= n <= top
                got = t is None and max(lo, 1) <= top or (t and re.search(t.strip('"'),
                                                                         f"Waystone (Tier {n})"))
                assert bool(got) == want, (lo, hi, n, t)


def test_corrupt_presets_file_is_backed_up(tmp_path, qapp):
    p = tmp_path / "presets.json"
    p.write_text('{"groups": [ broken', encoding="utf-8")
    s = PresetStore(p)
    assert s.groups == [] and s.backup_path == tmp_path / "presets.json.bak"
    s.add_group("New")  # overwrites the bad file...
    assert s.backup_path.read_text(encoding="utf-8") == '{"groups": [ broken'  # ...not the copy


def test_presets_malformed_entries_are_repaired(tmp_path, qapp):
    p = tmp_path / "presets.json"
    p.write_text(json.dumps({"presets": [{"name": "y"}, "junk", {"id": "p", "regex": "r"}],
                             "groups": [{"id": "g", "entries": [{"name": "x"}, "junk"]},
                                        {"id": "h", "presets": ["p", "missing", 3, "p"]},
                                        {"name": "no id"}],
                             "characters": {"A": {"groups": "g"}}}), encoding="utf-8")
    s = PresetStore(p)
    assert s.backup_path is None and len(s.groups) == 2 and len(s.presets) == 3
    e = s.entries("g")
    assert len(e) == 1 and e[0]["name"] == "x" and e[0]["regex"] == "" and e[0]["id"]
    assert [x["id"] for x in s.entries("h")] == ["p"]
    assert s.overlay_groups("A") == []


def test_presets_page_sections(tmp_path, qapp, monkeypatch):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractItemView, QInputDialog
    from multitool.tools.regex.presets_page import PresetsPage
    s = PresetStore(tmp_path / "presets.json")
    g = s.add_group("<b>a&b")
    page = PresetsPage(s, lambda: "Shift")
    page.show()
    QTest.qWait(20)
    assert page.group_tree.topLevelItem(0).text(0) == "<b>a&b"  # plain text, not HTML
    page._add_preset()
    QTest.qWait(20)  # the store's deferred refresh must not close the editor
    assert page.table.state() == QAbstractItemView.EditingState
    page.table.closePersistentEditor(page.table.currentItem())
    # paste a regex from the clipboard into the preset list
    from PySide6.QtGui import QGuiApplication
    QGuiApplication.clipboard().setText('"m rar"')
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Juicy", True))
    page._add_clipboard()
    assert [p["regex"] for p in s.presets] == ["", '"m rar"']
    assert page.table.columnCount() == 3  # no "In groups" column
    # drag a preset from the right-hand list onto the group
    from PySide6.QtCore import QMimeData, QPointF, Qt
    from PySide6.QtGui import QDropEvent

    def drop(view, source, item):
        class Drop(QDropEvent):
            def source(self):
                return source
        pos = QPointF(view.visualItemRect(item).center())
        view.dropEvent(Drop(pos, Qt.CopyAction | Qt.MoveAction, QMimeData(), Qt.LeftButton,
                            Qt.NoModifier))
        QTest.qWait(20)

    # drag preset rows from the right-hand panel onto the group in the middle
    page.table.selectRow(1)
    drop(page.group_tree, page.table, page.group_tree.topLevelItem(0))
    assert [p["name"] for p in s.entries(g["id"])] == ["Juicy"]
    top = page.group_tree.topLevelItem(0)
    assert top.isExpanded() and top.childCount() == 1 and top.child(0).text(0) == "1   Juicy"
    page.table.selectRow(0)
    drop(page.group_tree, page.table, page.group_tree.topLevelItem(0))
    assert [p["name"] for p in s.entries(g["id"])] == ["Juicy", "New regex"]
    # a preset dragged from a group can't go onto a character
    page.group_tree.setCurrentItem(page.group_tree.topLevelItem(0).child(0))
    drop(page.chars, page.group_tree, page.chars.topLevelItem(0))
    assert s.overlay_groups("default") == []
    page.group_tree.setCurrentItem(page.group_tree.topLevelItem(0).child(1))
    page._group_remove()  # a preset selected: removed from the group only
    assert [p["name"] for p in s.entries(g["id"])] == ["Juicy"] and len(s.presets) == 2
    # dragging rows in the preset table reorders the library
    page.table.selectRow(1)
    page._preset_dropped(0)
    assert [p["name"] for p in s.presets] == ["Juicy", "New regex"]
    # characters: drag a group from the middle panel onto a character
    QTest.qWait(20)
    assert page.chars.topLevelItem(0).data(0, Qt.UserRole) == "default"  # no profiles yet
    page.group_tree.setCurrentItem(page.group_tree.topLevelItem(0))
    drop(page.chars, page.group_tree, page.chars.topLevelItem(0))
    assert page.chars.topLevelItem(0).isExpanded()
    assert [x["id"] for x in s.overlay_groups("default")] == [g["id"]]
    assert page.chars.topLevelItem(0).childCount() == 1
    page.chars.setCurrentItem(page.chars.topLevelItem(0).child(0))
    page._char_remove()
    assert s.overlay_groups("default") == []
    page.close()


def test_presets_page_multi_select(tmp_path, qapp, monkeypatch):
    from PySide6.QtCore import QItemSelectionModel
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox
    from multitool.tools.regex.presets_page import PresetsPage
    s = PresetStore(tmp_path / "presets.json")
    a, b, c = (s.add_preset(n, n) for n in "abc")
    g1, g2, g3 = s.add_group("One"), s.add_group("Two"), s.add_group("Three")
    s.place_in_group(g3["id"], [a["id"], b["id"], c["id"]], 0)
    s.show_group("default", g1["id"])
    s.show_group("default", g2["id"])
    page = PresetsPage(s, lambda: "Shift")
    page.show()
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or
                        QMessageBox.Yes)
    add = QItemSelectionModel.Select

    def pick(tree, *items):
        tree.clearSelection()
        for it in items:
            tree.setCurrentItem(it, 0, add)

    # several presets selected in the table: dragged and deleted together
    page.table.selectRow(0)
    page.table.selectionModel().select(page.table.model().index(2, 0),
                                       add | QItemSelectionModel.Rows)
    assert page._selected_presets() == [a["id"], c["id"]]
    page._preset_dropped(3)
    assert [p["name"] for p in s.presets] == ["b", "a", "c"]
    QTest.qWait(20)
    assert page._selected_presets() == [a["id"], c["id"]]  # the selection survives the rebuild
    page._delete_preset()
    assert [p["name"] for p in s.presets] == ["b"] and len(asked) == 1
    assert [p["name"] for p in s.entries(g3["id"])] == ["b"]
    QTest.qWait(20)
    # several groups selected: one question, all deleted
    t = page.group_tree
    pick(t, t.topLevelItem(0), t.topLevelItem(1))
    assert t.selected_parents() == [g1["id"], g2["id"]] and not page.rename_button.isEnabled()
    page._group_remove()
    assert [g["name"] for g in s.groups] == ["Three"] and len(asked) == 2
    assert s.overlay_groups("default") == []
    page.close()


def test_presets_place_by_drag(tmp_path, qapp):
    s = PresetStore(tmp_path / "presets.json")
    a, b, c = (s.add_preset(n, n) for n in "abc")
    s.place_preset(a["id"], 3)  # to the end
    assert [p["name"] for p in s.presets] == ["b", "c", "a"]
    s.place_preset(a["id"], 0)
    assert [p["name"] for p in s.presets] == ["a", "b", "c"]
    s.place_preset(b["id"], 1)  # its own place: nothing changes
    assert [p["name"] for p in s.presets] == ["a", "b", "c"]
    g1, g2 = s.add_group("One"), s.add_group("Two")
    s.place_group(g2["id"], 0)
    assert [g["name"] for g in s.groups] == ["Two", "One"]
    s.place_in_group(g1["id"], a["id"], 0)
    s.place_in_group(g1["id"], b["id"], 0)
    s.place_in_group(g1["id"], c["id"], 5)
    assert [p["name"] for p in s.entries(g1["id"])] == ["b", "a", "c"]
    s.place_in_group(g1["id"], b["id"], 3, from_gid=g1["id"])  # reorder inside the group
    assert [p["name"] for p in s.entries(g1["id"])] == ["a", "c", "b"]
    s.place_in_group(g1["id"], a["id"], 3)  # dragged in again from the list: no duplicate
    assert [p["name"] for p in s.entries(g1["id"])] == ["a", "c", "b"]
    s.place_in_group(g2["id"], c["id"], 0, from_gid=g1["id"])  # moved to another group
    assert [p["name"] for p in s.entries(g1["id"])] == ["a", "b"]
    assert [p["name"] for p in PresetStore(s.path).entries(g2["id"])] == ["c"]
    s.place_char_group("Alice", g1["id"], 0)
    s.place_char_group("Alice", g2["id"], 0)
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["Two", "One"]
    assert s.active_group("Alice")["name"] == "One"
    s.place_char_group("Alice", g1["id"], 0, from_char="Alice")
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["One", "Two"]
    s.place_char_group("Bob", g1["id"], 0, from_char="Alice")
    assert [g["name"] for g in s.overlay_groups("Alice")] == ["Two"]
    assert s.active_group("Alice") is None and s.active_group("Bob")["name"] == "One"
    # several at once keep their order and land before the item at `index`
    s.place_preset([c["id"], a["id"]], 0)
    assert [p["name"] for p in s.presets] == ["c", "a", "b"]
    s.place_preset([c["id"], b["id"]], 2)  # before "b", which is one of those moving
    assert [p["name"] for p in s.presets] == ["a", "c", "b"]
    s.place_in_group(g1["id"], [c["id"], a["id"]], 1, [g2["id"], g1["id"]])
    assert [p["name"] for p in s.entries(g1["id"])] == ["c", "a", "b"]
    assert s.entries(g2["id"]) == []
    s.place_char_group("Bob", [g2["id"], g1["id"]], 0, ["Alice", "Bob"])
    assert [g["name"] for g in s.overlay_groups("Bob")] == ["Two", "One"]
    assert s.overlay_groups("Alice") == []
    s.remove_group([g1["id"], g2["id"]])
    assert s.groups == [] and s.overlay_groups("Bob") == []
    s.remove_preset([a["id"], b["id"]])
    assert [p["name"] for p in s.presets] == ["c"]


def test_builder_add_to_presets(tmp_path, qapp, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from PySide6.QtWidgets import QInputDialog
    from multitool.app import AppContext
    from multitool.core.characters import CharacterStore
    from multitool.core.log_watcher import LogWatcher
    from multitool.core.settings import Settings
    from multitool.tools.regex.tool import RegexTool
    ctx = AppContext.__new__(AppContext)
    ctx.settings, ctx.log, ctx.tools = Settings(), LogWatcher(), []
    ctx.hotkeys = type("H", (), {"errors": {}, "register": lambda *a: True,
                                 "unregister": lambda *a: None})()
    ctx.characters = CharacterStore(ctx.settings)
    tool = RegexTool(ctx)
    tool.page()
    b = tool.builders["vendor"]
    assert not b.output.preset_btn.isEnabled()  # nothing built yet
    b._checks[("quality",)].setChecked(True)
    assert b.output.preset_btn.isEnabled()
    asked = []
    monkeypatch.setattr(QInputDialog, "getText",
                        lambda *a, **k: (asked.append(k.get("text")) or "Quality", True))
    b.output.preset_btn.click()
    assert asked == ["Vendor 1"]
    assert [(p["name"], p["regex"]) for p in tool.presets.presets] == [("Quality", '"y: \\+"')]
    tool.overlay.hide()


def test_moddata_save_writes_all_lists_without_temp_files(tmp_path):
    data = {"patch": "1.0", **{k: [{"id": 1, "name": "x", "regex": "x", "ranges": []}]
                               for k in moddata.KINDS}}
    moddata.save(data, tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted(f"{k}.json" for k in moddata.KINDS)
    assert moddata._read_list(tmp_path / "waystone.json")["patch"] == "1.0"
    (tmp_path / "relic.json").write_text("not json", encoding="utf-8")
    assert moddata._read_list(tmp_path / "relic.json") is None


def test_drag_from_two_groups_adds_a_regex_once(tmp_path, qapp):
    s = PresetStore(tmp_path / "presets.json")
    p = s.add_preset("P", "p")
    a, b, c = s.add_group("A"), s.add_group("B"), s.add_group("C")
    s.add_to_group(b["id"], p["id"])
    s.add_to_group(c["id"], p["id"])
    s.place_in_group(a["id"], [p["id"], p["id"]], 0, [b["id"], c["id"]])    # multi-select drag
    assert s.group(a["id"])["presets"] == [p["id"]]
    s.show_group("Alice", b["id"])
    s.show_group("Bob", b["id"])
    s.place_char_group("Carol", [b["id"], b["id"]], 0, ["Alice", "Bob"])
    assert [g["id"] for g in s.overlay_groups("Carol")] == [b["id"]]


def test_presets_file_with_a_bad_section_keeps_the_rest(tmp_path, qapp):
    p = tmp_path / "presets.json"
    p.write_text(json.dumps({"presets": [{"id": "a", "name": "A", "regex": "aa"}],
                             "groups": None, "characters": None}), encoding="utf-8")
    s = PresetStore(p)
    assert [x["name"] for x in s.presets] == ["A"] and s.backup_path is None
    p.write_text(json.dumps({"presets": [], "groups": [{"id": "g", "presets": []}, {"id": "g", "presets": []}],
                             "characters": {"Al": {"groups": ["g", "g"]}}}), encoding="utf-8")
    s = PresetStore(p)
    assert len(s.groups) == 1 and s.characters["Al"]["groups"] == ["g"]


def test_unreadable_presets_backups_never_overwrite_each_other(tmp_path, qapp):
    p = tmp_path / "presets.json"
    p.write_text("{broken", encoding="utf-8")
    first = PresetStore(p).backup_path
    p.write_text("{broken again", encoding="utf-8")
    second = PresetStore(p).backup_path
    assert first != second and first.read_text(encoding="utf-8") == "{broken"
    assert second.read_text(encoding="utf-8") == "{broken again"


def test_batch_saves_once(tmp_path, qapp):
    s = PresetStore(tmp_path / "presets.json")
    g1, g2 = s.add_group("A"), s.add_group("B")
    saves = []
    s.changed.connect(lambda: saves.append(1))
    with s.batch():
        s.remove_group(g1["id"])
        s.remove_group(g2["id"])
        assert saves == []
    assert saves == [1] and PresetStore(tmp_path / "presets.json").groups == []


def test_default_character_groups_stay_reachable(tmp_path, qapp, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.core.characters import CharacterStore
    from multitool.core.settings import Settings
    from multitool.tools.regex.presets_page import DEFAULT_CHAR, PresetsPage
    chars = CharacterStore(Settings(tmp_path / "settings.json"))
    s = PresetStore(tmp_path / "presets.json")
    page = PresetsPage(s, lambda: "Shift", chars)
    assert page._character_names() == [DEFAULT_CHAR]
    s.show_group(DEFAULT_CHAR, s.add_group("Maps")["id"])     # set up before playing
    chars.add("Hero", 1)                                       # not current yet: overlay uses default
    assert page._character_names() == ["Hero", DEFAULT_CHAR]
    chars.set_current("Hero")
    assert DEFAULT_CHAR in page._character_names()             # still holds groups
    s.hide_group(DEFAULT_CHAR, s.groups[0]["id"])
    assert page._character_names() == ["Hero"]


def test_blank_maximum_revives_means_any(qapp):
    from multitool.tools.regex.builders import WaystoneBuilder
    b = WaystoneBuilder(moddata.ModData().mods)
    b._edits[("revives", 0)].setText("2")
    assert b.read()["revives"] == [2, 6]
    assert '"le: ' in b.regex()
    b._edits[("revives", 1)].setText("0")
    b._edits[("revives", 0)].setText("0")
    assert b.read()["revives"] == [0, 0]          # typed 0-0 still finds 6+ modifier waystones
