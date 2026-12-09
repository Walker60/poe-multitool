import pytest

from multitool.tools.compare.stats import compare, read_item, slot_for
from multitool.tools.compare.store import GearStore

MACE_OLD = """Item Class: Two Hand Maces
Rarity: Rare
Brood Mallet
Temple Maul
--------
Quality: +10% (augmented)
Physical Damage: 40-80 (augmented)
Critical Hit Chance: 5.00%
Attacks per Second: 1.20
--------
Requires: Level 33, 76 Str
--------
Item Level: 40
--------
{ Prefix Modifier "Heavy" (Tier: 5) — Damage, Physical, Attack }
40(35-44)% increased Physical Damage
{ Suffix Modifier "of the Brute" (Tier: 6) — Attribute }
+12(9-12) to Strength
"""

MACE_NEW = """Item Class: Two Hand Maces
Rarity: Rare
Grim Bludgeon
Temple Maul
--------
Physical Damage: 50-90 (augmented)
Fire Damage: 10-20 (augmented)
Critical Hit Chance: 5.00%
Attacks per Second: 1.32 (augmented)
--------
Requires: Level 40, 90 Str
--------
Item Level: 52
--------
{ Prefix Modifier "Cruel" (Tier: 3) — Damage, Physical, Attack }
70(65-84)% increased Physical Damage
{ Prefix Modifier "Smouldering" (Tier: 6) — Damage, Elemental, Fire, Attack }
Adds 10(8-11) to 20(16-21) Fire Damage
{ Suffix Modifier "of Skill" (Tier: 6) — Attack, Speed }
10(8-10)% increased Attack Speed
{ Suffix Modifier "of the Brute" (Tier: 6) — Attribute }
+12(9-12) to Strength
{ Suffix Modifier "of the Lightning" (Tier: 4) — Elemental, Lightning, Resistance }
+20(16-20)% to Lightning Resistance
"""

HELMET = """Item Class: Helmets
Rarity: Magic
Hale Iron Cap of the Narwhal
--------
Armour: 120 (augmented)
--------
Item Level: 30
--------
{ Prefix Modifier "Reinforced" (Tier: 6) — Defences }
30(25-34)% increased Armour
{ Prefix Modifier "Hale" (Tier: 7) — Life }
+25(20-30) to maximum Life
"""

RING_A = """Item Class: Rings
Rarity: Rare
Doom Knot
Amethyst Ring
--------
Item Level: 82
--------
{ Implicit Modifier — Resistance }
+13(7-13)% to Chaos Resistance (implicit)
--------
{ Prefix Modifier "Hale" (Tier: 3) — Life }
+25(20-30) to maximum Life
"""

RING_B = RING_A.replace("Doom Knot", "Storm Loop").replace("+25(20-30)", "+40(35-45)")
RING_C = RING_A.replace("Doom Knot", "Gale Band")


def test_reads_weapon_damage_and_dps():
    old, new = read_item(MACE_OLD), read_item(MACE_NEW)
    assert old.damage == {"Physical": (40.0, 80.0)}
    assert old.props["Attacks per Second"] == 1.2
    assert old.dps()["Total"] == pytest.approx(72.0)           # 60 avg * 1.2
    assert new.dps()["Physical"] == pytest.approx(70 * 1.32)
    assert new.dps()["Elemental"] == pytest.approx(15 * 1.32)
    assert new.is_melee and slot_for(new.item_class)[0] == "weapon"


def test_weapon_comparison_dps_and_mods():
    result = compare(read_item(MACE_NEW), read_item(MACE_OLD))
    total = result.dps[0]
    assert total.label == "Total DPS"
    assert total.delta == pytest.approx(85 * 1.32 - 72)
    assert total.change.startswith("+") and "%" in total.change
    assert [r.label for r in result.dps] == ["Total DPS", "Physical DPS", "Elemental DPS"]
    # local mods are already in the damage/speed lines, so they aren't listed again
    labels = [r.label for r in result.mods]
    assert labels == ["+20% to Lightning Resistance"]
    assert result.unchanged == 1                                   # +12 Strength on both
    aps = next(r for r in result.properties if r.label == "Attacks per Second")
    assert aps.change == "+0.12" and aps.delta > 0


def test_losses_and_global_mods():
    new = read_item(RING_A)
    result = compare(new, read_item(RING_B))
    life = result.mods[0]
    assert life.label == "−15 to maximum Life" and life.delta < 0
    assert (life.old, life.new) == ("40", "25")
    assert not result.dps and result.unchanged == 1


def test_armour_local_mods_hidden_and_empty_slot():
    helm = read_item(HELMET)
    assert helm.props["Armour"] == 120
    assert list(helm.mods) == ["# to maximum Life"]
    result = compare(helm, None)
    assert result.properties[0].label == "Armour" and result.properties[0].old == ""
    assert result.mods[0].label == "+25 to maximum Life"


def test_store_keeps_two_rings(tmp_path):
    store = GearStore(tmp_path / "gear.json")
    for text in (RING_A, RING_B, RING_C):
        store.equip("Hero", read_item(text))
    assert [i.name for i in store.equipped("Hero", "Rings")] == ["Storm Loop", "Gale Band"]
    store.equip("Hero", read_item(RING_A), replace=1)
    assert [i.name for i in store.equipped("Hero", "Rings")] == ["Storm Loop", "Doom Knot"]
    store.equip("Hero", read_item(MACE_OLD))
    reloaded = GearStore(tmp_path / "gear.json")
    assert [i.name for i in reloaded.equipped("Hero", "weapon")] == ["Brood Mallet"]
    assert reloaded.known_characters() == ["Hero"]
    reloaded.remove("Hero", "weapon", 0)
    assert reloaded.equipped("Hero", "weapon") == []


def test_new_character_is_kept_with_no_gear(tmp_path):
    store = GearStore(tmp_path / "gear.json")
    assert store.add_character("  Alt  ")
    assert not store.add_character("Alt")
    assert not store.add_character("   ")
    reloaded = GearStore(tmp_path / "gear.json")
    assert reloaded.known_characters() == ["Alt"]
    reloaded.equip("Alt", read_item(RING_A))
    reloaded.clear("Alt")
    assert reloaded.known_characters() == []


def test_equipped_indexed_keeps_raw_index_past_unparsable_items(tmp_path):
    store = GearStore(tmp_path / "gear.json")
    store.characters["Hero"] = {"Rings": ["not an item", RING_A]}
    assert [(i, it.name) for i, it in store.equipped_indexed("Hero", "Rings")] == [(1, read_item(RING_A).name)]


def test_higher_mana_cost_is_a_loss():
    from multitool.tools.compare.stats import LOWER_IS_BETTER_MODS
    assert LOWER_IS_BETTER_MODS.search("#% increased Mana Cost of Skills")
    assert not LOWER_IS_BETTER_MODS.search("#% reduced Mana Cost of Skills")
    assert not LOWER_IS_BETTER_MODS.search("#% increased Physical Damage")


def test_weapon_against_item_without_attack_damage_shows_zero_old_dps():
    mace, helm = read_item(MACE_NEW), read_item(HELMET)
    rows = compare(mace, helm).dps
    total = next(r for r in rows if r.label == "Total DPS")
    assert total.old == "0" or float(total.old) == 0
    assert total.change


def test_item_from_build_compares_by_slot():
    from multitool.tools.compare.stats import item_from_build
    gear = {"slot": "body", "name": "Doom Shroud · Vaal Regalia", "unique": False,
            "stats": ["Energy Shield: 300"], "mods": ["+80 to maximum Life", "+30% to Fire Resistance"]}
    item = item_from_build(gear)
    assert item.slot[0] == "Body Armours"
    assert item.mods["# to maximum Life"] == [80]
    assert item_from_build({"slot": "mainHand", "name": "Staff"}).slot[0] == "weapon"
    assert item_from_build({"slot": "flask1", "name": "Greater Mana Flask"}).item_class == "Mana Flasks"
    assert item_from_build({"slot": "nope", "name": "x"}) is None


def test_build_weapon_keeps_its_local_mods_and_unknown_dps():
    from multitool.tools.compare.stats import item_from_build
    # A build's weapon has no damage lines, so its local damage mods can't be folded into them.
    gear = {"slot": "mainHand", "name": "Doom Hammer · Temple Maul",
            "mods": ["150% increased Physical Damage", "Adds 20 to 40 Fire Damage"]}
    old = item_from_build(gear)
    assert old.mods["#% increased Physical Damage"] == [150]
    assert old.mods["Adds # to # Fire Damage"] == [20, 40]
    c = compare(read_item(MACE_NEW), old)
    total = next(r for r in c.dps if r.label == "Total DPS")
    assert total.old == "" and total.change == ""          # unknown, not "0 → 112"
    assert any("Physical Damage" in r.label and r.delta < 0 for r in c.mods)
    # a real copied weapon still folds them into its damage lines
    assert "#% increased Physical Damage" not in read_item(MACE_OLD).mods


def test_build_armour_without_stats_compares_mods_not_zero_properties():
    from multitool.tools.compare.stats import item_from_build
    old = item_from_build({"slot": "body", "name": "Shroud · Vaal Regalia",
                           "mods": ["50% increased Energy Shield"]})
    assert old.mods["#% increased Energy Shield"] == [50]
    new = read_item("Item Class: Body Armours\nRarity: Rare\nX\nVaal Regalia\n--------\n"
                    "Energy Shield: 200 (augmented)\n--------\nItem Level: 80\n--------\n"
                    "+50 to maximum Life\n")
    props = compare(new, old).properties
    assert props and all(r.old == "" for r in props)


FLASK = """Item Class: Life Flasks
Rarity: Magic
Concentrated Ultimate Life Flask of the Medic
--------
Quality: +20% (augmented)
Recovers 1200 (augmented) Life over 3.00 Seconds
Consumes 10 of 75 Charges on use
Currently has 75 Charges
--------
Requires: Level 50
--------
Item Level: 80
--------
25% increased Amount Recovered
--------
Right click to drink. Can only hold charges while in belt.
"""

CHARM = """Item Class: Charms
Rarity: Magic
Thawing Charm
--------
Lasts 3.00 (augmented) Seconds
Consumes 40 of 80 Charges on use
Currently has 80 Charges
--------
Item Level: 60
--------
+12 to maximum Life
"""


def test_flask_and_charm_properties_are_not_mods():
    assert list(read_item(FLASK).mods) == ["#% increased Amount Recovered"]
    assert list(read_item(CHARM).mods) == ["# to maximum Life"]


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class _OverlayTool:
    """Just what CompareOverlay asks of its tool."""

    def __init__(self, tmp_path):
        from multitool.core.settings import Settings
        self.store = GearStore(tmp_path / "gear.json")
        self.settings = Settings(tmp_path / "settings.json")

    def character(self):
        return "Hero"

    def build_items(self, _slot):
        return []

    def usage_text(self):
        return ""

    def equip_hotkey(self):
        return "Ctrl+Alt+E"


def test_failed_copy_keeps_the_last_item_in_recent(qapp, tmp_path):
    from multitool.tools.compare.overlay import CompareOverlay
    ov = CompareOverlay(_OverlayTool(tmp_path))
    ov.present()
    ov.show_item(read_item(MACE_OLD))
    ov.show_message("No item copied.", error=True)
    ov.show_item(read_item(MACE_NEW))
    assert [r.name for r in ov.recent] == ["Brood Mallet"]
    ov.hide()
