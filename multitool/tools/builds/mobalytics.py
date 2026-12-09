"""Read a PoE2 build guide from mobalytics.gg.

A build page is server-rendered with its whole guide embedded as JSON in
`window.__PRELOADED_STATE__` (a react-query dump), so no API is needed: fetch the page,
cut that object out, find the user-generated document and flatten it into a plain,
JSON-serialisable dict (see `parse_document`) that the overlay can render offline.
The exception is a community build linked by its id (the author never named it): the site
doesn't embed those, so they come from the site's GraphQL API instead (`fetch_by_id`).

Everything here blocks on the network, so callers run `load` on a worker thread.
"""
from __future__ import annotations

import email
import email.policy
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SITE = "https://mobalytics.gg"
# A plain browser-like agent: the site serves the full server-rendered page to it.
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MultiTool/0.1"
# Featured guides live at /poe-2/builds/<slug>, community builds at /poe-2/profile/<user>/builds/<slug>.
_URL_RE = re.compile(r"^(?:https?://)?(?:www\.)?mobalytics\.gg/poe-2/"
                     r"(?:profile/([A-Za-z0-9._~%-]+)/)?builds/([A-Za-z0-9._~%-]+)", re.I)
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._~%-]*$")
# A community build the author never named is linked by its document id instead of a slug.
_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
API_URL = f"{SITE}/api/poe-2/v1/graphql/query"
_BY_ID_QUERY = Path(__file__).resolve().parents[2] / "data" / "mobalytics_document_by_id.graphql"

# Display order + labels for the gear slots (keys are Mobalytics' own).
SLOTS = [("helmet", "Helmet"), ("body", "Body armour"), ("gloves", "Gloves"), ("boots", "Boots"),
         ("mainHand", "Weapon"), ("offHand", "Off-hand"), ("amulet", "Amulet"),
         ("leftRing", "Ring"), ("rightRing", "Ring"), ("extraRing", "Ring"), ("belt", "Belt"),
         ("flask1", "Flask"), ("flask2", "Flask"), ("charm1", "Charm"), ("charm2", "Charm"),
         ("charm3", "Charm")]
SKIP_STATS = {"Quality", "Item Level"}


class BuildError(Exception):
    pass


class Refused(BuildError):
    """The site declined a direct download (403/429); the page has to be opened in a browser."""

    def __init__(self, message: str, code: int = 0):
        super().__init__(message)
        self.code = code


def parse_link(text: str, allow_bare: bool = True) -> tuple[str, str] | None:
    """A build link -> (key, canonical url), or None.

    The key names the build in the saved list: '<slug>' for a featured guide, '<user>/<slug>'
    for a community build. With allow_bare, a lone '<slug>' counts as a featured guide."""
    text = (text or "").strip().split("#")[0].split("?")[0].rstrip("/")
    m = _URL_RE.match(text)
    if m:
        user, slug = (urllib.parse.unquote(g) if g else g for g in m.groups())
        return (f"{user}/{slug}", profile_url(user, slug)) if user else (slug, build_url(slug))
    if allow_bare and _SLUG_RE.match(text) and "." not in text:
        return text, build_url(text)
    return None


def build_url(slug: str) -> str:
    return f"{SITE}/poe-2/builds/{urllib.parse.quote(slug)}"


def profile_url(user: str, slug: str) -> str:
    return f"{SITE}/poe-2/profile/{urllib.parse.quote(user)}/builds/{urllib.parse.quote(slug)}"


# ----- fetching -----
def fetch_page(url: str, timeout: int = 25) -> str:
    return _download(urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"}),
                     timeout)


def fetch_by_id(doc_id: str, timeout: int = 25) -> dict:
    """A community build whose link ends in its id (the author never named it), from the site's API.

    The site doesn't embed those builds in the page; its page script asks the API for them with
    the same query, so this does too."""
    body = json.dumps({"query": _BY_ID_QUERY.read_text(encoding="utf-8"),
                       "operationName": "Poe2UgNormalDocumentByIdQuery",
                       "variables": {"input": {"id": doc_id, "widgetsOverride": []}}}).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST",
                                 headers={"User-Agent": USER_AGENT, "Content-Type": "application/json",
                                          "Accept": "application/json"})
    try:
        reply = json.loads(_download(req, timeout))
        found = reply["data"]["game"]["documents"]["userGeneratedDocumentById"]
    except (ValueError, KeyError, TypeError):
        raise BuildError("Mobalytics sent back something unexpected for that build (did the site change?).")
    doc = (found or {}).get("data")
    if not isinstance(doc, dict) or not doc.get("content"):
        raise BuildError("Mobalytics has no build at that address (it may have been deleted or made private).")
    return doc


def _download(req: urllib.request.Request, timeout: int) -> str:
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise BuildError("Mobalytics has no build at that address.")
        if e.code in (403, 429):
            raise Refused(f"Mobalytics refused the download ({e.code}). Open the guide in your browser, "
                             "save the page (Ctrl+S) as “Webpage, HTML only” and use “Load saved page…”.",
                          e.code)
        raise BuildError(f"Mobalytics returned an error ({e.code}).")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise BuildError(f"Can't reach Mobalytics ({getattr(e, 'reason', e)}).")


def extract_state(html: str) -> dict:
    m = re.search(r"__PRELOADED_STATE__\s*=\s*", html)
    if not m:
        raise BuildError("That page doesn't contain build data (did the site layout change?).")
    text = html[m.end():]
    state, problem = None, ""
    # strict=False also accepts raw line breaks/tabs inside strings, which copying a page's
    # source out of a browser (or re-saving it in an editor) can introduce
    for strict in (True, False):
        try:
            state, _ = json.JSONDecoder(strict=strict).raw_decode(text)
            break
        except ValueError as e:
            problem = f" (the data is damaged near character {m.end() + getattr(e, 'pos', 0):,}: {e.msg})" \
                if hasattr(e, "msg") else ""
    if not isinstance(state, dict):
        raise BuildError("Couldn't read the build data on that page" + problem +
                         ". Copy the whole page source again, or save the page as “Webpage, HTML only”.")
    return state


def find_document(state: dict) -> dict:
    """The user-generated document inside the react-query dump."""
    try:
        queries = state["poe2State"]["apollo"]["graphqlV2"]["queries"]
    except (KeyError, TypeError):
        raise BuildError("The page has no build data (it may not be a build guide).")
    for q in queries if isinstance(queries, list) else []:
        data = ((q or {}).get("state") or {}).get("data")
        for entry in data if isinstance(data, list) else [data]:
            try:
                docs = entry["game"]["documents"]
            except (KeyError, TypeError):
                continue
            # featured guides: ...BySlug; community (profile) builds: ...BySlugifiedName
            for key in ("userGeneratedDocumentBySlug", "userGeneratedDocumentBySlugifiedName"):
                doc = ((docs or {}).get(key) or {}).get("data")
                if isinstance(doc, dict) and doc.get("content"):
                    return doc
    raise BuildError("That page isn't a build guide.")


def parse_html(html: str) -> dict:
    """Parse a build page that was saved from a browser (or its copied page source)."""
    doc = find_document(extract_state(html))
    m = re.search(r'<link[^>]*rel="canonical"[^>]*>', html)
    href = re.search(r'href="([^"]+)"', m.group(0)) if m else None
    return parse_document(doc, *_identify(doc, href.group(1) if href else ""))


def parse_state(state_json: str, url: str) -> dict:
    """Parse the page state captured from a page opened in the built-in browser window.

    `url` is the address the page was opened at (or its canonical link)."""
    try:
        state = json.loads(state_json)
    except ValueError:
        raise BuildError("Couldn't read the build data on that page.")
    doc = find_document(state if isinstance(state, dict) else {})
    return parse_document(doc, *_identify(doc, url))


def _identify(doc: dict, url: str) -> tuple[str, str]:
    """(key, url) of a document: from the page's link if it names a build, else from the document."""
    ref = parse_link(url, allow_bare=False) if url else None
    if ref is None:
        featured = ((doc.get("featured") or {}).get("slug") or "").strip()
        user = (((doc.get("author") or {}).get("user") or {}).get("username") or "").strip()
        named = (doc.get("slugifiedName") or doc.get("id") or "").strip()     # unnamed builds go by id
        if featured:
            ref = (featured, build_url(featured))
        elif user and named:
            ref = (f"{user}/{named}", profile_url(user, named))
        else:
            raise BuildError("Couldn't tell which build that page is.")
    return ref


MHTML_HINT = ("That page was saved as a single file (.mhtml), which leaves out the build data. Save it "
              "again and pick “Webpage, HTML only” as the file type.")
NO_DATA_HINT = ("That saved page has no build data. Save the guide again with “Webpage, HTML only” as the "
                "file type, or copy its page source (Ctrl+U, select all, copy) and load it from the clipboard.")


def is_mhtml(data: bytes) -> bool:
    """A MIME document (headers first, in any order) of type multipart/related."""
    head = data[:4096].lstrip().lower()
    return re.match(rb"[a-z][a-z0-9-]*:", head) is not None and b"multipart/related" in head


def read_saved(data: bytes) -> tuple[str, str]:
    """Bytes of a page saved from a browser -> (html, error hint if it can't hold a build).

    Handles plain .html saves (any of the encodings browsers write) and single-file .mhtml/.mht
    saves, whose HTML part is decoded from its MIME transfer encoding."""
    if is_mhtml(data):
        msg = email.message_from_bytes(data, policy=email.policy.default)
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                raw = part.get_payload(decode=True) or b""
                html = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
                if looks_like_page(html):
                    return html, ""
        return "", MHTML_HINT
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):     # UTF-16 byte-order marks
        html = data.decode("utf-16", errors="replace")
    else:
        html = data.decode("utf-8-sig", errors="replace")
    return html, "" if looks_like_page(html) else NO_DATA_HINT


def looks_like_page(text: str) -> bool:
    return "__PRELOADED_STATE__" in (text or "")


def load(text: str) -> dict:
    """Fetch and parse the build named by a Mobalytics URL (or slug)."""
    ref = parse_link(text)
    if not ref:
        raise BuildError("That doesn't look like a Mobalytics PoE2 build link "
                         "(mobalytics.gg/poe-2/builds/…).")
    key, url = ref
    user, _, slug = key.rpartition("/")
    if user and _ID_RE.match(slug):
        try:
            doc = fetch_by_id(slug)
        except Refused as e:
            # The page never embeds these builds, so the browser window and saved-page fallbacks
            # can't find it either: only trying again later helps.
            raise BuildError(f"Mobalytics refused the download ({e.code}). "
                             "This build is linked by an id, so it can only be read straight from the "
                             "site: try again in a few minutes.") from e
        return parse_document(doc, key, url)
    return parse_document(find_document(extract_state(fetch_page(url))), key, url)


# ----- parsing -----
def _names(doc) -> dict[str, str]:
    """slug -> display name, gathered from every place the page spells one out."""
    names: dict[str, str] = {}

    def scan(o):
        if isinstance(o, dict):
            if o.get("type") == "static-data-widget":
                s, n = o.get("id"), o.get("label")
            else:
                s, n = o.get("gemSlug"), o.get("name")
            if isinstance(s, str) and isinstance(n, str) and n:
                names.setdefault(s, n)
            for v in o.values():
                scan(v)
        elif isinstance(o, list):
            for v in o:
                scan(v)

    scan(doc)
    return names


def _pretty(slug: str) -> str:
    words = re.sub(r"-\d+$", "", slug).split("-")
    return " ".join(w.upper() if re.fullmatch(r"i{1,3}|iv|v|vi{0,3}|ix|x", w) else w.capitalize()
                    for w in words)


def richtext(node) -> list[dict]:
    """Lexical editor JSON -> [{'t': 'h'|'p'|'li', 'text': str}] (one entry per block)."""
    root = (node or {}).get("value") if isinstance(node, dict) and "value" in node else node
    root = (root or {}).get("root") if isinstance(root, dict) else None
    out: list[dict] = []

    def inline(n) -> str:
        if not isinstance(n, dict):
            return ""
        t = n.get("type")
        if t == "text":
            return n.get("text", "")
        if t == "linebreak":
            return "\n"
        if t == "static-data-widget":
            return n.get("label", "")
        return "".join(inline(c) for c in n.get("children", []) or [])

    def block(n):
        t = n.get("type")
        if t == "list":
            for item in n.get("children", []) or []:
                block(item)
        elif t == "listitem":
            text = inline(n).strip()
            if text:
                out.append({"t": "li", "text": text})
        elif t in ("heading", "paragraph", "quote"):
            text = inline(n).strip()
            if text:
                out.append({"t": "h" if t == "heading" else "p", "text": text})
        else:
            for c in n.get("children", []) or []:
                block(c)

    for child in (root or {}).get("children", []) or []:
        block(child)
    return out


def _item(slot: str, label: str, ci: dict, runes: list) -> dict:
    mods = [d.get("description", "") for d in ci.get("explicitDescriptions") or [] if d.get("description")]
    stats = [f"{s['name']}: {s['value']}" for s in ci.get("stats") or []
             if s.get("name") not in SKIP_STATS and s.get("value") not in (None, "")]
    req = next((r["value"] for r in ci.get("requirements") or [] if r.get("name") == "Level"), "")
    return {"slot": slot, "label": label, "name": ci.get("name") or "", "unique": bool(ci.get("isUnique")),
            "icon": ci.get("iconURL") or "", "mods": mods, "stats": stats,
            "level": str(req or ""),
            "runes": [str(r.get("name") or "") if isinstance(r, dict) else str(r) for r in runes or []]}


def _equipment(eq: dict) -> list[dict]:
    items: list[dict] = []
    for key, label in SLOTS:
        slot = (eq or {}).get(key)
        if not isinstance(slot, dict):
            continue
        if "commonItem" in slot:
            sets = [(label, slot)]
        else:   # weapons: two weapon sets
            sets = [(f"{label} (set {n})", slot.get(f"set{n}") or {}) for n in (1, 2)]
        for lab, s in sets:
            ci = s.get("commonItem")
            if not ci or not ci.get("name"):
                continue
            items.append(_item(key, lab, ci, s.get("runes")))
    return items


def _gems(sg: dict, names: dict[str, str]) -> list[dict]:
    out = []
    for g in (sg or {}).get("gems") or []:
        a = g.get("activeSkill") or {}
        if not a.get("name"):
            continue
        sups = [{"name": names.get(s.get("gemSlug", ""), _pretty(s.get("gemSlug", ""))),
                 "icon": s.get("iconURL") or ""} for s in g.get("subSkills") or []]
        out.append({"name": a["name"], "level": a.get("level") or 0, "icon": a.get("gemIconURL") or "",
                    "supports": sups, "weapon_set": g.get("weaponSet") or g.get("grantedByWeaponSet")})
    return out


def _nodes(tree: dict | None) -> list[dict]:
    return [{"name": n.get("name") or "", "kind": (n.get("type") or "").lower(), "icon": n.get("iconURL") or ""}
            for n in (tree or {}).get("priorityList") or [] if n.get("name")]


def _passives(pt: dict) -> dict:
    main = (pt or {}).get("mainTree") or {}
    return {"points": len(main.get("selectedSlugs") or []), "notables": _nodes(main),
            "ascendancy": _nodes((pt or {}).get("ascendancyTree")),
            "jewels": len((pt or {}).get("jewels") or [])}


def _overview(widgets: dict) -> list[dict]:
    """The author's overview, strengths and weaknesses, as titled rich-text blocks."""
    overview: list[dict] = []

    def add(title: str, blocks: list[dict]):
        if blocks:
            overview.append({"t": "title", "text": title})
            overview.extend(blocks)

    for w in widgets.values():
        d = w.get("data") or {}
        kind = w.get("__typename", "")
        if kind.endswith("RichTextSimplifiedV2"):
            add(d.get("title") or "", richtext(d.get("simplifiedContent")))
        elif kind.endswith("StrengthsAndWeaknessesV1"):
            for key, title in (("strengths", "Strengths"), ("weaknesses", "Weaknesses")):
                add(title, richtext(d.get(key)))
    return overview


_NOTE_WIDGETS = (("EquipmentV1", "equipment", "descriptionPoeEquipment"),
                 ("SkillGemsV1", "gems", "descriptionPoeSkillGems"),
                 ("PassiveTreeV1", "tree", "descriptionPoe2PassiveTree"))


def _variant_notes(var: dict, widgets: dict) -> dict:
    notes = {"equipment": [], "gems": [], "tree": []}
    for cid in var.get("childrenIds") or []:
        w = widgets.get(cid) or {}
        d, kind = w.get("data") or {}, w.get("__typename", "")
        for suffix, key, field in _NOTE_WIDGETS:
            if kind.endswith(suffix):
                notes[key] = richtext(d.get(field))
                break
    return notes


def _variants(widgets: dict, by_id: dict, names: dict) -> list[dict]:
    variants = []
    cv = next((w for w in widgets.values() if w.get("__typename", "").endswith("ContentVariantsV1")), None)
    for var in ((cv or {}).get("data") or {}).get("childrenVariants") or []:
        built = by_id.get(var.get("id")) or {}
        variants.append({"id": var.get("id") or "", "title": var.get("title") or "Build",
                         "description": richtext(var.get("description")),
                         "gear": _equipment(built.get("equipment") or {}),
                         "gems": _gems(built.get("skillGems") or {}, names),
                         "passives": _passives(built.get("passiveTree") or {}),
                         "notes": _variant_notes(var, widgets)})
    return variants


def parse_document(doc: dict, slug: str, url: str) -> dict:
    names = _names(doc)
    widgets = {w["id"]: w for w in doc.get("content") or [] if isinstance(w, dict) and "id" in w}
    data = doc.get("data") or {}
    tags: dict[str, list[str]] = {}
    for t in (doc.get("tags") or {}).get("data") or []:
        tags.setdefault(t.get("groupSlug", ""), []).append(t.get("name", ""))
    by_id = {v.get("id"): v for v in (data.get("buildVariants") or {}).get("values") or []}

    overview = _overview(widgets)
    variants = _variants(widgets, by_id, names)
    if not variants:
        raise BuildError("This guide has no build variants to show.")

    author = doc.get("author") or {}
    return {"slug": slug, "url": url,
            "name": data.get("name") or slug.rsplit("/", 1)[-1].replace("-", " ").title(),
            "author": author.get("name") or "", "class": (tags.get("class") or [""])[0],
            "ascendancy": (tags.get("ascendancy") or [""])[0],
            "tags": [n for g in ("build-type", "patch") for n in tags.get(g, [])],
            "updated": doc.get("updatedAt") or "", "fetched": int(time.time()),
            "overview": overview, "variants": variants, "pob": data.get("pobCode") or ""}
