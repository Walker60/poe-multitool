import json
from pathlib import Path

import pytest

from multitool.tools.builds import mobalytics
from multitool.tools.builds.store import BuildStore

FIXTURE = Path(__file__).parent / "fixtures" / "mobalytics_build.html"
PROFILE_FIXTURE = Path(__file__).parent / "fixtures" / "mobalytics_profile_build.html"
PROFILE_URL = "https://mobalytics.gg/poe-2/profile/misoxshiru/builds/infinite-hammer-of-the-gods-spam-titan"
SLUG = "naviras-fracturing-varashta-league-starter"


@pytest.fixture(scope="module")
def build():
    doc = mobalytics.find_document(mobalytics.extract_state(FIXTURE.read_text(encoding="utf-8")))
    return mobalytics.parse_document(doc, SLUG, mobalytics.build_url(SLUG))


def test_parse_link_accepts_links_and_bare_slugs():
    url = f"https://mobalytics.gg/poe-2/builds/{SLUG}"
    assert mobalytics.parse_link(url) == (SLUG, url)
    assert mobalytics.parse_link(f"  {url}/?utm_source=x#top ") == (SLUG, url)
    assert mobalytics.parse_link(f"mobalytics.gg/poe-2/builds/{SLUG}") == (SLUG, url)
    assert mobalytics.parse_link(SLUG) == (SLUG, url)
    assert mobalytics.parse_link(SLUG, allow_bare=False) is None


def test_parse_link_accepts_community_builds():
    assert mobalytics.parse_link(PROFILE_URL + "?ref=x") == (
        "misoxshiru/infinite-hammer-of-the-gods-spam-titan", PROFILE_URL)


@pytest.mark.parametrize("text", ["", "   ", "https://example.com/poe-2/builds/x",
                                  "https://mobalytics.gg/poe-2/profile/x/guides/y", "two words"])
def test_parse_link_rejects_other_text(text):
    assert mobalytics.parse_link(text) is None


def test_header(build):
    assert build["name"].endswith("Varashta League Starter Guide w/Acts Walkthrough")
    assert build["class"] == "Sorceress" and build["ascendancy"] == "Disciple of Varashta"
    assert build["author"] == "MisoxShiru"
    assert build["url"] == f"https://mobalytics.gg/poe-2/builds/{SLUG}"


def test_variants_follow_the_guide_stages(build):
    titles = [v["title"] for v in build["variants"]]
    assert titles[0].startswith("Act 1") and titles[-1] == "Act 4 to Endgame" and len(titles) == 4


def test_gear_and_weapon_sets(build):
    gear = {i["label"]: i for i in build["variants"][3]["gear"]}
    assert gear["Helmet"]["name"] == "Iron Crown"
    assert "+1 to Level of all Minion Skills" in gear["Helmet"]["mods"]
    assert "Weapon (set 1)" in gear and "Weapon (set 2)" in gear
    assert all("Quality" not in s for i in gear.values() for s in i["stats"])


def test_gems_resolve_support_names(build):
    gems = {g["name"]: g for g in build["variants"][3]["gems"]}
    navira = gems["Navira, the Last Mirage"]
    assert [s["name"] for s in navira["supports"]] == ["Bidding II", "Muster", "Frost Nexus"]


def test_passives(build):
    p = build["variants"][3]["passives"]
    assert p["points"] == 78
    assert "Archon of Undeath" in [n["name"] for n in p["notables"]]
    assert "Barya of Navira" in [n["name"] for n in p["ascendancy"]]


def test_notes_and_overview(build):
    assert any(b["t"] == "title" and b["text"] == "Build Overview" for b in build["overview"])
    assert any("Extremely cheap to build" in b["text"] for b in build["overview"])
    assert build["variants"][3]["notes"]["equipment"]


def test_build_is_json_serialisable(build):
    assert json.loads(json.dumps(build)) == build


def test_not_a_build_page_raises():
    with pytest.raises(mobalytics.BuildError):
        mobalytics.extract_state("<html>nothing here</html>")
    with pytest.raises(mobalytics.BuildError):
        mobalytics.find_document({"poe2State": {"apollo": {"graphqlV2": {"queries": []}}}})


def test_parse_saved_page():
    b = mobalytics.parse_html(FIXTURE.read_text(encoding="utf-8"))
    assert b["slug"] == SLUG and b["url"].endswith(SLUG) and len(b["variants"]) == 4
    assert mobalytics.looks_like_page(FIXTURE.read_text(encoding="utf-8"))
    assert not mobalytics.looks_like_page("https://mobalytics.gg/poe-2/builds/x")


def test_parse_saved_community_build():
    b = mobalytics.parse_html(PROFILE_FIXTURE.read_text(encoding="utf-8"))
    assert b["slug"] == "misoxshiru/infinite-hammer-of-the-gods-spam-titan" and b["url"] == PROFILE_URL
    assert b["author"] == "MisoxShiru" and len(b["variants"]) == 1
    v = b["variants"][0]
    assert v["gear"] and v["gems"] and v["passives"]["points"] > 0


def test_403_points_to_the_saved_page_fallback(monkeypatch):
    import urllib.error

    def refuse(*_a, **_k):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)

    monkeypatch.setattr(mobalytics.urllib.request, "urlopen", refuse)
    with pytest.raises(mobalytics.BuildError, match="Load saved page"):
        mobalytics.fetch_page("https://mobalytics.gg/poe-2/builds/x")


def _mhtml(html: str) -> bytes:
    """A single-file save the way Chrome/Edge write one: the HTML part quoted-printable encoded."""
    from email import charset
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    cs = charset.Charset("utf-8")
    cs.body_encoding = charset.QP
    msg = MIMEMultipart("related", type="text/html")
    msg["From"] = "<Saved by Blink>"
    msg.attach(MIMEText(html, "html", _charset=cs))
    return msg.as_bytes().replace(b"\n", b"\r\n")


@pytest.mark.parametrize("encode", [lambda h: h.encode("utf-8"), lambda h: h.encode("utf-8-sig"),
                                    lambda h: h.encode("utf-16"), _mhtml])
def test_read_saved_page_formats(encode):
    html, problem = mobalytics.read_saved(encode(FIXTURE.read_text(encoding="utf-8")))
    assert problem == ""
    assert mobalytics.parse_html(html)["slug"] == SLUG


def test_read_saved_page_without_build_data_explains_why():
    stripped = "<html><head><title>Plant Oracle</title></head><body><div id=root>gear…</div></body></html>"
    assert mobalytics.read_saved(_mhtml(stripped)) == ("", mobalytics.MHTML_HINT)
    assert mobalytics.read_saved(stripped.encode()) == (stripped, mobalytics.NO_DATA_HINT)


def test_page_source_with_raw_line_breaks_in_strings_still_loads():
    html = FIXTURE.read_text(encoding="utf-8").replace("Iron Crown", "Iron\nCrown")
    assert mobalytics.parse_html(html)["slug"] == SLUG


def test_damaged_build_data_says_where():
    with pytest.raises(mobalytics.BuildError, match="damaged near character"):
        mobalytics.extract_state('<script>window.__PRELOADED_STATE__={"a":[1,2</script>')


def test_parse_state_captured_in_the_browser_window():
    state = mobalytics.extract_state(FIXTURE.read_text(encoding="utf-8"))
    b = mobalytics.parse_state(json.dumps(state), f"https://mobalytics.gg/poe-2/builds/{SLUG}")
    assert b["slug"] == SLUG and len(b["variants"]) == 4
    # an address that isn't a build link (a redirect, say) falls back to the document's own name
    assert mobalytics.parse_state(json.dumps(state), "https://mobalytics.gg/poe-2")["slug"] == SLUG
    with pytest.raises(mobalytics.BuildError):
        mobalytics.parse_state("not json", "")


def test_refusal_is_its_own_error(monkeypatch):
    import urllib.error

    def refuse(*_a, **_k):
        raise urllib.error.HTTPError("u", 429, "Too Many", {}, None)

    monkeypatch.setattr(mobalytics.urllib.request, "urlopen", refuse)
    with pytest.raises(mobalytics.Refused):
        mobalytics.load("https://mobalytics.gg/poe-2/builds/x")


BY_ID_FIXTURE = Path(__file__).parent / "fixtures" / "mobalytics_build_by_id.json"
DOC_ID = "3d81a8e7-b199-42fe-b2d2-dc6a2591b029"
BY_ID_URL = f"https://mobalytics.gg/poe-2/profile/hungryboots-w0irpe/builds/{DOC_ID}"


class _Reply:
    def __init__(self, body: bytes):
        self.body = body

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        return False


def test_build_linked_by_id_comes_from_the_api(monkeypatch):
    # the site doesn't embed builds the author never named; the page asks its API for them by id
    sent = []

    def answer(req, timeout=0):
        sent.append(req)
        return _Reply(BY_ID_FIXTURE.read_bytes())

    monkeypatch.setattr(mobalytics.urllib.request, "urlopen", answer)
    b = mobalytics.load(BY_ID_URL + "?ref=x")
    assert len(sent) == 1 and sent[0].full_url == mobalytics.API_URL and sent[0].get_method() == "POST"
    body = json.loads(sent[0].data)
    assert body["variables"]["input"]["id"] == DOC_ID and "userGeneratedDocumentById" in body["query"]
    assert b["slug"] == f"hungryboots-w0irpe/{DOC_ID}" and b["url"] == BY_ID_URL
    assert b["name"] == "[Lv.80-100] Ward Spellicopter (0.5.5)" and b["author"] == "HungryBoots"
    assert b["ascendancy"] == "Infernalist" and len(b["variants"]) == 2
    v = b["variants"][0]
    assert v["gear"] and v["gems"] and v["passives"]["points"] > 0


def test_unnamed_build_without_a_link_is_named_by_its_id():
    reply = json.loads(BY_ID_FIXTURE.read_text(encoding="utf-8"))
    doc = reply["data"]["game"]["documents"]["userGeneratedDocumentById"]["data"]
    assert mobalytics._identify(doc, "") == (f"hungryboots-w0irpe/{DOC_ID}", BY_ID_URL)


def test_missing_build_by_id_says_so(monkeypatch):
    empty = b'{"data":{"game":{"documents":{"userGeneratedDocumentById":{"error":"NOT_FOUND","data":null}}}}}'
    monkeypatch.setattr(mobalytics.urllib.request, "urlopen", lambda *_a, **_k: _Reply(empty))
    with pytest.raises(mobalytics.BuildError, match="no build at that address"):
        mobalytics.load(BY_ID_URL)


def test_browser_window_only_loads_the_guides_site():
    browser = pytest.importorskip("multitool.tools.builds.browser")
    assert browser.allowed("https", "mobalytics.gg")
    assert browser.allowed("https", "cdn.mobalytics.gg")
    assert browser.allowed("https", "challenges.cloudflare.com")
    assert browser.allowed("data", "")
    assert not browser.allowed("https", "securepubads.g.doubleclick.net")
    assert not browser.allowed("https", "notmobalytics.gg")
    assert not browser.allowed("https", "mobalytics.gg.evil.example")


def test_pretty_slug():
    assert mobalytics._pretty("swift-affliction-ii") == "Swift Affliction II"
    assert mobalytics._pretty("unleash-2") == "Unleash"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_store_roundtrip(build, tmp_path, qapp):
    path = tmp_path / "builds.json"
    s = BuildStore(path)
    s.add(build)
    s.set_variant(build, 2)
    again = BuildStore(path)
    assert again.active()["slug"] == SLUG and again.variant_index(again.active()) == 2
    again.remove(SLUG)
    assert BuildStore(path).builds == [] and BuildStore(path).active_slug == ""


def test_store_fills_missing_fields(tmp_path):
    f = tmp_path / "builds.json"
    f.write_text(json.dumps({"builds": [
        {"slug": "a", "variants": [{"id": "v", "gear": [{"name": "Ring"}], "gems": [{"level": "21"}]}]},
        {"slug": "no-variants"}, "junk", {"variants": [{}]},
    ], "active": 5}), encoding="utf-8")
    s = BuildStore(f)
    assert [b["slug"] for b in s.builds] == ["a"]
    b = s.active()
    assert b["name"] == "" and b["overview"] == []
    v = b["variants"][0]
    assert v["gear"][0]["runes"] == [] and v["gear"][0]["name"] == "Ring"
    assert v["gems"][0]["level"] == "21" and v["gems"][0]["supports"] == []
    assert v["notes"]["tree"] == [] and v["passives"]["points"] == 0


def test_store_keeps_a_parsed_build_unchanged(build, tmp_path):
    from multitool.tools.builds.store import normalize_build
    assert normalize_build(json.loads(json.dumps(build))) == build


# ----- Path of Building codes -----
POB_XML = """<?xml version="1.0" encoding="UTF-8"?>
<PathOfBuilding2>
\t<Build level="92" className="Ranger" ascendClassName="Deadeye" mainSocketGroup="2" targetVersion="0_1"/>
\t<Tree activeSpec="2">
\t\t<Spec title="Act 1" treeVersion="0_1" classId="2" ascendClassId="1" nodes="10,11,12"/>
\t\t<Spec title="Endgame" treeVersion="0_1" classId="2" ascendClassId="1" nodes="10,11,12,13,14">
\t\t\t<Sockets><Socket nodeId="26725" itemId="4"/><Socket nodeId="36634" itemId="0"/></Sockets>
\t\t</Spec>
\t</Tree>
\t<Notes>^7Use ^xFF0000Lightning Arrow^7 to clear.
- cap resistances first
</Notes>
\t<Skills activeSkillSet="2">
\t\t<SkillSet id="1" title="Leveling">
\t\t\t<Skill enabled="true"><Gem nameSpec="Lightning Arrow" level="3" skillId="LightningArrowPlayer" gemId="Metadata/Items/Gem/SkillGemLightningArrow"/></Skill>
\t\t</SkillSet>
\t\t<SkillSet id="2" title="Endgame">
\t\t\t<Skill enabled="true"><Gem nameSpec="Herald of Thunder" level="20" skillId="HeraldOfThunderPlayer" gemId="Metadata/Items/Gem/SkillGemHeraldOfThunder"/></Skill>
\t\t\t<Skill enabled="true">
\t\t\t\t<Gem nameSpec="Lightning Arrow" level="20" skillId="LightningArrowPlayer" gemId="Metadata/Items/Gem/SkillGemLightningArrow"/>
\t\t\t\t<Gem nameSpec="Fork" level="1" skillId="SupportForkPlayer" gemId="Metadata/Items/Gem/SupportGemFork"/>
\t\t\t\t<Gem nameSpec="Pierce" level="1" skillId="SupportPiercePlayer" gemId="Metadata/Items/Gem/SupportGemPierce" enabled="false"/>
\t\t\t</Skill>
\t\t\t<Skill enabled="false"><Gem nameSpec="Disabled Skill" level="1" skillId="X" gemId="Y"/></Skill>
\t\t</SkillSet>
\t</Skills>
\t<Items activeItemSet="1">
\t\t<Item id="1">
Rarity: RARE
Storm Bite
Expert Bombard Crossbow
Unique ID: abc
Item Level: 79
Quality: 20
Sockets: S S
Rune: Iron Rune
LevelReq: 67
Implicits: 1
{tags:attack}Grenade skills fire an additional projectile
{crafted}+120 to Accuracy Rating
{rune}20% increased Physical Damage
\t\t<ModRange range="0.5" id="1"/></Item>
\t\t<Item id="2">
Rarity: UNIQUE
Goldrim
Feathered Tiara
Evasion: 30
Selected Variant: 2
Implicits: 0
{variant:1}+30% to all Elemental Resistances
{variant:2}+40% to all Elemental Resistances
10% increased Rarity of Items found
</Item>
\t\t<Item id="3">
Rarity: MAGIC
Hale Ultimate Life Flask of the Medic
Implicits: 0
Recover 50% more Life
</Item>
\t\t<Item id="4">
Rarity: RARE
Gloom Gaze
Emerald
Implicits: 0
+10% to Lightning Resistance
</Item>
\t\t<ItemSet id="1" title="">
\t\t\t<Slot name="Helmet" itemId="2"/><Slot name="Weapon 1" itemId="1"/><Slot name="Flask 1" itemId="3"/>
\t\t\t<Slot name="Gloves" itemId="0"/>
\t\t</ItemSet>
\t</Items>
</PathOfBuilding2>
"""


def _pob_code(xml: str) -> str:
    import base64
    import zlib
    return base64.urlsafe_b64encode(zlib.compress(xml.encode())).decode()


def test_pob_code_detection():
    from multitool.tools.builds import pob
    assert pob.looks_like_code(_pob_code(POB_XML))
    assert pob.looks_like_code("  " + _pob_code(POB_XML) + "\n")
    for text in ("", "hello", "naviras-fracturing-varashta-league-starter", "https://mobalytics.gg/poe-2/builds/x",
                 "A" * 200, _pob_code("<html>not a build</html>")):
        assert not pob.looks_like_code(text)


def test_pob_code_builds_one_stage_per_set():
    from multitool.tools.builds import pob
    b = pob.parse_code(_pob_code(POB_XML))
    assert b["slug"].startswith("pob-") and b["url"] == "" and b["pob"] == _pob_code(POB_XML)
    assert (b["class"], b["ascendancy"], b["name"]) == ("Ranger", "Deadeye", "Lightning Arrow Deadeye")
    assert [v["title"] for v in b["variants"]] == ["Act 1", "Endgame"]
    assert b["variants"][0]["passives"] == {"points": 3, "notables": [], "ascendancy": [], "jewels": 0}
    assert b["variants"][1]["passives"]["points"] == 5 and b["variants"][1]["passives"]["jewels"] == 1
    # one item set: both stages show it
    assert b["variants"][0]["gear"] == b["variants"][1]["gear"]
    assert b["overview"] == [{"t": "title", "text": "Notes"}, {"t": "p", "text": "Use Lightning Arrow to clear."},
                             {"t": "li", "text": "cap resistances first"}]
    json.dumps(b)


def test_pob_items():
    from multitool.tools.builds import pob
    gear = pob.parse_code(_pob_code(POB_XML))["variants"][0]["gear"]
    assert [(g["slot"], g["label"]) for g in gear] == [("helmet", "Helmet"), ("mainHand", "Weapon"),
                                                        ("flask1", "Flask")]
    helmet, weapon, flask = gear
    assert helmet["name"] == "Goldrim · Feathered Tiara" and helmet["unique"]
    assert helmet["mods"] == ["+40% to all Elemental Resistances", "10% increased Rarity of Items found"]
    assert helmet["stats"] == ["Evasion: 30"]
    assert weapon["name"] == "Storm Bite · Expert Bombard Crossbow" and not weapon["unique"]
    assert weapon["level"] == "67" and weapon["runes"] == ["Iron Rune"]
    assert weapon["mods"] == ["Grenade skills fire an additional projectile", "+120 to Accuracy Rating",
                              "20% increased Physical Damage"]
    assert flask["name"] == "Hale Ultimate Life Flask of the Medic" and flask["mods"] == ["Recover 50% more Life"]


def test_pob_gems():
    from multitool.tools.builds import pob
    b = pob.parse_code(_pob_code(POB_XML))
    assert [g["name"] for g in b["variants"][0]["gems"]] == ["Lightning Arrow"]
    gems = b["variants"][1]["gems"]
    assert [(g["name"], g["level"]) for g in gems] == [("Herald of Thunder", 20), ("Lightning Arrow", 20)]
    assert [s["name"] for s in gems[1]["supports"]] == ["Fork"]


def test_pob_rejects_poe1_and_junk():
    from multitool.tools.builds import pob
    with pytest.raises(mobalytics.BuildError, match="Path of Exile 1"):
        pob.parse_code(_pob_code("<PathOfBuilding><Build/></PathOfBuilding>"))
    with pytest.raises(mobalytics.BuildError, match="isn't a Path of Building code"):
        pob.parse_code("not a code at all")


def test_pob_build_survives_the_store(tmp_path):
    from multitool.tools.builds import pob
    from multitool.tools.builds.store import normalize_build
    b = pob.parse_code(_pob_code(POB_XML))
    assert normalize_build(json.loads(json.dumps(b))) == json.loads(json.dumps(b))


def test_refused_build_linked_by_id_is_not_sent_to_the_browser(monkeypatch):
    import urllib.error

    def refuse(*_a, **_k):
        raise urllib.error.HTTPError("u", 403, "Forbidden", {}, None)

    monkeypatch.setattr(mobalytics.urllib.request, "urlopen", refuse)
    with pytest.raises(mobalytics.BuildError, match="try again") as e:
        mobalytics.load(BY_ID_URL)
    assert not isinstance(e.value, mobalytics.Refused)     # the page fallbacks can't find it


def test_browser_blocks_local_files():
    from multitool.tools.builds import browser
    assert browser.allowed("blob", "") and browser.allowed("about", "")
    assert not browser.allowed("file", "") and not browser.allowed("ftp", "example.com")


def test_pob_slug_follows_the_build_not_the_code_text():
    import base64
    import zlib
    from multitool.tools.builds import pob
    raw = zlib.compress(POB_XML.encode())
    codes = [base64.urlsafe_b64encode(raw).decode(), base64.urlsafe_b64encode(raw).decode().rstrip("="),
             base64.b64encode(raw).decode()]
    assert len({pob.parse_code(c)["slug"] for c in codes}) == 1
    assert pob.parse_code(_pob_code(POB_XML.replace("Act 1", "Act 2")))["slug"] != pob.parse_code(codes[0])["slug"]


def test_pob_unique_rolls_are_resolved():
    from multitool.tools.builds import pob
    text = ("Rarity: UNIQUE\nGoldrim\nFeathered Tiara\nImplicits: 0\n"
            "{range:0.5}+(80-100) to all Attributes\n{range:1}(10-20)% increased Rarity of Items found\n"
            "+(30-40) to maximum Life\n")
    assert pob._item(text)["mods"] == ["+90 to all Attributes", "20% increased Rarity of Items found",
                                       "+35 to maximum Life"]


def test_pob_update_replaces_the_saved_build(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from PySide6.QtGui import QGuiApplication
    from multitool.app import AppContext
    from multitool.core.settings import Settings
    from multitool.tools.builds import pob
    from multitool.tools.builds.tool import BuildsTool
    ctx = AppContext.__new__(AppContext)
    ctx.settings = Settings()
    tool = BuildsTool(ctx)
    tool.pool.start = lambda job: job.run()          # run jobs inline
    tool.signals.done.disconnect()
    tool.signals.done.connect(tool._on_done)
    old = pob.parse_code(_pob_code(POB_XML))
    tool.store.add(old)
    QGuiApplication.clipboard().setText(_pob_code(POB_XML.replace("Act 1", "Leveling")))
    tool.reload_build(old["slug"])
    qapp.processEvents()
    assert [b["slug"] for b in tool.store.builds] == [old["slug"]]
    assert tool.store.builds[0]["variants"][0]["title"] == "Leveling"


def test_failed_icon_is_retried_later(tmp_path, monkeypatch, qapp):
    monkeypatch.setenv("MULTITOOL_HOME", str(tmp_path))
    from multitool.tools.builds import icons
    cache = icons.IconCache()
    started = []
    cache.pool.start = started.append
    url = "https://cdn.mobalytics.gg/x.png"
    cache.get(url)
    cache._on_fetched(url, False)
    assert cache.get(url) is None and len(started) == 1      # not straight away
    cache._failed[url] -= icons.RETRY_AFTER_S + 1
    cache.get(url)
    assert len(started) == 2


def test_store_save_failure_keeps_the_build(tmp_path, build):
    from multitool.tools.builds.store import BuildStore
    store = BuildStore(tmp_path / "missing" / "builds.json")      # folder doesn't exist
    store.add(build)
    assert store.get(build["slug"]) and "Couldn't save" in store.save_error
