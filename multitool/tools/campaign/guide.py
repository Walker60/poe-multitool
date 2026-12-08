"""Guide data model and loading."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from multitool.core import paths

BUNDLED_DIR = Path(__file__).resolve().parents[2] / "data"


@dataclass
class Item:
    kind: str            # "step" | "note"
    html: str
    id: str = ""         # steps only
    optional: bool = False
    note: str = ""       # notes only: cue | tip | change | warning | league


@dataclass
class Section:
    index: int
    id: str
    act: int
    act_name: str
    title: str
    zone: str
    tags: list[str]
    level_min: int | None
    level_max: int | None
    aliases: list[str]
    items: list[Item] = field(default_factory=list)
    guide_level_inherited: bool = False

    @property
    def steps(self) -> list[Item]:
        return [i for i in self.items if i.kind == "step"]

    def match_names(self) -> set[str]:
        return {normalize(self.zone), *(normalize(a) for a in self.aliases)}


@dataclass
class Guide:
    game: str
    source: str
    sections: list[Section]

    def acts(self) -> list[tuple[int, str]]:
        seen: dict[int, str] = {}
        for s in self.sections:
            seen.setdefault(s.act, s.act_name)
        return list(seen.items())


def normalize(name: str) -> str:
    name = name.lower().replace("’", "'")
    name = re.sub(r"^the\s+", "", name)
    return re.sub(r"[^a-z0-9']+", " ", name).strip()


def from_dict(data: dict) -> Guide:
    sections: list[Section] = []
    last_min = last_max = None
    for i, s in enumerate(data["sections"]):
        lmin, lmax = s.get("level_min"), s.get("level_max")
        inherited = False
        if lmin is None and last_max is not None:
            # Town revisits etc. have no level in the guide: use the previous zone's.
            lmin, lmax, inherited = last_min, last_max, True
        elif lmin is not None:
            last_min, last_max = lmin, lmax
        sections.append(Section(
            index=i, id=s["id"], act=s["act"], act_name=s.get("act_name", f"Act {s['act']}"),
            title=s["title"], zone=s["zone"], tags=s.get("tags", []),
            level_min=lmin, level_max=lmax, aliases=s.get("aliases", []),
            items=[Item(kind=it["kind"], html=it["html"], id=it.get("id", ""),
                        optional=it.get("optional", False), note=it.get("note", ""))
                   for it in s["items"]],
            guide_level_inherited=inherited,
        ))
    return Guide(game=data.get("game", ""), source=data.get("source", ""), sections=sections)


def user_guide_path(game: str) -> Path:
    return paths.app_data_dir() / "guides" / f"{game}_campaign.json"


def bundled_guide_path(game: str) -> Path:
    return BUNDLED_DIR / f"{game}_campaign.json"


def load(game: str) -> Guide | None:
    """User-updated copy wins over the bundled one; None if the game has no guide."""
    for p in (user_guide_path(game), bundled_guide_path(game)):
        if p.exists():
            try:
                g = from_dict(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue                  # unreadable or malformed: try the next copy
            if g.sections:                # an empty guide is unusable: fall back to the next copy
                return g
    return None


def save_user_guide(game: str, data: dict) -> Path:
    p = user_guide_path(game)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return p
