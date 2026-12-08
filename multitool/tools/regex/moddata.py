"""Waystone, tablet and relic modifier lists used by the regex builders.

The lists come from the data poe2.re publishes (https://data.poe.re). A snapshot is bundled
in multitool/data/regex/; "Update mod data" in Settings downloads the current one into the
app data folder, which then takes precedence.
"""
from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

from multitool.core import paths

DATA_BASE = "https://data.poe.re"
KINDS = {"waystone": "waystone/Generated.Waystone.ENGLISH.min.json",
         "tablet": "tablet/Generated.Tablet.ENGLISH.min.json",
         "relic": "relic/Generated.Relic.ENGLISH.min.json"}
BUNDLED_DIR = Path(__file__).resolve().parents[2] / "data" / "regex"


def user_dir() -> Path:
    p = paths.app_data_dir() / "regex_data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def parse_token(tok: dict) -> dict:
    """Turn a raw token into {id, name, regex, ranges}: '(15-30)' -> '##', '5' -> '#'."""
    ranges: list[list[float]] = []
    lines = []
    for line in tok["rawText"].split("\n"):
        def _rng(m):
            ranges.append([int(m.group(1)), int(m.group(2))])
            return "##"
        line = re.sub(r"\(([+-]?\d+)-([+-]?\d+)\)", _rng, line)
        line = re.sub(r"(?<![A-Za-z0-9])\+?(\d+)(?![A-Za-z0-9])", "#", line)
        line = re.sub(r"\[([^\]]+)\]", r"\1", line)
        lines.append(line)
    return {"id": tok["id"], "name": "|".join(lines), "regex": tok["regex"], "ranges": ranges}


def process(kind: str, raw) -> list[dict]:
    if kind == "relic":
        mods = [{"id": m["id"], "name": m["name"], "regex": m["regex"], "ranges": m["ranges"],
                 "affix": m["affix"]} for m in raw]
    else:
        mods = []
        for tok in raw["tokens"]:
            m = parse_token(tok)
            opts = tok.get("options") or {}
            m["tags"] = opts.get("tags", [])
            mods.append(m)
    if not mods:
        raise ValueError(f"no {kind} modifiers in download")
    for m in mods:
        if not isinstance(m["regex"], str) or not m["regex"]:
            raise ValueError(f"bad {kind} modifier: {m!r}")
    return sorted(mods, key=lambda m: m["name"].lower())


def _fetch_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "MultiTool"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def download(fetch=_fetch_json) -> dict:
    """Download and process every list. Raises on any failure, so nothing is half-updated."""
    cur = fetch(f"{DATA_BASE}/current.json")["current"]["poe2"]
    base = f"{DATA_BASE}/generated/poe2/{cur['patch']}"
    out = {"patch": cur["patch"]}
    for kind, path in KINDS.items():
        out[kind] = process(kind, fetch(f"{base}/{path}?v={cur['commit']}"))
    return out


def save(data: dict, folder: Path | None = None) -> None:
    """Write every list; temp files first, so a failed write leaves the old set in place."""
    folder = folder or user_dir()
    folder.mkdir(parents=True, exist_ok=True)
    tmps = {}
    try:
        for kind in KINDS:
            tmp = folder / f"{kind}.json.tmp"
            tmp.write_text(json.dumps({"patch": data["patch"], "mods": data[kind]}, indent=1),
                           encoding="utf-8")
            tmps[kind] = tmp
        for kind, tmp in tmps.items():
            tmp.replace(folder / f"{kind}.json")
    finally:
        for tmp in tmps.values():
            tmp.unlink(missing_ok=True)


def _read_list(path: Path) -> dict | None:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or not isinstance(d.get("mods"), list):
        return None
    return d


class ModData:
    def __init__(self):
        self.lists: dict[str, list[dict]] = {}
        self.patch = ""
        self.source = ""
        self.reload()

    def reload(self) -> None:
        user = user_dir()
        use_user = all((user / f"{k}.json").exists() for k in KINDS)
        folder = user if use_user else BUNDLED_DIR
        self.source = "downloaded" if use_user else "bundled"
        for kind in KINDS:
            # A damaged downloaded list falls back to the bundled one rather than to nothing.
            d = (_read_list(folder / f"{kind}.json") or _read_list(BUNDLED_DIR / f"{kind}.json")
                 or {"patch": "", "mods": []})
            self.lists[kind] = d["mods"]
            self.patch = d.get("patch", "")

    def mods(self, kind: str) -> list[dict]:
        return self.lists.get(kind, [])
