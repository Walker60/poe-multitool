import json

import pytest

from multitool.core.logparse import AreaEvent, is_atlas_map, parse_line
from multitool.tools.maps.tracker import MapTracker, fmt_duration, session_stats

GEN = '2026/12/02 10:00:00 123 abc [DEBUG Client 1] Generating level {lvl} area "{code}" with seed {seed}\n'
SCENE = "2026/12/02 10:00:00 123 abc [INFO Client 1] [SCENE] Set Source [{}]\n"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---------- log parsing ----------
def test_seed_parsed():
    assert parse_line(GEN.format(lvl=79, code="MapCrimsonShores", seed=4242)) == AreaEvent("MapCrimsonShores", 79, 4242)
    assert parse_line('x Generating level 4 area "G1_5"') == AreaEvent("G1_5", 4, 0)


def test_is_atlas_map():
    assert is_atlas_map("MapCrimsonShores") and is_atlas_map("MapWorldsBeach") and is_atlas_map("MapUniqueVault")
    assert not is_atlas_map("HideoutFelled") and not is_atlas_map("MapHideoutShrine")
    assert not is_atlas_map("G1_5") and not is_atlas_map("") and not is_atlas_map(None)


@pytest.mark.parametrize("seed", [4242, 3_000_000_000, 2**64 - 1])     # seeds go past 2^31
def test_watcher_area_entered_carries_seed(tmp_path, qapp, seed):
    from multitool.core.log_watcher import LogWatcher
    log = tmp_path / "Client.txt"
    log.write_text("")
    w = LogWatcher()
    got, zones = [], []
    w.area_entered.connect(lambda *a: got.append(a))
    w.zone_entered.connect(lambda *a: zones.append(a))
    w.start(str(log))
    with log.open("a") as f:
        f.write(GEN.format(lvl=79, code="MapCrimsonShores", seed=seed) + SCENE.format("Crimson Shores"))
    w.poll()
    w.stop()
    assert got == [("Crimson Shores", "MapCrimsonShores", 79, seed, False)]
    assert zones == [("Crimson Shores", "MapCrimsonShores", 79, False)]


# ---------- tracker ----------
def test_same_seed_continues_and_new_seed_is_new_run():
    t = MapTracker()
    t.start_session(0)
    t.enter("Crimson Shores", "MapCrimsonShores", 79, 1, 10)
    assert t.map_elapsed(70) == 60
    t.enter("Hideout", "HideoutFelled", 1, 99, 70)          # paused
    assert not t.in_map and t.map_elapsed(500) == 60
    t.enter("Crimson Shores", "MapCrimsonShores", 79, 1, 100)
    t.enter("Hideout", "HideoutFelled", 1, 98, 130)
    assert t.map_elapsed(130) == 90
    t.enter("Crimson Shores", "MapCrimsonShores", 79, 2, 140)   # same name, other seed
    t.enter("Hideout", "HideoutFelled", 1, 97, 160)
    rec = t.end_session(200)
    assert [m["seconds"] for m in rec["maps"]] == [90, 20]
    assert rec["outside_seconds"] == 10 + 30 + 10 + 40       # 0-10, 70-100, 130-140, 160-200
    st = session_stats(rec)
    assert st["map_count"] == 2 and st["total_seconds"] == 200 and st["avg_map_seconds"] == 55
    assert st["by_name"] == [("Crimson Shores", 2, 55, 20)]


def test_no_session_times_map_but_keeps_only_last():
    t = MapTracker()
    t.enter("Hideout", "HideoutFelled", 1, 9, 0)
    assert t.outside_elapsed(50) == 0                         # no session: no outside time
    t.enter("A", "MapA", 70, 1, 10)
    t.enter("Hideout", "HideoutFelled", 1, 9, 20)
    t.enter("A", "MapA", 70, 1, 30)                           # back in through a portal
    assert t.map_elapsed(40) == 20
    t.enter("B", "MapB", 70, 2, 40)
    t.enter("A", "MapA", 70, 1, 50)                           # A was forgotten: starts over
    assert t.map_elapsed(55) == 5
    assert t.end_session(60) is None


def test_session_started_inside_a_map_counts_it():
    t = MapTracker()
    t.enter("A", "MapA", 70, 1, 0)
    t.start_session(30)
    t.enter("Hideout", "HideoutFelled", 1, 9, 50)
    rec = t.end_session(60)
    assert rec["maps"][0]["seconds"] == 50 and rec["outside_seconds"] == 10


def test_end_session_in_a_map_and_game_stop():
    t = MapTracker()
    t.start_session(0)
    t.enter("A", "MapA", 70, 1, 0)
    snap = t.snapshot(30)
    assert snap["ended"] is None and snap["maps"][0]["seconds"] == 30
    rec = t.end_session(40)
    assert rec["maps"][0]["seconds"] == 40 and rec["ended"] == 40
    assert t.in_map and t.map_elapsed(50) == 50               # the map timer keeps going
    t.stop(60)
    assert not t.in_map and t.map_elapsed(100) == 60



def test_new_session_does_not_reuse_the_last_sessions_time():
    t = MapTracker()
    t.start_session(0)
    t.enter("A", "MapA", 70, 1, 0)
    t.enter("B", "MapB", 70, 2, 100)
    t.enter("Hideout", "HideoutFelled", 1, 9, 400)
    t.end_session(410)
    t.enter("B", "MapB", 70, 2, 420)                          # back in by the open portal
    t.start_session(430)
    t.enter("Hideout", "HideoutFelled", 1, 9, 440)
    rec = t.end_session(450)
    assert [m["seconds"] for m in rec["maps"]] == [10]        # not B's 300s from session 1
    t.enter("A", "MapA", 70, 1, 460)                          # an older map of session 1: fresh
    assert t.map_elapsed(470) == 10

def test_fmt_duration():
    assert fmt_duration(0) == "0:00" and fmt_duration(75) == "1:15" and fmt_duration(3725) == "1:02:05"


# ---------- store ----------
def test_store_roundtrip_and_leftover_open_session(tmp_path, qapp):
    from multitool.tools.maps.store import MapSessionsStore
    path = tmp_path / "map_sessions.json"
    s = MapSessionsStore(path)
    t = MapTracker()
    t.start_session(0)
    t.enter("A", "MapA", 70, 1, 5)
    s.add(t.end_session(65))
    t.start_session(100)
    t.enter("B", "MapB", 70, 2, 110)
    s.save_open(t.snapshot(150))                              # then MultiTool crashes
    again = MapSessionsStore(path)
    first, left = again.sessions()
    assert first["maps"][0]["seconds"] == 60 and first["ended"] == 65
    # still in A when the first session ended: the second one counts A only from its start
    assert left["ended"] == 150 and [m["seconds"] for m in left["maps"]] == [10, 40]
    assert json.loads(path.read_text())["open"] is None
    again.delete(first["id"])
    assert [x["id"] for x in MapSessionsStore(path).sessions()] == [left["id"]]


def test_store_ignores_bad_file(tmp_path, qapp):
    from multitool.tools.maps.store import MapSessionsStore
    path = tmp_path / "map_sessions.json"
    path.write_text("not json")
    assert MapSessionsStore(path).sessions() == []
    path.write_text(json.dumps({"sessions": [{"id": "x"}, 5, {"id": "y", "started": 1, "maps": [{}]}]}))
    assert [x["id"] for x in MapSessionsStore(path).sessions()] == ["y"]


def test_session_names(tmp_path, qapp):
    from multitool.tools.maps.store import MapSessionsStore
    from multitool.tools.maps.tracker import session_label
    path = tmp_path / "map_sessions.json"
    s = MapSessionsStore(path)
    t = MapTracker()
    t.start_session(0)
    assert t.snapshot(1)["name"] == ""
    t.session["name"] = "Breach farm"                  # named while running
    s.save_open(t.snapshot(5))
    assert MapSessionsStore(path).sessions()[0]["name"] == "Breach farm"   # kept through a crash
    t.start_session(10)                                # already running: no-op
    rec = t.end_session(20)
    assert rec["name"] == "Breach farm"
    s2 = MapSessionsStore(tmp_path / "other.json")
    s2.add(rec)
    s2.rename(rec["id"], "  Juiced T15s ")
    assert MapSessionsStore(tmp_path / "other.json").get(rec["id"])["name"] == "Juiced T15s"
    assert session_label({"name": ""}, "10 Dec 14:05") == "10 Dec 14:05"
    assert session_label({"name": "Juiced"}, "10 Dec 14:05") == "Juiced"
    path.write_text(json.dumps({"sessions": [{"id": "old", "started": 1}]}))   # from before names
    assert MapSessionsStore(path).get("old")["name"] == ""
