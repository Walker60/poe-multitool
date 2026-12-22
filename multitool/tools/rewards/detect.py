"""Find a Ritual (Favours) or Rune Remnant (Runeshape Combinations) window in a game frame, and the
rewards in it.

No OCR calls here (the caller passes OCR lines in), so everything is testable. Every distance
comes from layout.json in u units, and the real size of u is measured from the text on screen,
so nothing depends on the game's resolution, aspect ratio or UI scale.
"""
from __future__ import annotations

import difflib
import json
import re
from dataclasses import dataclass, field
from importlib import resources

import numpy as np

from multitool.core.gamewindow import Rect
from multitool.core.ocr import OcrLine

RITUAL, REMNANT = "ritual", "remnant"
REFERENCE_HEIGHT = 1080
TITLE_MATCH = 0.85              # how closely an OCR line must match a title word
_DATA = "multitool.data"


@dataclass
class Layout:
    windows: dict[str, dict]
    calibrated: bool = False
    corners: tuple[np.ndarray, np.ndarray] | None = None      # Ritual item corner ornaments (TL, BR)


def load_layout() -> Layout:
    raw = json.loads(resources.files(_DATA).joinpath("rewards/layout.json").read_text(encoding="utf-8"))
    return Layout({k: raw[k] for k in (RITUAL, REMNANT)}, bool(raw.get("calibrated")))


def load_corners(layout: Layout) -> tuple[np.ndarray, np.ndarray]:
    """The corner ornaments on every unique's slot (decoding the PNGs needs a Qt app)."""
    if layout.corners is None:
        from multitool.core import capture
        root = resources.files(_DATA).joinpath("rewards")
        with resources.as_file(root.joinpath("corner_tl.png")) as tl, \
                resources.as_file(root.joinpath("corner_br.png")) as br:
            layout.corners = (capture.load(tl), capture.load(br))
    return layout.corners


@dataclass
class Anchor:
    kind: str               # RITUAL or REMNANT
    title: OcrLine          # Ritual: the FAVOURS title; Remnant: the reward lines' bounding box
    u: float                # physical pixels per u

    def panel(self, layout: Layout, frame_w: int, frame_h: int) -> Rect:
        """Remnant: the area read again closely, placed from the lines' right edge and top."""
        dx, dy, w, h = layout.windows[REMNANT]["panel"]
        r = self.title.rect
        return Rect(round(r.right + dx * self.u), round(r.y + dy * self.u),
                    round(w * self.u), round(h * self.u)).clipped(frame_w, frame_h)


def norm(text: str) -> str:
    """Lower-case letters, digits and single spaces; straight apostrophes."""
    t = text.casefold().replace("’", "'").replace("‘", "'").replace("`", "'")
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _clamp_u(u: float, frame_h: int) -> float:
    """Keep a measured scale within reach of the frame-height guess, so a misread box can't
    throw every distance off (still allows any in-game UI scale)."""
    base = frame_h / REFERENCE_HEIGHT
    return min(max(u, base * 0.25), base * 4)


def find_ritual(lines: list[OcrLine], layout: Layout, frame_h: int) -> Anchor | None:
    """The Favours window, from its title or, when OCR misses that, the button below the grid.
    The scale comes from the text's width (steadier than its height). Returns the anchor as the
    title's box, wherever it was found from."""
    for spec in layout.windows[RITUAL]["anchors"]:
        want = spec["text"]
        hits = [ln for ln in lines if ln.rect.w > 0 and len(norm(ln.text)) <= len(want) + 6
                and difflib.SequenceMatcher(None, norm(ln.text), want).ratio() >= TITLE_MATCH]
        if not hits:
            continue
        ln = max(hits, key=lambda l: l.rect.w)
        u = _clamp_u(ln.rect.w / spec["width"], frame_h)
        cx = ln.rect.x + ln.rect.w / 2 + spec["at"][0] * u
        top = ln.rect.y + spec["at"][1] * u
        w = layout.windows[RITUAL]["anchors"][0]["width"] * u      # the title's own box
        title = OcrLine(ln.text, Rect(round(cx - w / 2), round(top), round(w), round(18 * u)), 18 * u)
        return Anchor(RITUAL, title, u)
    return None


# ----- reward lines -----
_COUNT_PATTERNS = [
    re.compile(r"^([0-9lI|!]{1,4})\s*[x×]\s+(.+)$", re.I),   # 3x Exalted Orb (OCR reads 1x as lx)
    re.compile(r"^(.+?)\s*[x×]\s*(\d{1,4})$", re.I),          # Exalted Orb x3
    re.compile(r"^(\d{1,4})\s+(\D.+)$"),                      # 3 Exalted Orb
    re.compile(r"^(.+?)\s*\((\d{1,4})\)$"),                   # Exalted Orb (3)
]
_ONE = str.maketrans("lI|!", "1111")


def split_count(text: str) -> tuple[str, int]:
    s = text.strip()
    for i, pat in enumerate(_COUNT_PATTERNS):
        m = pat.match(s)
        if m:
            a, b = m.groups()
            num, name = (a, b) if i in (0, 2) else (b, a)
            num = num.translate(_ONE)
            if num.isdigit():
                return name.strip(), max(1, int(num))
    return s, 1


_SKILL = re.compile(r"^skill\s*level\s*(\d{1,2})\s*[:;.,]?\s*(.+)$", re.I)


def skill_reward(text: str) -> tuple[str, int] | None:
    """'Skill Level 20: Rain of Blades' -> ('Rain of Blades', 20): a skill gem, sold on the trade site."""
    m = _SKILL.match(text.strip())
    return (m.group(2).strip(), int(m.group(1))) if m else None


def has_count(text: str) -> bool:
    """'1x Swift Alloy': the shape of a Runeshape Combinations reward line."""
    return bool(_COUNT_PATTERNS[0].match(text.strip()))


def is_generic(text: str) -> bool:
    """A reward described only by its kind ("Unique Talisman", "2x Unique Belt"): there is no
    named item to price, so it gets no tag. No unique's own name starts with "Unique"."""
    words = norm(split_count(text)[0]).split()
    return len(words) >= 2 and difflib.SequenceMatcher(None, words[0], "unique").ratio() >= 0.8


def find_remnant(lines: list[OcrLine], layout: Layout, frame_h: int) -> Anchor | None:
    """The Runeshape Combinations window: reward lines ("1x Swift Alloy", "Unique Spear") whose
    right edges line up. Its handwritten title doesn't OCR reliably, so the lines are the anchor."""
    spec = layout.windows[REMNANT]
    cands = [ln for ln in lines if has_count(ln.text) or is_generic(ln.text) or skill_reward(ln.text)]
    best: list[OcrLine] = []
    for ln in cands:
        tol = max(4.0, 0.6 * ln.height)
        group = [o for o in cands if abs(o.rect.right - ln.rect.right) <= tol]
        if len(group) > len(best):
            best = group
    if not best or not any(has_count(ln.text) or skill_reward(ln.text) for ln in best):
        return None
    x0, y0 = min(l.rect.x for l in best), min(l.rect.y for l in best)
    x1, y1 = max(l.rect.right for l in best), max(l.rect.bottom for l in best)
    height = max(l.height for l in best)            # long names are drawn smaller
    box = OcrLine(" / ".join(l.text for l in best), Rect(x0, y0, x1 - x0, y1 - y0), height)
    # The rows' spacing is the steadiest measure of the scale; text height when only one row reads.
    # Rows in between may not have been read, so a gap can span several rows. Skill rewards take
    # two rows' height (icons above the text), so only "1x" rows are spaced evenly.
    rough = height / spec["line_height"]
    tops = sorted(l.rect.y for l in best if has_count(l.text))
    pitches = [g / max(1, round(g / (spec["row"] * rough))) for g in
               (b - a for a, b in zip(tops, tops[1:])) if g > 0.8 * height]
    u = float(np.median(pitches)) / spec["row"] if pitches else rough
    return Anchor(REMNANT, box, _clamp_u(u, frame_h))


def find_anchor(lines: list[OcrLine], layout: Layout, frame_h: int) -> Anchor | None:
    return find_ritual(lines, layout, frame_h) or find_remnant(lines, layout, frame_h)


@dataclass
class Reward:
    text: str               # what was read
    count: int
    rect: Rect              # where it is in the frame (physical pixels, frame-relative)
    name: str = ""          # matched item name ("" = unknown)
    kind: str = ""          # "exchange" (poe.ninja) / "unique" (trade) / ""
    base: str = ""          # unique base type, for the trade search
    score: float = 0.0
    icon: object = None     # the slot picture (Ritual), for learning
    extra: dict = field(default_factory=dict)


class NameIndex:
    """Known item names for fuzzy matching OCR text. kind: "exchange" or "unique"."""

    def __init__(self):
        self._names: dict[str, tuple[str, str, str]] = {}     # norm -> (name, kind, base)

    def add(self, name: str, kind: str, base: str = "") -> None:
        key = norm(name)
        if key and (key not in self._names or kind == "exchange"):
            self._names[key] = (name, kind, base)

    def __len__(self):
        return len(self._names)

    def match(self, text: str, cutoff: float) -> tuple[str, str, str, float] | None:
        key = norm(text)
        if not key:
            return None
        hit = self._names.get(key)
        if hit:
            return (*hit, 1.0)
        close = difflib.get_close_matches(key, self._names.keys(), n=1, cutoff=cutoff)
        if not close:
            return None
        score = difflib.SequenceMatcher(None, key, close[0]).ratio()
        return (*self._names[close[0]], score)


def _merge_wrapped(lines: list[OcrLine]) -> list[OcrLine]:
    """Join a line that continues the one right above it (a long name that wrapped; reward lines
    are right-aligned, so a continuation ends at the same right edge)."""
    out: list[OcrLine] = []
    for ln in sorted(lines, key=lambda l: (l.rect.y, l.rect.x)):
        prev = out[-1] if out else None
        if (prev is not None and 0 <= ln.rect.y - prev.rect.bottom < 0.6 * prev.height
                and abs(ln.rect.right - prev.rect.right) < 0.6 * prev.height
                and not has_count(ln.text)):
            x0, y0 = min(prev.rect.x, ln.rect.x), prev.rect.y
            x1, y1 = max(prev.rect.right, ln.rect.right), ln.rect.bottom
            out[-1] = OcrLine(f"{prev.text} {ln.text}", Rect(x0, y0, x1 - x0, y1 - y0), prev.height)
        else:
            out.append(ln)
    return out


def remnant_rewards(lines: list[OcrLine], names: NameIndex, cutoff: float = 0.8,
                    gems: NameIndex | None = None) -> list[Reward]:
    """Reward items among the OCR lines of the reward panel. Lines that aren't item names (rune
    glyphs read as letters) don't match anything and are dropped; generic rewards ("Unique Spear")
    are skipped, so neither is ever joined to another line. Items are matched to `names` (any
    item poe.ninja lists: there is no fixed list of rewards); "Skill Level 20: <gem>" rewards to
    `gems`, as kind "gem" with the level in extra["level"]."""
    lines = [ln for ln in lines if not is_generic(ln.text)]
    out: list[Reward] = []
    plain = []
    for ln in lines:
        skill = skill_reward(ln.text)
        if skill is None:
            plain.append(ln)
            continue
        hit = gems.match(skill[0], cutoff) if gems is not None else None
        if hit:
            out.append(Reward(ln.text, 1, ln.rect, hit[0], "gem", score=hit[3],
                              extra={"level": skill[1]}))
    lines = plain
    merged = [m for m in _merge_wrapped(lines) if m not in lines]
    used: set[int] = set()
    for ln in merged + lines:                     # joined lines first
        parts = _parts(ln, lines)
        if any(id(x) in used for x in parts):
            continue
        name, count = split_count(ln.text)
        hit = names.match(name, cutoff)
        if not hit:
            continue
        used.update(id(x) for x in parts)
        out.append(Reward(ln.text, count, ln.rect, hit[0], hit[1], hit[2], hit[3]))
    out.sort(key=lambda r: (r.rect.y, r.rect.x))
    return out


def _parts(line: OcrLine, originals: list[OcrLine]) -> list[OcrLine]:
    """The original lines a (possibly merged) line covers."""
    if line in originals:
        return [line]
    r = line.rect
    return [o for o in originals if o.rect.x >= r.x and o.rect.right <= r.right
            and o.rect.y >= r.y and o.rect.bottom <= r.bottom]


# ----- Ritual rewards: item pictures in the grid -----
# Ornaments are compared by brightness only: greyed-out items have grey ones, the rest orange.
# Real ornaments mostly score 0.71-1.0 (partly hidden by art down to 0.53); on small screens item
# art can reach 0.72, so pairing weighs the evidence (_pair_corners) instead of one cut-off.
CORNER_MATCH = 0.66         # may be an ornament
STRONG_CORNER = 0.8         # clearly an ornament
WEAK_CORNER = 0.5           # below this, not an ornament
MAX_ITEM_W, MAX_ITEM_H = 2, 4   # the biggest item in Path of Exile 2, in cells
OCCUPIED = 0.15             # share of a cell's pixels in an item background (navy, or red)


@dataclass
class Grid:
    x: float
    y: float
    cell: float
    cols: int
    rows: int

    def cell_rect(self, col: int, row: int, cols: int = 1, rows: int = 1) -> Rect:
        x0, y0 = round(self.x + col * self.cell), round(self.y + row * self.cell)
        return Rect(x0, y0, round(self.x + (col + cols) * self.cell) - x0,
                    round(self.y + (row + rows) * self.cell) - y0)


def ritual_grid(anchor: Anchor, layout: Layout) -> Grid:
    spec = layout.windows[RITUAL]
    t, u = anchor.title.rect, anchor.u
    dx, dy = spec["grid"]
    return Grid(t.x + t.w / 2 + dx * u, t.y + dy * u, spec["cell"] * u, spec["cols"], spec["rows"])


def _line_profile(frame: np.ndarray, grid: Grid, axis: int) -> tuple[np.ndarray, int]:
    """Brightness across the grid area along x (axis 0) or y (axis 1), with slow changes taken out
    so the thin lines between cells stand out. Returns it and the frame position it starts at."""
    h, w = frame.shape[:2]
    x0, y0 = max(0, int(grid.x - grid.cell)), max(0, int(grid.y - grid.cell))
    x1 = min(w, int(grid.x + (grid.cols + 1) * grid.cell))
    y1 = min(h, int(grid.y + (grid.rows + 1) * grid.cell))
    region = frame[y0:y1, x0:x1].astype(np.float32).mean(axis=2)
    p = region.mean(axis=axis)
    k = max(3, int(grid.cell / 4))
    return p - np.convolve(p, np.ones(k) / k, "same"), (x0 if axis == 0 else y0)


def _fit_lines(p: np.ndarray, start: int, guess: float, cell: float, n: int) -> tuple[float, float]:
    """Line position and spacing that put n+1 grid lines on the profile's peaks (and the cells'
    middles between them), searched near the guess."""
    idx = np.arange(len(p))
    best = (-np.inf, guess, cell)
    for size in np.arange(cell * 0.9, cell * 1.1, cell * 0.002):
        s = np.arange(guess - 0.45 * size, guess + 0.45 * size, 0.5) - start
        pos = s[:, None] + np.arange(n + 1)[None, :] * size
        ok = (pos[:, 0] >= 0) & (pos[:, -1] < len(p) - 1)
        if not ok.any():
            continue
        pos = pos[ok]
        score = np.interp(pos, idx, p).mean(axis=1) - np.interp(pos[:, :-1] + size / 2, idx, p).mean(axis=1)
        i = int(np.argmax(score))
        if score[i] > best[0]:
            best = (score[i], pos[i, 0] + start, size)
    return best[1], best[2]


def refine_grid(frame: np.ndarray, grid: Grid) -> Grid:
    """Lock the grid onto the lines between its cells: the title only places it roughly."""
    px, ox = _line_profile(frame, grid, 0)
    py, oy = _line_profile(frame, grid, 1)
    x, cw = _fit_lines(px, ox, grid.x, grid.cell, grid.cols)
    y, ch = _fit_lines(py, oy, grid.y, grid.cell, grid.rows)
    cell = (cw + ch) / 2
    pad = 0.012 * cell                      # the line's centre sits just before the cell starts
    return Grid(x + pad, y + pad, cell, grid.cols, grid.rows)


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / (np.sqrt((a * a).sum() * (b * b).sum()) + 1e-6))


def _corner_score(frame: np.ndarray, x: int, y: int, tmpl: np.ndarray, search: int) -> float:
    """Best match of a template whose top-left is near (x, y)."""
    th, tw = tmpl.shape[:2]
    h, w = frame.shape[:2]
    best = -1.0
    for dy in range(-search, search + 1):
        for dx in range(-search, search + 1):
            yy, xx = y + dy, x + dx
            if 0 <= yy and 0 <= xx and yy + th <= h and xx + tw <= w:
                best = max(best, _ncc(frame[yy:yy + th, xx:xx + tw], tmpl))
    return best


@dataclass
class RitualItem:
    rect: Rect              # frame pixels
    ornamented: bool        # has the corner ornaments: a unique (stackables like omens have none)


# Pairing ornaments: a corner score's evidence is (score - 0.55)³, and a rectangle loses the
# evidence of other corners inside it, top-left ones (another item starts there) weighing more.
# Tuned on the reference pictures at every test screen size, from the middle of the range that
# gets them all right.
EVIDENCE_FROM, INSIDE_TL, INSIDE_BR = 0.55, 3.0, 0.5


def _evidence(score: np.ndarray) -> np.ndarray:
    """How sure a corner score is of an ornament: nothing up to 0.55, growing fast towards 1."""
    return np.clip(score - EVIDENCE_FROM, 0, None) ** 3


def _pair_corners(tl_score: np.ndarray, br_score: np.ndarray, occ: np.ndarray,
                  budget: int = 200_000) -> list[tuple[int, int, int, int]]:
    """The unique items bigger than one cell, as (row, col, last row, last col): the set of
    rectangles that best explains the corner ornaments.

    A rectangle runs from a top-left ornament to a bottom-right one, no bigger than an item can
    be (2 wide, 4 tall). Big art can hide the navy background, so its cells needn't look
    occupied. It is only as sure as its weaker corner, and loses how sure any other corner inside
    it is; a clear top-left ornament inside rules it out. Rectangles may not overlap. On small
    screens item art can look a little like an ornament, so no single threshold tells the two
    apart: the best set as a whole does. One-cell items aren't paired: every occupied cell left
    over is an item anyway."""
    rows, cols = occ.shape
    tl_ev, br_ev = _evidence(tl_score), _evidence(br_score)
    options: dict[tuple[int, int], list] = {}
    for r, c in zip(*np.nonzero(tl_score >= CORNER_MATCH)):
        r, c = int(r), int(c)
        for r2 in range(r, min(rows, r + MAX_ITEM_H)):
            for c2 in range(c, min(cols, c + MAX_ITEM_W)):
                if (r2, c2) == (r, c) or br_score[r2, c2] < CORNER_MATCH:
                    continue
                inner_tl = tl_score[r:r2 + 1, c:c2 + 1].copy()
                inner_tl[0, 0] = -1
                if (inner_tl >= STRONG_CORNER).any():
                    continue
                inner_br = br_ev[r:r2 + 1, c:c2 + 1].copy()
                inner_br[-1, -1] = 0
                gain = (np.sqrt(tl_ev[r, c] * br_ev[r2, c2])     # as sure as its weaker corner
                        - INSIDE_TL * _evidence(inner_tl).sum() - INSIDE_BR * inner_br.sum())
                if gain > 0:
                    options.setdefault((r, c), []).append((gain, r2, c2))
    starts = sorted(options)
    for k in starts:
        options[k].sort(reverse=True)
    best_left = [0.0] * (len(starts) + 1)                 # the most the later starts could add
    for i in range(len(starts) - 1, -1, -1):
        best_left[i] = best_left[i + 1] + options[starts[i]][0][0]

    taken = np.zeros_like(occ)
    best: list = [0.0, []]
    chosen: list = []
    nodes = 0

    def search(i: int, total: float):
        nonlocal nodes
        nodes += 1
        if total > best[0] + 1e-9:
            best[0], best[1] = total, list(chosen)
        if i == len(starts) or nodes > budget or total + best_left[i] <= best[0] + 1e-9:
            return
        r, c = starts[i]
        if not taken[r, c]:
            for gain, r2, c2 in options[(r, c)]:
                if taken[r:r2 + 1, c:c2 + 1].any():
                    continue
                taken[r:r2 + 1, c:c2 + 1] = True
                chosen.append((r, c, r2, c2))
                search(i + 1, total + gain)
                chosen.pop()
                taken[r:r2 + 1, c:c2 + 1] = False
        search(i + 1, total)                              # not an item's corner after all

    search(0, 0.0)
    items = best[1]
    for r, c, r2, c2 in items:
        taken[r:r2 + 1, c:c2 + 1] = True
    # A clear top-left ornament left over, not a one-cell item's (no bottom-right ornament in its
    # cell): something covers its item's bottom-right one (an emblem the game draws there, or
    # art). The item is the biggest free, occupied rectangle that starts there and holds no other
    # item's ornament.
    for r, c in zip(*np.nonzero((tl_score >= STRONG_CORNER) & ~taken & (br_score < WEAK_CORNER))):
        r, c = int(r), int(c)
        fits = []
        for r2 in range(r, min(rows, r + MAX_ITEM_H)):
            for c2 in range(c, min(cols, c + MAX_ITEM_W)):
                inner_tl = tl_score[r:r2 + 1, c:c2 + 1].copy()
                inner_tl[0, 0] = -1
                if (occ[r:r2 + 1, c:c2 + 1].all() and not taken[r:r2 + 1, c:c2 + 1].any()
                        and not (inner_tl >= CORNER_MATCH).any()
                        and not (br_score[r:r2 + 1, c:c2 + 1] >= CORNER_MATCH).any()):
                    fits.append(((r2 - r + 1) * (c2 - c + 1), r2, c2))
        if fits:
            _, r2, c2 = max(fits)
            if (r2, c2) != (r, c):
                taken[r:r2 + 1, c:c2 + 1] = True
                items.append((r, c, r2, c2))
    # A clear bottom-right ornament left over, not a one-cell item's (no top-left ornament in its
    # cell): art hides its item's top-left one. The item is the biggest free, occupied rectangle
    # that ends there.
    for r2, c2 in zip(*np.nonzero((br_score >= STRONG_CORNER) & ~taken & (tl_score < WEAK_CORNER))):
        r2, c2 = int(r2), int(c2)
        fits = [((r2 - r + 1) * (c2 - c + 1), r, c)
                for r in range(max(0, r2 - MAX_ITEM_H + 1), r2 + 1)
                for c in range(max(0, c2 - MAX_ITEM_W + 1), c2 + 1)
                if occ[r:r2 + 1, c:c2 + 1].all() and not taken[r:r2 + 1, c:c2 + 1].any()
                and not (tl_score[r:r2 + 1, c:c2 + 1] >= CORNER_MATCH).any()]
        if fits:
            _, r, c = max(fits)
            if (r, c) != (r2, c2):
                taken[r:r2 + 1, c:c2 + 1] = True
                items.append((r, c, r2, c2))
    return items


def ritual_items(frame: np.ndarray, grid: Grid, corners: tuple[np.ndarray, np.ndarray],
                 corner_u: float, u: float) -> list[RitualItem]:
    """The items in the Ritual grid, greyed-out ones included.

    Occupied cells have the navy item background. Every unique's slot has an ornament in its top-
    left and bottom-right corner, and _pair_corners joins them into items. Occupied cells left
    over are one-cell items: stackables (omens and the like, no ornaments) or small uniques."""
    from multitool.core import capture
    f = frame.astype(np.float32)
    lum = f.mean(axis=2)
    size = max(4, round(corner_u * u))
    tl, br = (capture.resize(c, size, size).astype(np.float32).mean(axis=2) for c in corners)
    search = max(2, round(grid.cell * 0.05))
    occ = np.zeros((grid.rows, grid.cols), bool)
    tl_score = np.full(occ.shape, -1.0)
    br_score = np.full(occ.shape, -1.0)
    for r in range(grid.rows):
        for c in range(grid.cols):
            cell = grid.cell_rect(c, r)
            box = cell.clipped(f.shape[1], f.shape[0])
            if box.w < 2 or box.h < 2:
                continue
            a = f[box.y:box.bottom, box.x:box.right]
            red, green, blue = a[..., 0], a[..., 1], a[..., 2]
            navy = (blue > red + 25) & (blue > green + 25)
            crimson = (red > green + 25) & (red > blue + 25)   # an item the character can't use
            occ[r, c] = (navy | crimson).mean() > OCCUPIED
            if occ[r, c] or (r and occ[r - 1, c]) or (c and occ[r, c - 1]):    # art may hide the navy
                tl_score[r, c] = _corner_score(lum, cell.x, cell.y, tl, search)
                br_score[r, c] = _corner_score(lum, cell.right - size, cell.bottom - size, br, search)
    bottom_right = br_score >= CORNER_MATCH
    top_left = tl_score >= CORNER_MATCH
    taken = np.zeros_like(occ)
    items = []
    for r, c, r2, c2 in _pair_corners(tl_score, br_score, occ):
        taken[r:r2 + 1, c:c2 + 1] = True
        items.append((r, c, r2 - r + 1, c2 - c + 1, True))
    for r in range(grid.rows):
        for c in range(grid.cols):
            if occ[r, c] and not taken[r, c]:
                items.append((r, c, 1, 1, bool(top_left[r, c] or bottom_right[r, c])))
    items.sort()
    return [RitualItem(grid.cell_rect(c, r, w, h), orn) for r, c, h, w, orn in items]


# ----- noticing that the window closed or changed -----
CHANGE = 30                 # grey-level change of one small block that counts as different


def watch_areas(anchor: Anchor, layout: Layout, frame_w: int, frame_h: int) -> list[Rect]:
    """Parts of the window that change when it closes or (Ritual) is rerolled or bought from:
    its title, reroll count and tribute. No price tag covers them."""
    t = anchor.title.rect
    ox = t.x + t.w / 2 if anchor.kind == RITUAL else t.right
    out = []
    for dx, dy, w, h in layout.windows[anchor.kind].get("watch", []):
        r = Rect(round(ox + dx * anchor.u), round(t.y + dy * anchor.u),
                 round(w * anchor.u), round(h * anchor.u)).clipped(frame_w, frame_h)
        if r.w > 2 and r.h > 2:
            out.append(r)
    return out


def looks_changed(before: np.ndarray, after: np.ndarray, u: float) -> bool:
    """Whether a watched area now shows something else. Compared in small blocks, so a single
    digit changing (the reroll count) is noticed while slight rendering noise is not."""
    if before.shape != after.shape:
        return True
    diff = np.abs(before.astype(np.float32).mean(axis=2) - after.astype(np.float32).mean(axis=2))
    b = max(2, round(4 * u))
    h, w = diff.shape[0] // b * b, diff.shape[1] // b * b
    if not h or not w:
        return float(diff.mean()) > CHANGE
    blocks = diff[:h, :w].reshape(h // b, b, w // b, b).mean(axis=(1, 3))
    return float(blocks.max()) > CHANGE
