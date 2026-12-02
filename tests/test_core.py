import json
from pathlib import Path

import pytest

from multitool.core.logparse import (AreaEvent, LevelEvent, SceneEvent, act_from_area_code,
                                     parse_line)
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
    assert parse_line('2026/12/02 10:00:00 123 abc [DEBUG Client 1] Generating level 4 area "G1_5" with seed 123') == AreaEvent("G1_5", 4)
    assert parse_line("2026/12/02 10:00:00 123 abc [INFO Client 1] : Bobo (Warrior) is now level 12") == LevelEvent("Bobo", "Warrior", 12)
    assert parse_line("random line") is None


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
    _app = QApplication.instance() or QApplication([])
    w = LogWatcher()
    events = []
    w.zone_entered.connect(lambda name, code, lvl, backfill: events.append((name, backfill)))
    yield w, events
    w.stop()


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


def test_empty_guide_is_not_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    guide_mod.save_user_guide("poe2", {"game": "poe2", "sections": []})
    g = guide_mod.load("poe2")              # falls back to the bundled copy
    assert g is not None and g.sections
