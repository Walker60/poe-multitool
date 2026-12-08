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
