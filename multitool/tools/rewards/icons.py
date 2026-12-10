"""Recognise Ritual reward items by their picture.

Every picture is reduced to a small normalised signature (SIZE×SIZE, grey + edges), so a crop from a
4K screen matches one learned at 1080p. Known pictures come from two places:
  * omen icons from poe.ninja (their transparent art is laid on the slot's background first), and
  * pictures learned in game: an unknown slot is hovered and copied once (see tool.py), and its
    picture is stored under the copied name in %APPDATA%\\MultiTool\\rewards_icons\\.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass

import numpy as np

from multitool.core import capture, paths

SIZE = 40
MATCH = 0.82            # minimum similarity for a match
MARGIN = 0.03           # the best match must beat a different item by this much
SHIFT = 2               # crops may be off by a few pixels: compare at small offsets


@dataclass
class Known:
    name: str
    kind: str           # "exchange" / "unique"
    base: str
    sig: np.ndarray
    source: str         # "learned" / "ninja"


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


class IconLibrary:
    def __init__(self, folder=None):
        self.folder = folder or (paths.app_data_dir() / "rewards_icons")
        self._known: list[Known] = []
        self._lock = threading.Lock()
        self._ninja_loaded: set[str] = set()
        self._load()

    # ----- storage -----
    def _index_path(self):
        return self.folder / "index.json"

    def _load(self):
        try:
            entries = json.loads(self._index_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for e in entries if isinstance(entries, list) else []:
            try:
                img = capture.load(self.folder / e["file"])
                self._known.append(Known(e["name"], e.get("kind", "unique"), e.get("base", ""),
                                         signature(img), "learned"))
            except Exception:
                continue

    def _save_index(self, entries: list[dict]):
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self._index_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(entries, indent=1), encoding="utf-8")
        os.replace(tmp, self._index_path())

    def _read_index(self) -> list[dict]:
        try:
            entries = json.loads(self._index_path().read_text(encoding="utf-8"))
            return entries if isinstance(entries, list) else []
        except (OSError, ValueError):
            return []

    @property
    def learned_count(self) -> int:
        return sum(1 for k in self._known if k.source == "learned")

    def learn(self, img: np.ndarray, name: str, kind: str, base: str = "") -> None:
        """Remember a slot picture under the item name copied from the game."""
        with self._lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            file = f"{_safe(name)}_{int(time.time() * 1000) % 10**9}.png"
            if not capture.save(img, self.folder / file):
                return
            entries = self._read_index()
            entries.append({"name": name, "kind": kind, "base": base, "file": file})
            try:
                self._save_index(entries)
            except OSError:
                return
            self._known.append(Known(name, kind, base, signature(img), "learned"))

    def clear_learned(self) -> None:
        with self._lock:
            for e in self._read_index():
                try:
                    (self.folder / e["file"]).unlink()
                except (OSError, KeyError, TypeError):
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
