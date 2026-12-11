"""Campaign tracker, progress profiles and guide loading."""
import json

import pytest

from multitool.tools.campaign import guide as guide_mod
from multitool.tools.campaign.guide import from_dict
from multitool.tools.campaign.progress import Progress
from multitool.tools.campaign.tracker import Tracker


def _guide(*zones):
    """zones: (zone, [step optional flags]) per section, all in act 1."""
    secs = []
    for i, (zone, flags) in enumerate(zones):
        secs.append({"id": f"s{i}", "act": 1, "title": zone, "zone": zone,
                     "items": [{"kind": "step", "html": "x", "id": f"s{i}-{j}", "optional": o}
                               for j, o in enumerate(flags)]})
    return from_dict({"sections": secs})


def _tracker(g, done=(), cursor=0):
    done = set(done)
    return Tracker(g, lambda sid: sid in done, cursor), done


@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))


def test_reentering_finished_zone_stays_put():
    # Town at 0 and 2; the earlier visit has an unchecked optional step.
    g = _guide(("Town", [False, True]), ("Field", [False]), ("Town", [False]))
    t, _ = _tracker(g, done={"s0-0", "s1-0", "s2-0"}, cursor=2)
    assert t.enter_zone("Town").index == 2


def test_optional_steps_do_not_block_completion():
    g = _guide(("Town", [False, True]), ("Field", [False]), ("Town", [False]))
    t, _ = _tracker(g, done={"s0-0"}, cursor=1)
    # Visit 0 counts as done (only its optional step is open), so the later visit is picked.
    assert t.enter_zone("Town").index == 2


def test_prefers_later_visit_over_earlier_unchecked_one():
    g = _guide(("Town", [False]), ("Field", [False]), ("Town", [False]), ("Swamp", [False]))
    t, _ = _tracker(g, done={"s2-0"}, cursor=1)
    # Visit 0 is unchecked but behind; visit 2 is ahead (even though done) and wins.
    assert t.enter_zone("Town").index == 2


def test_looks_back_only_when_nothing_ahead():
    g = _guide(("Town", [False]), ("Field", [False]), ("Town", [False]), ("Swamp", [False]))
    t, _ = _tracker(g, done={"s0-0"}, cursor=3)
    assert t.enter_zone("Town").index == 2      # latest earlier visit when all are done
    t2, _ = _tracker(g, done={"s2-0"}, cursor=3)
    assert t2.enter_zone("Town").index == 0     # an unchecked earlier visit first


def test_section_of_only_optional_steps_needs_them():
    g = _guide(("Field", [True]))
    t, done = _tracker(g)
    assert not t.section_complete(g.sections[0])
    done.add("s0-0")
    assert t.section_complete(g.sections[0])


def test_bundled_guide_reentry_after_finishing_stays():
    g = guide_mod.load("poe2")
    t, done = _tracker(g)
    sec = g.sections[5]
    t.go_to(sec.index)
    done.update(st.id for st in sec.steps)
    assert t.enter_zone(sec.zone, sec.act).index == sec.index


def test_progress_stores_name_and_lists_it():
    p = Progress("poe2", "Foo Bar")
    p.set_done("a", True)
    assert json.loads(p.path.read_text(encoding="utf-8"))["name"] == "Foo Bar"
    assert Progress("poe2", "Foo Bar").done == {"a"}


def test_progress_names_that_sanitise_alike_get_separate_files():
    Progress("poe2", "A.B").set_done("x", True)
    Progress("poe2", "A_B").set_done("y", True)
    assert Progress("poe2", "A.B").done == {"x"}
    assert Progress("poe2", "A_B").done == {"y"}


def test_progress_reads_old_files_without_a_name(tmp_path):
    d = tmp_path / "progress" / "poe2"
    d.mkdir(parents=True)
    (d / "Foo_Bar.json").write_text(json.dumps({"done": ["old"], "cursor": 3}), encoding="utf-8")
    p = Progress("poe2", "Foo Bar")
    assert p.done == {"old"} and p.cursor == 3


@pytest.mark.parametrize("content", ["[]", "null", '{"done": 5, "cursor": "x"}', "not json"])
def test_progress_survives_malformed_files(tmp_path, content):
    d = tmp_path / "progress" / "poe2"
    d.mkdir(parents=True)
    (d / "default.json").write_text(content, encoding="utf-8")
    p = Progress("poe2", "")
    assert p.done == set() and p.cursor == 0


@pytest.mark.parametrize("content", ['{"sections": [1]}', '{"sections": [{"id": 1, "items": [2]}]}', "[]"])
def test_malformed_user_guide_falls_back_to_bundled(tmp_path, content):
    p = guide_mod.user_guide_path("poe2")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    g = guide_mod.load("poe2")
    assert g is not None and len(g.sections) > 50


def test_layout_menu_checkmark_and_setting_agree(tmp_path, monkeypatch):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from multitool.core.settings import Settings
    from multitool.tools.campaign.layout import LayoutOverlay

    class Tool:
        settings = Settings(tmp_path / "settings.json")
    ov = LayoutOverlay(Tool())
    action = ov._actions["show_tips"]
    assert action.isChecked()
    ov.settings.set("layout.show_tips", False, save=False)      # changed elsewhere: the menu is stale
    action.trigger()                                            # the user unticks it
    assert not action.isChecked() and ov.settings.get("layout.show_tips") is False
    action.trigger()
    assert action.isChecked() and ov.settings.get("layout.show_tips") is True


def test_progress_locked_file_is_not_saved_over(tmp_path, monkeypatch):
    from pathlib import Path
    from multitool.core import jsonfile
    Progress("poe2", "Me").set_done("a", True)
    f = Progress("poe2", "Me").path
    before = f.read_text(encoding="utf-8")
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text",
                        lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("in use"))
                        if self == f else real(self, *a, **k))
    monkeypatch.setattr(jsonfile, "READ_RETRY_S", 0)
    p = Progress("poe2", "Me")
    p.set_done("b", True)
    assert "Couldn't read" in p.save_error
    monkeypatch.setattr(Path, "read_text", real)
    assert f.read_text(encoding="utf-8") == before


def test_progress_save_failure_keeps_the_change(monkeypatch):
    from pathlib import Path
    p = Progress("poe2", "Me")
    monkeypatch.setattr(Path, "replace", lambda self, target: (_ for _ in ()).throw(PermissionError("in use")))
    p.set_done("a", True)                                   # no exception
    assert p.is_done("a") and "Couldn't save" in p.save_error
