"""Scrape the domistae PoE2 leveling guide into the app's guide JSON format.

Each act page is static HTML: inside <main class="main"> the content is a flat
sequence of `.zone-header`, `.step` and `.note` elements. A zone header starts a
new Section; steps and notes that follow belong to it until the next header.
"""
from __future__ import annotations

import re
import urllib.request
from typing import Callable, Iterable

from bs4 import BeautifulSoup, NavigableString, Tag

BASE_URL = "https://domistae.github.io/poe2-leveling/"
PAGES: list[tuple[int, str]] = [
    (1, "poe2_act1_guide.html"),
    (2, "poe2_act2_guide.html"),
    (3, "poe2_act3_guide.html"),
    (4, "poe2_act4_guide.html"),
    (5, "poe2_interludes_guide.html"),  # act 5 == interludes
]
ACT_NAMES = {1: "Act I", 2: "Act II", 3: "Act III", 4: "Act IV", 5: "Interludes"}

# Inline span classes we keep (others are unwrapped to plain text).
KEEP_CLASSES = {"npc", "boss", "loc", "item", "skip", "reward-tag", "perm", "optional",
                "choice", "gem", "craft", "asc", "label", "cue-title", "wp"}
KEEP_TAGS = {"strong", "em", "b", "i", "span"}
NOTE_KINDS = ("cue", "tip", "change", "warning", "league")

_LVL_RE = re.compile(r"(\d+)\s*(?:[–\-]\s*(\d+)|(\+))?")
_HEADER_SUFFIXES = re.compile(
    r"\s*(\(return\)|\(end of act\)|—\s*hideout|⚠)\s*$", re.IGNORECASE)


class ScrapeError(Exception):
    pass


def fetch(url: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "PoE-MultiTool/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8")


def _clean_inline(node: Tag) -> str:
    """Return sanitized inner HTML: only whitelisted tags/classes, no attributes
    except a filtered class list."""
    out: list[str] = []
    for child in node.children:
        if isinstance(child, NavigableString):
            if child.__class__.__name__ == "Comment":
                continue
            out.append(_escape(str(child)))
        elif isinstance(child, Tag):
            if child.name in ("svg", "button", "script", "style"):
                continue
            inner = _clean_inline(child)
            if child.name not in KEEP_TAGS:
                out.append(inner)
                continue
            classes = [c for c in child.get("class", []) if c in KEEP_CLASSES]
            if child.name == "span" and not classes:
                out.append(inner)
                continue
            cls = f' class="{" ".join(classes)}"' if classes else ""
            out.append(f"<{child.name}{cls}>{inner}</{child.name}>")
    return "".join(out)


def _escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _norm_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _parse_header(header: Tag) -> dict:
    lvl_min = lvl_max = None
    tags: list[str] = []
    title_parts: list[str] = []
    for child in header.children:
        if isinstance(child, NavigableString):
            title_parts.append(str(child))
        elif isinstance(child, Tag):
            classes = child.get("class", [])
            if "lvl" in classes:
                m = _LVL_RE.search(child.get_text())
                if m:
                    lvl_min = int(m.group(1))
                    lvl_max = int(m.group(2)) if m.group(2) else lvl_min
            elif child.name == "span":
                tags.extend(t for t in child.get_text().split() if t)
            # buttons (cue toggles) etc. are ignored
    title = _norm_space("".join(title_parts))
    zone = _HEADER_SUFFIXES.sub("", title).strip()
    return {"title": title, "zone": zone, "tags": tags,
            "level_min": lvl_min, "level_max": lvl_max}


def parse_page(html: str, act: int) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    body = soup.body
    key = (body.get("data-progress-key") if body else None) or f"act{act}"
    main = soup.select_one("main.main") or soup
    sections: list[dict] = []
    current: dict | None = None

    for el in main.find_all("div"):
        classes = el.get("class", [])
        if "zone-header" in classes:
            info = _parse_header(el)
            sid = el.get("id") or f"z{len(sections)}"
            current = {"id": f"{key}/{len(sections):02d}-{sid}", "act": act,
                       "act_name": ACT_NAMES[act], **info, "aliases": [], "items": []}
            sections.append(current)
        elif current is None:
            continue
        elif "step" in classes and el.get("data-step"):
            content = el.select_one(".step-content")
            if content is None:
                continue
            optional = content.select_one(".skip") is not None
            current["items"].append({
                "kind": "step",
                "id": f"{key}#{el['data-step']}",
                "html": _norm_space(_clean_inline(content)),
                "optional": optional,
            })
            if act == 5:
                current["aliases"].extend(
                    _norm_space(s.get_text()) for s in content.select("span.loc"))
        elif "note" in classes:
            kind = next((k for k in NOTE_KINDS if k in classes), "tip")
            current["items"].append({
                "kind": "note", "note": kind,
                "html": _norm_space(_clean_inline(el)),
            })

    for s in sections:
        aliases = list(s["aliases"])
        # Interlude headers: "Interlude 5.1 — Ogham, The Refuge"
        if "—" in s["title"] and s["act"] == 5:
            aliases.extend(p.strip() for p in s["title"].split("—", 1)[1].split(","))
        seen: set[str] = set()
        # Real zone names are capitalised; drops generic words like "waypoint".
        s["aliases"] = [a for a in aliases
                        if a and a[0].isupper() and a.lower() != s["zone"].lower()
                        and not (a.lower() in seen or seen.add(a.lower()))]
    return sections


def validate(guide: dict) -> None:
    sections = guide.get("sections", [])
    acts = {s["act"] for s in sections}
    missing = {a for a, _ in PAGES} - acts
    if missing:
        raise ScrapeError(f"Guide is missing acts: {sorted(missing)}")
    if len(sections) < 80:
        raise ScrapeError(f"Only {len(sections)} zones found; the site layout may have changed.")
    empty = [s["title"] for s in sections if not s["items"]]
    if empty:
        raise ScrapeError(f"Zones with no steps: {', '.join(empty[:5])}")


def build_guide(get: Callable[[str], str] = fetch,
                pages: Iterable[tuple[int, str]] = PAGES,
                base_url: str = BASE_URL) -> dict:
    sections: list[dict] = []
    for act, page in pages:
        sections.extend(parse_page(get(base_url + page), act))
    guide = {"game": "poe2", "source": base_url, "version": 1, "sections": sections}
    validate(guide)
    return guide
