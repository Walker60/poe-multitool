"""Recognise Ritual reward items by their picture.

Every picture is reduced to a small normalised signature (SIZE×SIZE, grey + edges), so a crop from a
4K screen matches one learned at 1080p. Known pictures come from several places:
  * omen icons from poe.ninja (their transparent art is laid on the slot's background first),
  * unique pictures from poe.ninja, laid on the slot's background with the unique slot's corner
    ornaments drawn on, as the Ritual window shows them. Being drawn rather than seen, they only
    match an ornamented item of the same size in cells, and need a clearer win (NINJA_UNIQUE_*),
    Pictures from poe.ninja are drawn on the slot colour the item has (navy, or red for an item the
    character can't use) and compared both as they are and greyed out, as the window shows items
    you can't afford.
  * pictures learned in game: an unknown slot is hovered and copied once (see tool.py), and its
    picture is stored under the copied name in %APPDATA%\\MultiTool\\rewards_icons\\, and
  * pictures shipped with the app in multitool/data/rewards/icons/ (same layout: index.json plus
    PNGs), so a new install already knows them. scripts/rewards_export_icons.py copies the uniques
    a developer's client has learned into that folder, to be committed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from typing import Callable
from pathlib import Path

import numpy as np

from multitool.core import capture, jsonfile, paths

SIZE = 40
MATCH = 0.82            # minimum similarity for a match
MARGIN = 0.03           # the best match must beat a different item by this much
SHIFT = 2               # crops may be off by a few pixels: compare at small offsets
# poe.ninja unique pictures: on the reference screenshots right answers score 0.74-0.96 with the
# next item 0.3+ behind; wrong ones (a unique poe.ninja doesn't list) score under 0.6.
NINJA_UNIQUE_MATCH = 0.70
NINJA_UNIQUE_MARGIN = 0.15
PX_PER_CELL = 47        # poe.ninja / web.poecdn.com pictures: pixels per inventory cell
# A Ritual item's slot background, measured: navy, or red when the character can't use the item.
SLOTS = {"navy": np.array([8, 9, 53], np.float32), "red": np.array([74, 10, 9], np.float32)}
SLOT_NEAR = 20          # a pixel this close (per channel) to a slot colour shows the background
BUNDLED = Path(__file__).resolve().parents[2] / "data" / "rewards" / "icons"


@dataclass
class Known:
    name: str
    kind: str           # "exchange" / "unique"
    base: str
    sig: np.ndarray
    source: str         # "learned" / "bundled" / "ninja" / "ninja-unique"
    cells: tuple[int, int] | None = None    # ninja-unique: the item's size in cells
    # poe.ninja pictures: draws the slot for (slot colour name, greyed out); sig is ("navy", False)
    draw: Callable[[str, bool], np.ndarray] | None = None
    variants: dict = field(default_factory=dict)

    def variant(self, slot: str, greyed: bool) -> np.ndarray:
        if self.draw is None:
            return self.sig
        key = (slot, greyed)
        if key not in self.variants:
            self.variants[key] = signature(self.draw(slot, greyed))
        return self.variants[key]


def slot_colour(img: np.ndarray) -> str:
    """Which slot background an item crop shows: "navy" or "red" (navy when unsure)."""
    px = img.reshape(-1, img.shape[2])[:, :3].astype(np.float32)
    near = {k: int((np.abs(px - c).max(axis=1) < SLOT_NEAR).sum()) for k, c in SLOTS.items()}
    return "red" if near["red"] > near["navy"] else "navy"


def signature(img: np.ndarray, background: np.ndarray | None = None) -> np.ndarray:
    """Normalised picture of an item. `img` is RGB, or RGBA (laid over `background` RGB)."""
    a = img.astype(np.float32)
    if a.shape[2] == 4:
        alpha = a[:, :, 3:4] / 255.0
        bg = np.broadcast_to(background if background is not None else np.zeros(3), a[:, :, :3].shape)
        a = a[:, :, :3] * alpha + bg * (1 - alpha)
    small = capture.resize(np.clip(a, 0, 255).astype(np.uint8), SIZE + 2 * SHIFT, SIZE + 2 * SHIFT)
    s = small.astype(np.float32)
    grey = s.mean(axis=2)
    gy, gx = np.gradient(grey)
    edges = np.hypot(gx, gy)
    sat = s.max(axis=2) - s.min(axis=2)
    out = np.stack([grey, edges * 2, sat], axis=2)
    out -= out.mean(axis=(0, 1))
    out /= out.std(axis=(0, 1)) + 1e-6
    return out


def decode_png(png: bytes) -> np.ndarray | None:
    """A PNG (with transparency) as an RGBA array, or None if it doesn't decode."""
    from PySide6.QtGui import QImage
    img = QImage.fromData(png)
    if img.isNull():
        return None
    img = img.convertToFormat(QImage.Format_RGBA8888)
    w, h, stride = img.width(), img.height(), img.bytesPerLine()
    raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=stride * h).reshape(h, stride)
    return raw[:, :w * 4].reshape(h, w, 4).copy()


def _grey(rgb: np.ndarray) -> np.ndarray:
    return np.repeat(rgb.mean(axis=2, keepdims=True), 3, axis=2)


def draw_slot(rgba: np.ndarray, background: np.ndarray, greyed: bool = False,
              corners: tuple[np.ndarray, np.ndarray] | None = None, cells: tuple[int, int] | None = None,
              corner_ratio: float = 0.0) -> np.ndarray:
    """A transparent item picture as the Ritual window shows it: on the slot background, greyed
    out if asked (the background stays coloured), and for a unique with the top-left and
    bottom-right corner ornaments. `corner_ratio` is an ornament's size over a cell's (in u)."""
    a = rgba.astype(np.float32)
    alpha = a[:, :, 3:4] / 255.0
    art = _grey(a[:, :, :3]) if greyed else a[:, :, :3]
    img = art * alpha + np.asarray(background, np.float32) * (1 - alpha)
    if corners is not None:
        h, w = img.shape[:2]
        cols = cells[0] if cells else max(1, round(w / PX_PER_CELL))
        k = min(h, w, max(1, round(w / cols * corner_ratio)))
        tl, br = (capture.resize(c, k, k)[:, :, :3].astype(np.float32) for c in corners)
        img[:k, :k] = _grey(tl) if greyed else tl
        img[h - k:, w - k:] = _grey(br) if greyed else br
    return np.clip(img, 0, 255).astype(np.uint8)


def unique_slot(rgba: np.ndarray, background: np.ndarray, corners: tuple[np.ndarray, np.ndarray],
                cells: tuple[int, int] | None, corner_ratio: float, greyed: bool = False) -> np.ndarray:
    """A unique's picture as its Ritual slot (see draw_slot)."""
    return draw_slot(rgba, background, greyed, corners, cells, corner_ratio)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Best normalised correlation of b's centre against a, over small shifts."""
    core = b[SHIFT:SHIFT + SIZE, SHIFT:SHIFT + SIZE]
    core = (core - core.mean()) / (core.std() + 1e-6)
    best = -1.0
    for dy in range(2 * SHIFT + 1):
        for dx in range(2 * SHIFT + 1):
            win = a[dy:dy + SIZE, dx:dx + SIZE]
            win = (win - win.mean()) / (win.std() + 1e-6)
            best = max(best, float((win * core).mean()))
    return best


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_")[:60] or "item"


def _raw_index(folder) -> list[dict]:
    """Every dict entry of a picture folder's index.json, valid or not ([] when missing or unreadable)."""
    try:
        entries = json.loads((Path(folder) / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def _bare(file) -> bool:
    """A plain file name in the folder: no path, drive or '..' that could reach outside it."""
    return isinstance(file, str) and bool(file) and file not in (".", "..") \
        and not any(c in file for c in "/\\:")


def _valid(e: dict) -> bool:
    return isinstance(e.get("name"), str) and bool(e["name"]) and _bare(e.get("file"))


def read_index(folder) -> list[dict]:
    """The usable entries of a picture folder's index.json: a non-empty string name and file."""
    return [e for e in _raw_index(folder) if _valid(e)]


def write_index(folder, entries: list[dict]) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    index = folder / "index.json"
    tmp = index.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
    os.replace(tmp, index)


def export_learned(src, dest, kinds=("unique",), replace: bool = False,
                   dry_run: bool = False) -> list[str]:
    """Copy the pictures learned in `src` into the bundled folder `dest`, one per item name.

    Only items of the given kinds, and (unless `replace`) only names `dest` doesn't have yet.
    When a name was learned more than once, its newest picture (whose file exists) is used.
    Unidentified uniques are never learned (see tool.py), so every name here is a real unique.
    Returns the names added or replaced, in order; with `dry_run` nothing is changed."""
    src, dest = Path(src), Path(dest)
    bundled = read_index(dest)
    have = {e["name"] for e in bundled}
    taken = {e["file"] for e in bundled}
    latest: dict[str, dict] = {}            # name -> newest entry (keeps first-seen order)
    for e in read_index(src):
        if e.get("kind", "unique") in kinds and (src / e["file"]).is_file():
            latest[e["name"]] = e
    added: list[str] = []
    for name, e in latest.items():
        if name in have and not replace:
            continue
        if dry_run:
            added.append(name)
            continue
        source = src / e["file"]
        file, n = f"{_safe(name)}.png", 2
        while file in taken:
            file, n = f"{_safe(name)}_{n}.png", n + 1
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest / file)
        for old in [b for b in bundled if b["name"] == name]:      # replace: drop the old picture
            bundled.remove(old)
            try:
                (dest / old["file"]).unlink()
            except OSError:
                pass
        bundled.append({"name": name, "kind": e.get("kind", "unique"), "base": e.get("base", ""),
                        "file": file})
        taken.add(file)
        added.append(name)
    if added and not dry_run:
        bundled.sort(key=lambda b: b["name"].lower())
        write_index(dest, bundled)
    return added


class IconLibrary:
    def __init__(self, folder=None, bundled=BUNDLED):
        self.folder = folder or (paths.app_data_dir() / "rewards_icons")
        self.bundled = bundled
        self._known: list[Known] = []
        self._lock = threading.Lock()
        self._ninja_loaded: set[str] = set()
        self._ninja_uniques: set[tuple[str, str]] = set()      # (name, base)
        if bundled is not None:
            self._load(bundled, "bundled")
        self._load(self.folder, "learned")

    # ----- storage -----
    def _index_path(self):
        return self.folder / "index.json"

    def _load(self, folder, source: str):
        for e in read_index(folder):
            try:
                img = capture.load(Path(folder) / e["file"])
                self._known.append(Known(e["name"], e.get("kind", "unique"), e.get("base", ""),
                                         signature(img), source))
            except Exception:
                continue

    def _save_index(self, entries: list[dict]):
        write_index(self.folder, entries)

    @property
    def learned_count(self) -> int:
        return sum(1 for k in self._known if k.source == "learned")

    @property
    def bundled_count(self) -> int:
        return sum(1 for k in self._known if k.source == "bundled")

    def learn(self, img: np.ndarray, name: str, kind: str, base: str = "") -> None:
        """Remember a slot picture under the item name copied from the game."""
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            file = f"{_safe(name)}_{int(time.time() * 1000) % 10**9}.png"
            if not capture.save(img, self.folder / file):
                return
            data, error = jsonfile.load(self._index_path(), "learned Ritual items")
            if error:                               # locked: don't write over the earlier items
                try:
                    (self.folder / file).unlink()
                except OSError:
                    pass
                return
            # keep entries we can't use, so Forget removes them (a corrupt index was set aside)
            entries = [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []
            entries.append({"name": name, "kind": kind, "base": base, "file": file})
            try:
                self._save_index(entries)
            except OSError:
                return
            self._known.append(Known(name, kind, base, signature(img), "learned"))

    def clear_learned(self) -> None:
        with self._lock:
            for e in _raw_index(self.folder):
                if not _bare(e.get("file")):
                    continue
                try:
                    (self.folder / e["file"]).unlink()
                except OSError:
                    pass
            try:
                self._index_path().unlink()
            except OSError:
                pass
            self._known = [k for k in self._known if k.source != "learned"]

    def add_ninja(self, name: str, png: bytes) -> None:
        """An omen icon from poe.ninja (transparent PNG), drawn on the slot background."""
        if name in self._ninja_loaded:
            return
        rgba = decode_png(png)
        if rgba is None:
            return

        def draw(slot: str, greyed: bool) -> np.ndarray:
            return draw_slot(rgba, SLOTS[slot], greyed)

        with self._lock:
            self._known.append(Known(name, "exchange", "", signature(draw("navy", False)), "ninja",
                                     draw=draw))
            self._ninja_loaded.add(name)

    def has_ninja(self, name: str) -> bool:
        return name in self._ninja_loaded

    def add_ninja_unique(self, name: str, base: str, png: bytes, cells: tuple[int, int] | None,
                         corners: tuple[np.ndarray, np.ndarray], corner_ratio: float) -> bool:
        """A unique's picture from poe.ninja, drawn as its Ritual slot (see unique_slot)."""
        key = (name, base)
        if key in self._ninja_uniques:
            return True
        rgba = decode_png(png)
        if rgba is None:
            return False
        if cells is None:
            cells = (max(1, round(rgba.shape[1] / PX_PER_CELL)), max(1, round(rgba.shape[0] / PX_PER_CELL)))

        def draw(slot: str, greyed: bool) -> np.ndarray:
            return draw_slot(rgba, SLOTS[slot], greyed, corners, cells, corner_ratio)

        sig = signature(draw("navy", False))
        with self._lock:
            if key not in self._ninja_uniques:      # another thread may have added it meanwhile
                self._known.append(Known(name, "unique", base, sig, "ninja-unique", cells, draw))
                self._ninja_uniques.add(key)
        return True

    def has_ninja_unique(self, name: str, base: str) -> bool:
        return (name, base) in self._ninja_uniques

    @property
    def ninja_unique_count(self) -> int:
        return len(self._ninja_uniques)

    # ----- matching -----
    def match(self, img: np.ndarray, cells: tuple[int, int] | None = None,
              ornamented: bool = False) -> tuple[Known | None, float]:
        """The known item this picture shows, if any, with its similarity. poe.ninja unique
        pictures are only tried for an ornamented item (a unique) of the same size in `cells`."""
        sig = signature(img)
        slot = slot_colour(img)
        with self._lock:
            known = [k for k in self._known if k.source != "ninja-unique"
                     or (ornamented and cells is not None and k.cells == tuple(cells))]

        def score(k: Known) -> float:
            if k.draw is None:
                return similarity(sig, k.sig)
            return max(similarity(sig, k.variant(slot, greyed)) for greyed in (False, True))

        scored = sorted(((score(k), k) for k in known), key=lambda x: x[0], reverse=True)
        if not scored:
            return None, 0.0
        best_score, best = scored[0]
        drawn = best.source == "ninja-unique"
        if best_score < (NINJA_UNIQUE_MATCH if drawn else MATCH):
            return None, best_score
        rival = next((s for s, k in scored[1:] if k.name != best.name), -1.0)
        if best_score - rival < (NINJA_UNIQUE_MARGIN if drawn else MARGIN):
            return None, best_score               # two different items look alike: ask the game
        return best, best_score
