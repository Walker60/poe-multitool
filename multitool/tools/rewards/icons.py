"""Recognise Ritual reward items by their picture.

Every picture is reduced to a small normalised signature (SIZE×SIZE, grey + edges), so a crop from a
4K screen matches one learned at 1080p. Known pictures come from two places:
  * omen icons from poe.ninja (their transparent art is laid on the slot's background first), and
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
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from multitool.core import capture, jsonfile, paths

SIZE = 40
MATCH = 0.82            # minimum similarity for a match
MARGIN = 0.03           # the best match must beat a different item by this much
SHIFT = 2               # crops may be off by a few pixels: compare at small offsets
BUNDLED = Path(__file__).resolve().parents[2] / "data" / "rewards" / "icons"


@dataclass
class Known:
    name: str
    kind: str           # "exchange" / "unique"
    base: str
    sig: np.ndarray
    source: str         # "learned" / "bundled" / "ninja"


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

    def add_ninja(self, name: str, png: bytes, background: np.ndarray) -> None:
        """An omen icon from poe.ninja (transparent PNG), composited on the slot background."""
        if name in self._ninja_loaded:
            return
        from PySide6.QtGui import QImage
        img = QImage.fromData(png)
        if img.isNull():
            return
        img = img.convertToFormat(QImage.Format_RGBA8888)
        w, h, stride = img.width(), img.height(), img.bytesPerLine()
        raw = np.frombuffer(img.constBits(), dtype=np.uint8, count=stride * h).reshape(h, stride)
        rgba = raw[:, :w * 4].reshape(h, w, 4).copy()
        with self._lock:
            self._known.append(Known(name, "exchange", "", signature(rgba, background), "ninja"))
            self._ninja_loaded.add(name)

    def has_ninja(self, name: str) -> bool:
        return name in self._ninja_loaded

    # ----- matching -----
    def match(self, img: np.ndarray) -> tuple[Known | None, float]:
        """The known item this picture shows, if any, with its similarity."""
        sig = signature(img)
        with self._lock:
            scored = sorted(((similarity(sig, k.sig), k) for k in self._known),
                            key=lambda x: x[0], reverse=True)
        if not scored or scored[0][0] < MATCH:
            return None, scored[0][0] if scored else 0.0
        best_score, best = scored[0]
        rival = next((s for s, k in scored[1:] if k.name != best.name), -1.0)
        if best_score - rival < MARGIN:
            return None, best_score               # two different items look alike: ask the game
        return best, best_score
