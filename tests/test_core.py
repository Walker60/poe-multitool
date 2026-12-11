import json
from pathlib import Path

import pytest

from multitool.core.logparse import (AreaEvent, DeathEvent, LevelEvent, PresenceEvent,
                                     SceneEvent, act_from_area_code, parse_line)
from multitool.tools.campaign import guide as guide_mod
from multitool.tools.campaign import scraper, xp
from multitool.tools.campaign.richtext import to_qt_html
from multitool.tools.campaign.tracker import Tracker
from multitool.tools.campaign.xp_zones import XpZones

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def guide_dict():
    return scraper.build_guide(lambda url: (FIX / url.rsplit("/", 1)[1]).read_text(encoding="utf-8"))


@pytest.fixture
def guide(guide_dict):
    return guide_mod.from_dict(guide_dict)


# ---------- XP ----------
@pytest.mark.parametrize("area,lo,hi", [(1, 1, 4), (23, 19, 27), (45, 40, 51), (68, 62, 75)])
def test_xp_range(area, lo, hi):
    assert xp.min_level(area) == lo
    assert xp.max_level(area) == hi
    assert not xp.has_penalty(lo, area) and xp.has_penalty(lo - 1, area) if lo > 1 else True


def test_safe_range():
    assert xp.safe_range(24) == 4  # matches the Mobalytics example
    assert xp.safe_range(60) == 6


# ---------- log parsing ----------
def test_parse_lines():
    assert parse_line("2026/12/02 10:00:00 123 abc [DEBUG Client 1] [SCENE] Set Source [Clearfell]") == SceneEvent("Clearfell")
    assert parse_line("... [SCENE] Set Source [(null)]") is None
    assert parse_line('2026/12/02 10:00:00 123 abc [DEBUG Client 1] Generating level 4 area "G1_5" with seed 123') == AreaEvent("G1_5", 4, 123)
    assert parse_line("2026/12/02 10:00:00 123 abc [INFO Client 1] : Bobo (Warrior) is now level 12") == LevelEvent("Bobo", "Warrior", 12)
    assert parse_line("random line") is None


INFO = "2026/12/02 10:00:00 123 abc [INFO Client 1] "


@pytest.mark.parametrize("body,event", [
    (": Bobo has been slain.", DeathEvent("Bobo")),
    (": Kiki has joined the area.", PresenceEvent("Kiki")),
    (": Kiki has left the area.", PresenceEvent("Kiki")),
    ("Bobo: hello", None),
    ("#Bobo: hello: world", None),
    ("@From Kiki: hi", None),
    ("@To Kiki: hi", None),
    ("Connecting to instance server at 1.2.3.4:6112", None),
    (": You have entered Clearfell.", None),
])
def test_parse_death_presence(body, event):
    assert parse_line(INFO + body) == event


def test_chat_is_ignored():
    assert parse_line("2026/12/02 10:00:00 123 abc [DEBUG Client 1] Bobo: hi") is None


def test_act_from_code():
    assert act_from_area_code("G2_4_1") == 2
    assert act_from_area_code("C_G1_1") == 1
    assert act_from_area_code("HideoutFelled") is None
    assert act_from_area_code("") is None


# ---------- scraper ----------
def test_scraper_shape(guide_dict):
    secs = guide_dict["sections"]
    assert len(secs) == 92
    assert {s["act"] for s in secs} == {1, 2, 3, 4, 5}
    assert secs[0]["zone"] == "Riverbank" and secs[0]["level_min"] == 1
    steps = [i for s in secs for i in s["items"] if i["kind"] == "step"]
    assert len(steps) == 330
    assert any(st["optional"] for st in steps)
    assert len({st["id"] for st in steps}) == len(steps)
    crypts = next(s for s in secs if s["zone"] == "The Venom Crypts")
    assert crypts["level_min"] == 35
    assert next(s for s in secs if s["title"] == "The Grelwood (Return)")["zone"] == "The Grelwood"
    assert "waypoint" not in [a.lower() for s in secs for a in s["aliases"]]


def test_scraper_validation_rejects_bad_page():
    with pytest.raises(scraper.ScrapeError):
        scraper.build_guide(lambda url: "<html><body><main class='main'></main></body></html>")


def test_bundled_guide_matches_scraper_format():
    data = json.loads((guide_mod.BUNDLED_DIR / "poe2_campaign.json").read_text(encoding="utf-8"))
    scraper.validate(data)


# ---------- tracker ----------
def test_tracker_follows_town_visits(guide):
    done: set[str] = set()
    t = Tracker(guide, done.__contains__)
    route = ["Riverbank", "Clearfell Encampment", "Clearfell", "The Grelwood", "The Red Vale",
             "Clearfell Encampment", "The Grelwood", "Clearfell Encampment", "Grim Tangle"]
    titles = [t.enter_zone(z, 1).title for z in route]
    assert titles == ["Riverbank", "Clearfell Encampment", "Clearfell", "The Grelwood",
                      "The Red Vale", "Clearfell Encampment", "The Grelwood (Return)",
                      "Clearfell Encampment", "Grim Tangle"]
    assert len({id(x) for x in titles}) >= 1


def test_tracker_skips_completed_visit(guide):
    done: set[str] = set()
    t = Tracker(guide, done.__contains__)
    first_town = t.enter_zone("Clearfell Encampment", 1)
    done.update(s.id for s in first_town.steps)
    t.cursor = 0
    assert t.enter_zone("Clearfell Encampment", 1).index > first_town.index


def test_tracker_off_guide_and_aliases(guide):
    t = Tracker(guide, lambda _: False)
    start = t.cursor
    assert t.enter_zone("My Hideout", None) is None
    assert t.off_guide_zone == "My Hideout" and t.cursor == start
    assert t.enter_zone("Holten", None).title.startswith("Interlude 5.1")


def test_tracker_act_filter(guide):
    t = Tracker(guide, lambda _: False)
    # Kingsmarch appears in Act 4 and the interlude "Completion" section.
    assert t.enter_zone("Kingsmarch", 4).act == 4


# ---------- rich text / xp zones ----------
def test_richtext():
    out = to_qt_html('Talk to <span class="npc">Renly</span> <span class="reward-tag gem">Gem</span>')
    assert "class=" not in out and "color:#7fc8ff" in out
    assert out.count("<span") == out.count("</span>")


def test_xp_zones():
    z = XpZones.load("poe2")
    assert z.lookup("The Red Vale", 1).rating == "great"
    assert z.lookup("Red Vale", 1).rating == "great"
    assert z.lookup("Azak Bog", 3).rating == "great"
    assert z.lookup("Spires of Deshar", 2).rating == "great"
    assert z.lookup("Clearfell", 1).rating == "low"
    assert z.lookup("Ogham Manor", 1).enter_level == 12
    assert z.lookup("Keth", 2).rating is None


def test_every_great_zone_name_exists_in_guide_or_is_subarea(guide):
    data = json.loads((guide_mod.BUNDLED_DIR / "poe2_xp_zones.json").read_text(encoding="utf-8"))
    names = {guide_mod.normalize(s.zone) for s in guide.sections}
    subareas = {"tomb of the consort", "dreadnought vanguard", "mausoleum of the praetor"}
    for act in data["acts"].values():
        for zone in list(act["great"]) + list(act["enter_level"]):
            n = guide_mod.normalize(zone)
            assert n in names or n in subareas, zone


def test_penalty_estimate_bands():
    # Area 6: safe range for L1-L15 is 3, so level 3 is OK, 2 is 1 outside, 1 is 2 outside.
    assert xp.levels_outside(3, 6) == 0
    assert xp.levels_outside(2, 6) == 1 and xp.penalty_estimate(1) == "~5–10%"
    assert xp.levels_outside(1, 6) == 2 and xp.penalty_estimate(2) == "~20–50%"
    assert xp.penalty_estimate(3) == "~20–50%"
    assert xp.penalty_estimate(4) == "60%+" and xp.penalty_estimate(9) == "60%+"
    assert xp.penalty_estimate(0) == ""


# ---------- log watcher ----------
SCENE = "2026/01/01 10:00:00 123 abc [INFO Client 1] [SCENE] Set Source [{}]\n"


@pytest.fixture
def watcher():
    # A full QApplication: later widget tests can't run once a bare QCoreApplication exists.
    from PySide6.QtWidgets import QApplication
    from multitool.core.log_watcher import LogWatcher
    app = QApplication.instance() or QApplication([])
    w = LogWatcher()
    events = []
    w.zone_entered.connect(lambda name, code, lvl, backfill: events.append((name, backfill)))
    yield w, events
    w.stop()
    del app       # kept referenced until here so Qt stays alive for the test


def test_log_appearing_later_is_backfilled_not_streamed(tmp_path, watcher):
    w, events = watcher
    log = tmp_path / "Client.txt"
    w.start(str(log))                      # file doesn't exist yet
    log.write_text("".join(SCENE.format(z) for z in ("Clearfell", "Grelwood", "Red Vale")))
    w.poll()
    assert events == [("Red Vale", True)]  # only the current zone, flagged as backfill
    with log.open("a") as f:
        f.write(SCENE.format("Grim Tangle"))
    w.poll()
    assert events[-1] == ("Grim Tangle", False)


def test_backfill_leaves_partial_last_line_for_poll(tmp_path, watcher):
    w, events = watcher
    log = tmp_path / "Client.txt"
    full = SCENE.format("Grelwood")
    log.write_text(SCENE.format("Clearfell") + full[:20])   # second line still being written
    w.start(str(log))
    assert events == [("Clearfell", True)]
    with log.open("a") as f:
        f.write(full[20:])
    w.poll()
    assert events[-1] == ("Grelwood", False)


def _chars(w):
    seen, found = [], []
    w.character_changed.connect(lambda n, c, lvl, b: seen.append((n, c, lvl, b)))
    w.own_character_found.connect(found.append)
    return seen, found


def test_chat_does_not_switch_character(tmp_path, watcher):
    w, _ = watcher
    seen, found = _chars(w)
    log = tmp_path / "Client.txt"
    log.write_text(INFO + ": Main (Monk) is now level 40\n" + INFO + ": Alt (Witch) is now level 9\n")
    w.start(str(log))
    assert seen == [("Alt", "Witch", 9, True)] and found == ["Main", "Alt"]
    with log.open("a") as f:
        f.write(INFO + "#Stranger: hello\n")
        f.write(INFO + "%Main: back on my main\n")  # even your own name: chat is ignored
    w.poll()
    assert w.current == "Alt" and len(seen) == 1


def test_known_characters_from_settings_and_deaths(tmp_path, watcher):
    w, _ = watcher
    seen, found = _chars(w)
    log = tmp_path / "Client.txt"
    log.write_text("")
    w.set_known_characters(["Saved"])
    w.start(str(log))
    with log.open("a") as f:
        f.write(INFO + ": Saved has been slain.\n")
        f.write(INFO + ": Other has joined the area.\n")
        f.write(INFO + ": Other has been slain.\n")    # someone in your area: ignored
        f.write(INFO + ": Fresh has been slain.\n")    # new and yours
    w.poll()
    assert [s[0] for s in seen] == ["Saved", "Fresh"] and found == ["Fresh"]
    assert seen[-1] == ("Fresh", "", 0, False)


def test_empty_guide_is_not_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    guide_mod.save_user_guide("poe2", {"game": "poe2", "sections": []})
    g = guide_mod.load("poe2")              # falls back to the bundled copy
    assert g is not None and g.sections


# ----- settings -----
def test_settings_wrong_type_section_keeps_defaults(tmp_path):
    from multitool.core.settings import Settings
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"hotkeys": None, "game": "poe3", "campaign": {"opacity": 0.5}}), encoding="utf-8")
    s = Settings(f)
    assert s.get("hotkeys.campaign_toggle") == "Ctrl+Alt+G"
    assert s.get("game") == "poe2"
    assert s.get("campaign.opacity") == 0.5
    s.set("hotkeys.campaign_toggle", "Ctrl+Alt+X")      # no AttributeError
    assert s.get("hotkeys.campaign_toggle") == "Ctrl+Alt+X"


def test_settings_unreadable_file_is_backed_up(tmp_path):
    from multitool.core.settings import Settings
    f = tmp_path / "settings.json"
    f.write_text("{not json", encoding="utf-8")
    s = Settings(f)
    s.set("game", "poe1")
    s.flush()
    assert (tmp_path / "settings.json.bad").read_text(encoding="utf-8") == "{not json"
    assert json.loads(f.read_text(encoding="utf-8"))["game"] == "poe1"


def test_settings_save_failure_still_emits(tmp_path, monkeypatch):
    from multitool.core.settings import Settings
    s = Settings(tmp_path / "settings.json")
    seen = []
    s.changed.connect(seen.append)

    def locked(*_a, **_k):
        raise PermissionError("locked")
    monkeypatch.setattr(Path, "replace", locked)
    s.set("game", "poe1")
    assert not s.flush()
    assert seen == ["game"] and s.get("game") == "poe1" and "locked" in s.save_error


def test_settings_get_returns_a_copy(tmp_path):
    from multitool.core.settings import Settings
    s = Settings(tmp_path / "settings.json")
    s.get("hotkeys")["campaign_toggle"] = "changed"
    assert s.get("hotkeys.campaign_toggle") == "Ctrl+Alt+G"


# ----- hotkeys -----
class _FakeUser32:
    def __init__(self):
        self.registered: dict[int, tuple[int, int]] = {}

    def RegisterHotKey(self, _hwnd, hid, mods, vk):
        if (mods, vk) in self.registered.values():
            return False
        self.registered[hid] = (mods, vk)
        return True

    def UnregisterHotKey(self, _hwnd, hid):
        return self.registered.pop(hid, None) is not None


@pytest.fixture
def hotkeys():
    from PySide6.QtWidgets import QApplication
    from multitool.core.hotkeys import HotkeyManager
    app = QApplication.instance() or QApplication([])
    hk = HotkeyManager()
    hk._user32 = _FakeUser32()
    yield hk
    hk.unregister_all()
    del app


def test_hotkey_ids_are_stable(hotkeys):
    for _ in range(50):                      # e.g. alt-tabbing re-arms the regex slot keys
        hotkeys.register("a", "Ctrl+Alt+G", lambda: None)
        hotkeys.register("b", "Ctrl+Alt+H", lambda: None)
    assert set(hotkeys._user32.registered) == {1, 2}


def test_duplicate_multitool_hotkey_is_reported(hotkeys):
    assert hotkeys.register("a", "Ctrl+Alt+G", lambda: None)
    assert not hotkeys.register("b", "Ctrl+Alt+G", lambda: None)
    assert "another MultiTool hotkey" in hotkeys.errors["b"]


def test_suspend_releases_and_resume_restores(hotkeys):
    hotkeys.register("a", "Ctrl+Alt+G", lambda: None)
    hotkeys.suspend()
    assert hotkeys._user32.registered == {}
    hotkeys.register("b", "Ctrl+Alt+H", lambda: None)   # changed while recording
    hotkeys.resume()
    assert len(hotkeys._user32.registered) == 2


def test_shifted_digit_maps_to_digit_key():
    from multitool.core.hotkeys import MOD_SHIFT, sequence_to_win
    mods, vk = sequence_to_win("Shift+!")
    assert vk == 0x31 and mods & MOD_SHIFT


def test_unknown_game_has_no_log_candidates():
    from multitool.core import paths
    assert paths.candidate_log_paths("poe3") == []


def test_log_replaced_by_a_smaller_file_is_backfilled_not_streamed(tmp_path, watcher):
    w, events = watcher
    log = tmp_path / "Client.txt"
    log.write_text("".join(SCENE.format(z) for z in ("Clearfell", "Grelwood", "Red Vale", "Grim Tangle")))
    w.start(str(log))
    log.write_text("".join(SCENE.format(z) for z in ("Ogham Farmlands", "Ogham Village")))  # new, smaller
    w.poll()
    assert events[-1] == ("Ogham Village", True) and ("Ogham Farmlands", False) not in events


def test_settings_batches_saves(tmp_path, monkeypatch):
    from multitool.core.settings import Settings
    s = Settings(tmp_path / "settings.json")
    writes = []
    real = Path.write_text
    monkeypatch.setattr(Path, "write_text", lambda self, *a, **k: writes.append(1) or real(self, *a, **k))
    for v in range(30, 60):             # an opacity slider drag
        s.set("campaign.opacity", v / 100)
    assert writes == []
    s.flush()
    assert len(writes) == 1
    assert json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))["campaign"]["opacity"] == 0.59


def test_settings_locked_file_is_not_replaced_by_defaults(tmp_path, monkeypatch):
    from multitool.core import settings as settings_mod
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"game": "poe1"}), encoding="utf-8")
    real = Path.read_text

    def locked(self, *a, **k):
        if self == f:
            raise PermissionError("in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", locked)
    monkeypatch.setattr(settings_mod, "READ_RETRY_S", 0)
    s = settings_mod.Settings(f)
    s.set("game", "poe2")
    assert not s.flush() and "Couldn't read" in s.save_error
    monkeypatch.setattr(Path, "read_text", real)
    assert json.loads(f.read_text(encoding="utf-8")) == {"game": "poe1"}
    assert not list(tmp_path.glob("*.bad"))         # a locked file isn't corrupt


def test_settings_briefly_locked_file_is_read_on_retry(tmp_path, monkeypatch):
    from multitool.core import settings as settings_mod
    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"game": "poe1"}), encoding="utf-8")
    real, fails = Path.read_text, [1]

    def flaky(self, *a, **k):
        if self == f and fails:
            fails.pop()
            raise PermissionError("in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", flaky)
    monkeypatch.setattr(settings_mod, "READ_RETRY_S", 0)
    assert settings_mod.Settings(f).get("game") == "poe1"


def test_backup_name_is_never_reused(tmp_path):
    from multitool.core.paths import backup_name
    f = tmp_path / "settings.json"
    first = backup_name(f, ".bad")
    assert first.name == "settings.json.bad"
    first.write_text("x")
    second = backup_name(f, ".bad")
    assert second != first and second.name.endswith(".bad")
    second.write_text("y")
    assert backup_name(f, ".bad") not in (first, second)


def test_hand_edited_geometry_falls_back_to_the_default(tmp_path):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from multitool.core.settings import Settings
    from multitool.ui.overlay import OverlayWindow
    s = Settings(tmp_path / "settings.json")
    s.set("compare.geometry", [10.5, "20", 300, 400])
    w = OverlayWindow(s, "compare", "x", min_size=(100, 100), default_geometry=("left", 5, 6, 200, 210),
                      default_opacity=1.0, style="")
    w.finish_setup()                    # no TypeError
    assert (w.width(), w.height()) == (200, 210)


def test_clear_menu_deletes_submenus():
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication, QMenu
    QApplication.instance() or QApplication([])
    from multitool.ui.overlay import clear_menu
    m = QMenu()
    for _ in range(5):
        clear_menu(m)
        m.addMenu("Sub").addAction("a")
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert len(m.findChildren(QMenu)) == 1


def test_log_replaced_by_a_larger_file_is_backfilled_not_streamed(tmp_path, watcher):
    import os
    w, events = watcher
    log = tmp_path / "Client.txt"
    log.write_text(SCENE.format("Clearfell"))
    w.start(str(log))
    new = tmp_path / "other.txt"            # a different file, bigger than what was read
    new.write_text("".join(SCENE.format(z) for z in ("Grelwood", "Red Vale", "Grim Tangle", "Ogham Farmlands")))
    os.replace(new, log)
    w.poll()
    assert events[-1] == ("Ogham Farmlands", True)
    assert not [e for e in events[1:] if not e[1]]          # nothing replayed as live



@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _stores():
    from multitool.tools.builds.store import BuildStore
    from multitool.tools.compare.store import GearStore
    from multitool.tools.maps.store import MapSessionsStore
    from multitool.tools.notes.store import NotesStore
    return [
        (NotesStore, {"notes": [{"id": "a", "title": "Mine", "html": ""}]}, lambda s: s.add("New")),
        (MapSessionsStore, {"sessions": [], "open": None}, lambda s: s.save_open(None)),
        (BuildStore, {"builds": [], "active": ""}, lambda s: s.remove("x")),
        (GearStore, {"characters": {"Me": {}}}, lambda s: s.add_character("You")),
    ]


@pytest.mark.parametrize("i", range(4))
def test_store_does_not_save_over_a_locked_file(tmp_path, monkeypatch, qapp, i):
    from multitool.core import jsonfile
    cls, content, change = _stores()[i]
    f = tmp_path / "store.json"
    f.write_text(json.dumps(content), encoding="utf-8")
    real = Path.read_text

    def locked(self, *a, **k):
        if self == f:
            raise PermissionError("in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", locked)
    monkeypatch.setattr(jsonfile, "READ_RETRY_S", 0)
    store = cls(f)
    change(store)
    assert "Couldn't read" in store.save_error
    monkeypatch.setattr(Path, "read_text", real)
    assert json.loads(f.read_text(encoding="utf-8")) == content
    assert not list(tmp_path.glob("*.bad"))


@pytest.mark.parametrize("bad", ["{not json", "[1, 2]", '{"notes": 5, "sessions": 5, "builds": 5, "characters": 5}'])
@pytest.mark.parametrize("i", range(4))
def test_store_sets_aside_a_corrupt_file(tmp_path, qapp, i, bad):
    cls, _, change = _stores()[i]
    f = tmp_path / "store.json"
    f.write_text(bad, encoding="utf-8")
    store = cls(f)
    change(store)
    assert store.save_error == ""
    assert (tmp_path / "store.json.bad").read_text(encoding="utf-8") == bad
    assert f.exists()                                       # saved afresh


def test_gear_save_failure_keeps_the_change_and_refreshes(tmp_path, monkeypatch, qapp):
    from multitool.tools.compare.store import GearStore
    store = GearStore(tmp_path / "gear.json")
    seen = []
    store.changed.connect(lambda: seen.append(1))
    monkeypatch.setattr(Path, "replace", lambda self, target: (_ for _ in ()).throw(PermissionError("in use")))
    assert store.add_character("Me")
    assert seen and "Couldn't save gear" in store.save_error and "Me" in store.characters
