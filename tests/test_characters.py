"""Shared character profiles: the store, log-driven updates and migration of the old settings."""
import pytest

from multitool.core.characters import CharacterStore
from multitool.core.settings import Settings


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


@pytest.fixture
def settings(tmp_path):
    return Settings(tmp_path / "settings.json")


def test_add_current_and_levels(settings, qapp):
    s = CharacterStore(settings)
    assert s.names() == [] and s.current() == ""
    assert s.add("Hero", 42, "Witch", make_current=True)
    assert not s.add("  ")
    assert s.names() == ["Hero"] and s.current() == "Hero"
    assert s.level("Hero") == 42 and s.char_class("Hero") == "Witch"
    s.add("Hero", 0)                       # 0 keeps what is known
    assert s.level("Hero") == 42
    s.set_level("Hero", 7)
    assert s.level("Hero") == 7


def test_set_current_creates_and_remove_clears(settings, qapp):
    s = CharacterStore(settings)
    s.set_current("Alt")
    assert s.current() == "Alt" and s.names() == ["Alt"]
    s.remove("Alt")
    assert s.current() == "" and s.names() == []


def test_changed_signal_and_persistence(settings, qapp, tmp_path):
    s = CharacterStore(settings)
    hits = []
    s.changed.connect(lambda: hits.append(1))
    s.add("Hero", 10, make_current=True)
    assert hits
    settings.flush()                    # saves are batched
    again = CharacterStore(Settings(tmp_path / "settings.json"))
    assert again.current() == "Hero" and again.level("Hero") == 10


def test_profiles_are_per_game(settings, qapp):
    s = CharacterStore(settings)
    s.add("Poe2Hero", 5, make_current=True)
    settings.set("game", "poe1")
    assert s.names() == [] and s.current() == ""
    s.add("Poe1Hero", 9, make_current=True)
    settings.set("game", "poe2")
    assert s.names() == ["Poe2Hero"] and s.current() == "Poe2Hero"


def test_level_up_updates_only_the_current_profile(settings, qapp):
    s = CharacterStore(settings)
    s.add("Hero", 10, make_current=True)
    s.add("Other", 20)
    s.on_level_up("Hero", "Witch", 11)
    assert s.level("Hero") == 11 and s.char_class("Hero") == "Witch"
    s.on_level_up("Other", "Monk", 21)       # not the selected profile
    assert s.level("Other") == 20 and s.current() == "Hero"
    s.on_level_up("Stranger", "Monk", 5)     # unknown: no profile is created
    assert s.names() == ["Hero", "Other"]


def test_log_character_change_adds_and_switches(settings, qapp):
    s = CharacterStore(settings)
    s.add("Hero", 10, make_current=True)
    s.on_character_changed("New", "Ranger", 3, False)
    assert s.current() == "New" and s.level("New") == 3
    s.on_character_changed("Hero", "Witch", 0, False)    # unknown level keeps the saved one
    assert s.current() == "Hero" and s.level("Hero") == 10


def test_migrates_old_settings(tmp_path, qapp):
    st = Settings(tmp_path / "settings.json")
    st.set("log_characters.poe2", ["Logged"])
    st.set("regex.character", "Chosen")
    s = CharacterStore(st)
    assert s.names() == ["Chosen", "Logged"] and s.current() == "Chosen"
    st.set("regex.character", "Later")        # runs once only
    assert "Later" not in CharacterStore(st).names()


def test_tolerates_a_corrupt_section(settings, qapp):
    settings.set("characters.poe2", {"current": 5, "profiles": {"Bad": "x", "Hero": {"level": 999}}})
    s = CharacterStore.__new__(CharacterStore)
    s.settings = settings
    assert s.current() == "" and s.level("Bad") == 0 and s.level("Hero") == 0


def test_set_class_and_clear(settings, qapp):
    s = CharacterStore(settings)
    s.add("Hero", 10, "Witch")
    s.set_class("Hero", "Infernalist")
    assert s.char_class("Hero") == "Infernalist" and s.level("Hero") == 10
    s.set_class("Hero", "")
    assert s.char_class("Hero") == ""
