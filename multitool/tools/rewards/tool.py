"""Reward Prices: press the hotkey with a Ritual or Rune Remnant reward window open and every reward
gets a price tag beside it, over the game.

  * Rune Remnant rewards (the same window for single remnants, expeditions and grand expeditions)
    are read with Windows OCR and matched to item names.
  * Ritual rewards (uniques and omens) are recognised by their picture: omens and uniques from
    poe.ninja's pictures (unique pictures are downloaded once, in the background), and anything
    else seen for the first time is hovered and copied once (Ctrl+Alt+C), then remembered.
Rune Remnant rewards are priced on poe.ninja only. In Ritual windows omens and other exchange items
are priced on poe.ninja; uniques are identified by name and, if the setting says so, priced on
poe.ninja too.
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QLabel, QPlainTextEdit,
                               QPushButton,
                               QVBoxLayout, QWidget)

from multitool.core import capture, gamewindow, ocr, paths, sendkeys
from multitool.core.gamewindow import Rect
from multitool.core.itemcopy import ItemCopier
from multitool.core.workers import DaemonPool
from multitool.tools.base import HotkeyAction, Tool
from multitool.tools.economy.itemparse import parse
from multitool.tools.economy.net import Cancelled, TradeError
from multitool.tools.economy.ninja import CACHE_SECONDS, Ninja, fetch_icon, unique_art
from multitool.tools.economy.tradedata import TradeData
from multitool.ui.toast import Toast

from . import detect, pricing
from .detect import REMNANT, RITUAL, NameIndex, Reward
from .icons import IconLibrary
from .labels import LabelOverlay, Tag

HOTKEY_DELAY_MS = 30
HOVER_MS = 150              # let the game show the tooltip before copying
FOCUS_POLL_MS = 300         # how often the game's focus and the reward window are checked
HOVER_POLL_MS = 100         # how often the cursor is checked for a tag to explain
CHANGED_POLLS = 2           # the window must look different this many checks running
TIMEOUTS = [15, 30, 60, 120, 0]
DEFAULT_TIMEOUT = 60
DETECT_HEIGHT = 1440        # OCR small frames enlarged to about this height
PANEL_TEXT_U = 2.0          # OCR the reward panel at about twice 1080p text size
TITLES = {RITUAL: "Ritual", REMNANT: "Rune Remnant"}
NAVY = np.array([8, 9, 53], np.float32)    # a Ritual item's slot background, measured


def unique_icon_dir():
    """Unique pictures downloaded from poe.ninja (shared by every league)."""
    return paths.app_data_dir() / "rewards_icons" / "ninja_uniques"

# What happens to uniques in Ritual windows (setting "rewards.uniques").
IDENTIFY, PRICE, IGNORE = "identify", "price", "off"
UNIQUE_MODES = [(IDENTIFY, "Identify only (name, no price check)"),
                (PRICE, "Identify and price on poe.ninja"),
                (IGNORE, "Ignore (omens and other stackables only)")]
DEFAULT_UNIQUES = IGNORE      # uniques are skipped unless the setting says otherwise
NOT_PRICED = ("Uniques are identified but not price checked. To price them on poe.ninja, set "
              "\"Uniques in Ritual windows\" in the Reward Prices settings.")
NOT_FOUND = ("No Ritual (Favours) or Rune Remnant (Runeshape Combinations) window found. "
             "Open one and try again.")


class NotFound(Exception):
    pass


@dataclass
class Analysis:
    kind: str
    anchor: detect.Anchor
    rewards: list[Reward]
    area: Rect | None = None    # the item grid / reward rows: hovering there shows tooltips


class _Signals(QObject):
    analysed = Signal(int, object, str)     # gen, Analysis, error
    priced = Signal(int, int, object, str)  # gen, reward index, Price, error
    rate = Signal(int, object)              # gen, Exalted per Divine


class RewardsTool(Tool):
    id = "rewards"
    name = "Reward Prices"
    description = ("Open a Ritual window or a Rune Remnant reward window and press the hotkey: every "
                   "reward gets its price beside it. Rune Remnant rewards and omens come from poe.ninja; uniques "
                   "are named, and priced on poe.ninja if you switch that on in the settings.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.layout = detect.load_layout()
        self.data = TradeData()
        self.ninja = Ninja()
        self.rates = pricing.Rates(self.ninja)
        self.icons = IconLibrary()
        self.overlay = LabelOverlay()
        self.toast = Toast(3500)
        self.copier = ItemCopier(ctx.hotkeys)
        self.signals = _Signals()
        self.signals.analysed.connect(self._on_analysed)
        self.signals.priced.connect(self._on_priced)
        self.signals.rate.connect(self._on_rate)
        self._pool = DaemonPool(1, "rewards")
        self._icon_pool = DaemonPool(1, "rewards-icons")      # unique pictures, downloaded once
        self._downloading = False
        self._closing = False
        self._gen = 0
        self._game: Rect | None = None
        self._analysis: Analysis | None = None
        self._prices: dict[int, pricing.Price] = {}
        self._divine: float | None = None
        self._names: tuple[str, float, NameIndex] | None = None      # league, built at, index
        self._gems: NameIndex | None = None
        self._learn_queue: list[int] = []
        self._cursor: tuple[int, int] | None = None
        self._page: QWidget | None = None
        self._timeout = QTimer(singleShot=True)
        self._timeout.timeout.connect(self.clear)
        self._focus = QTimer(interval=FOCUS_POLL_MS)
        self._focus.timeout.connect(self._check_focus)
        self._hover = QTimer(interval=HOVER_POLL_MS)
        self._hover.timeout.connect(self._check_hover)
        self._frame: np.ndarray | None = None
        self._watch: list[tuple[Rect, np.ndarray]] = []     # areas and how they looked
        self._changed = 0

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("rewards_check", "Price Ritual / Rune Remnant rewards", self._hotkey),
                HotkeyAction("rewards_clear", "Hide reward prices", self.clear)]

    def shutdown(self):
        self._closing = True
        self._pool.clear()
        self._icon_pool.clear()
        self.overlay.hide()

    def league(self) -> str:
        if not self.data.leagues:
            self.data.reload()
        return self.settings.get("economy.league") or self.data.default_league()

    # ----- the hotkey -----
    def _hotkey(self):
        QTimer.singleShot(HOTKEY_DELAY_MS, self.check)

    def clear(self):
        self._gen += 1
        self._learn_queue.clear()
        self._restore_cursor()
        self._timeout.stop()
        self._focus.stop()
        self._hover.stop()
        self._watch, self._changed = [], 0
        self.overlay.hide()

    def check(self):
        if self.overlay.isVisible():
            self.clear()                          # second press hides the tags
            return
        game = gamewindow.game_rect()
        if game is None:
            self.toast.show_message("Bring Path of Exile 2 to the front, open a reward window, "
                                    "then press the hotkey.")
            return
        try:
            frame = capture.grab(game)
        except capture.CaptureError as e:
            self.toast.show_message(str(e))
            return
        self._gen += 1
        gen, league = self._gen, self.league()
        self._game, self._analysis, self._prices = game, None, {}
        self._frame = frame
        self.toast.show_message("Reading the reward window…")
        self._run(lambda: self._analyse(frame, league, gen),
                  lambda r, e: self.signals.analysed.emit(gen, r, e))
        self._run(lambda: self.rates.divine(league, self._stale(gen)),
                  lambda r, e: self.signals.rate.emit(gen, r))
        if self._show_uniques():
            self._download_unique_icons(league)

    def _stale(self, gen: int):
        return lambda: gen != self._gen or self._closing

    def _run(self, fn, done):
        def job():
            if self._closing:
                return
            try:
                result, error = fn(), ""
            except Cancelled:
                return
            except NotFound:
                result, error = None, NOT_FOUND
            except (TradeError, ocr.OcrError) as e:
                result, error = None, str(e)
            except Exception as e:                # never leave the tags stuck on "…"
                result, error = None, f"Something went wrong: {e}"
            if not self._closing:
                done(result, error)
        self._pool.start(job)

    # ----- reading the window (worker thread) -----
    def _analyse(self, frame: np.ndarray, league: str, gen: int) -> Analysis:
        h, w = frame.shape[:2]
        lines = ocr.recognize(frame, max(1.0, DETECT_HEIGHT / h))
        anchor = detect.find_anchor(lines, self.layout, h)
        if self.settings.get("rewards.save_debug"):
            self._save_debug(frame, lines, anchor)
        if anchor is None:
            raise NotFound()
        if anchor.kind == REMNANT:
            rewards = self._remnant(frame, anchor, league, gen)
            lines = anchor.title.rect
            panel = anchor.panel(self.layout, w, h)
            area = Rect(panel.x, lines.y, lines.right - panel.x, lines.h)
            return Analysis(REMNANT, anchor, rewards, area)
        rewards, area = self._ritual(frame, anchor, league, gen)
        return Analysis(RITUAL, anchor, rewards, area)

    def _remnant(self, frame: np.ndarray, anchor: detect.Anchor, league: str, gen: int) -> list[Reward]:
        """Read the reward lines again, enlarged, then match them to item names."""
        h, w = frame.shape[:2]
        panel = anchor.panel(self.layout, w, h)
        crop = frame[panel.y:panel.bottom, panel.x:panel.right]
        names = self._name_index(league, self._stale(gen))
        lines = ocr.recognize(crop, min(3.0, max(1.0, PANEL_TEXT_U / anchor.u))) if crop.size else []
        closer = detect.find_remnant(lines, self.layout, h)
        if closer is not None:
            anchor.u = closer.u                    # measured again from the clearer text
        cutoff = float(self.settings.get("rewards.match_cutoff", 0.8))
        rewards = detect.remnant_rewards(lines, names, cutoff, self._gem_index())
        for rw in rewards:                         # panel pixels -> frame pixels
            rw.rect = Rect(rw.rect.x + panel.x, rw.rect.y + panel.y, rw.rect.w, rw.rect.h)
        return rewards

    def _ritual(self, frame: np.ndarray, anchor: detect.Anchor, league: str,
                gen: int) -> tuple[list[Reward], Rect]:
        """Find the items in the grid and recognise each by its picture."""
        spec = self.layout.windows[RITUAL]
        grid = detect.refine_grid(frame, detect.ritual_grid(anchor, self.layout))
        u = grid.cell / float(spec["cell"])                    # the grid measures the scale best
        items = detect.ritual_items(frame, grid, detect.load_corners(self.layout),
                                    float(spec["corner"]), u)
        if not self._show_uniques():
            items = [it for it in items if not it.ornamented]     # omens and other stackables only
        if items:
            self._load_omen_icons(league, NAVY, self._stale(gen))
        if any(it.ornamented for it in items):
            self._load_unique_icons(league, self._stale(gen))
        rewards = []
        for it in items:
            r = it.rect
            img = frame[r.y:r.bottom, r.x:r.right].copy()
            cells = (max(1, round(r.w / grid.cell)), max(1, round(r.h / grid.cell)))
            known, score = self.icons.match(img, cells, it.ornamented)
            if (known and known.kind == "unique" and self._uniques() == IGNORE
                    and not self._is_wanted(known.name)):
                continue
            rw = Reward("", 1, r, icon=img, score=score)
            if known:
                rw.name, rw.kind, rw.base = known.name, known.kind, known.base
            rewards.append(rw)
        return rewards, grid.cell_rect(0, 0, grid.cols, grid.rows)

    def _names_only(self) -> bool:
        """Ritual windows show each item's name and nothing is priced (setting "rewards.names_only")."""
        return bool(self.settings.get("rewards.names_only", False))

    def _show_uniques(self) -> bool:
        """Whether uniques in Ritual windows get a tag: not ignored, or some may be wanted."""
        return self._uniques() != IGNORE or bool(self._wanted())

    def _uniques(self) -> str:
        if self._names_only():
            return IDENTIFY                        # names only: uniques are named like everything else
        mode = self.settings.get("rewards.uniques", DEFAULT_UNIQUES)
        return mode if mode in (IDENTIFY, PRICE, IGNORE) else DEFAULT_UNIQUES

    def _wanted(self) -> set[str]:
        """Normalised names on the wanted list (setting "rewards.wanted", one name per entry)."""
        names = self.settings.get("rewards.wanted", []) or []
        return {k for k in (detect.norm(n) for n in names if isinstance(n, str)) if k}

    def _is_wanted(self, name: str) -> bool:
        return bool(name) and detect.norm(name) in self._wanted()

    def _unpriced_unique(self, r: Reward) -> bool:
        """A unique shown by name only: identified, but price checking uniques is switched off."""
        return r.kind == "unique" and self._uniques() != PRICE

    def _gem_index(self) -> NameIndex:
        """Skill gem names from the trade data, for "Skill Level 20: <gem>" rewards."""
        if not self.data.gems:
            self.data.reload()
        if self._gems is None or len(self._gems) != len(self.data.gems):
            self._gems = NameIndex()
            for name in self.data.gems:
                self._gems.add(name, "gem")
        return self._gems

    def _name_index(self, league: str, cancelled) -> NameIndex:
        if self._names and self._names[0] == league and time.time() - self._names[1] < CACHE_SECONDS:
            return self._names[2]
        # Rune Remnant rewards are all exchange items: only poe.ninja's names (any it lists).
        idx = NameIndex()
        for name in pricing.ninja_names(self.ninja, league, cancelled):
            idx.add(name, "exchange")
        self._names = (league, time.time(), idx)
        return idx

    def _load_omen_icons(self, league: str, background: np.ndarray, cancelled):
        data = self.ninja.category(league, "Ritual", cancelled)
        cache = paths.app_data_dir() / "rewards_icons" / "ninja"
        for item in (data or {}).get("items", []):
            name, image = item.get("name"), item.get("image", "")
            if not name or not image or self.icons.has_ninja(name):
                continue
            file = cache / f"{item.get('id') or detect.norm(name).replace(' ', '_')}.png"
            try:
                png = file.read_bytes()
            except OSError:
                png = fetch_icon(image)
                if png:
                    try:
                        cache.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(png)
                    except OSError:
                        pass
            if png:
                self.icons.add_ninja(name, png, background)

    # ----- unique pictures from poe.ninja -----
    @staticmethod
    def _unique_icon_file(icon: str):
        return unique_icon_dir() / f"{hashlib.md5(icon.encode()).hexdigest()}.png"

    def _add_unique_icon(self, art, png: bytes) -> bool:
        spec = self.layout.windows[RITUAL]
        return self.icons.add_ninja_unique(art.name, art.base, png, art.cells, NAVY,
                                           detect.load_corners(self.layout),
                                           float(spec["corner"]) / float(spec["cell"]))

    def _load_unique_icons(self, league: str, cancelled):
        """Recognise uniques by poe.ninja's pictures: those already downloaded (worker thread)."""
        try:
            arts = unique_art(self.ninja, league, cancelled)
        except Cancelled:
            raise
        except Exception:
            return
        for art in arts:
            if cancelled():
                raise Cancelled()
            if self.icons.has_ninja_unique(art.name, art.base):
                continue
            try:
                png = self._unique_icon_file(art.icon).read_bytes()
            except OSError:
                continue                           # not downloaded yet (see below)
            self._add_unique_icon(art, png)

    def _download_unique_icons(self, league: str):
        """Fetch the unique pictures not on disk yet, one at a time in the background, so the
        next Ritual window knows them. Items not recognised meanwhile are hovered as before."""
        if self._downloading:
            return
        self._downloading = True

        def job():
            try:
                arts = unique_art(self.ninja, league, lambda: self._closing)
                folder = unique_icon_dir()
                for art in arts:
                    if self._closing:
                        return
                    file = self._unique_icon_file(art.icon)
                    if file.exists():
                        continue
                    png = fetch_icon(art.icon)
                    if not png:
                        continue
                    try:
                        folder.mkdir(parents=True, exist_ok=True)
                        file.write_bytes(png)
                    except OSError:
                        pass
                    self._add_unique_icon(art, png)
            except Exception:
                pass                               # try again on the next hotkey press
            finally:
                self._downloading = False

        self._icon_pool.start(job)

    def _save_debug(self, frame, lines, anchor):
        folder = paths.app_data_dir() / "rewards_debug"
        try:
            folder.mkdir(exist_ok=True)
            capture.save(frame, folder / "capture.png")
            (folder / "ocr.json").write_text(json.dumps({
                "frame": [int(frame.shape[1]), int(frame.shape[0])],
                "anchor": None if anchor is None else {"kind": anchor.kind, "u": anchor.u,
                                                       "title": anchor.title.text},
                "lines": [{"text": l.text, "rect": [l.rect.x, l.rect.y, l.rect.w, l.rect.h],
                           "height": l.height} for l in lines]}, indent=1), encoding="utf-8")
        except OSError:
            pass

    # ----- showing results (GUI thread) -----
    def _on_analysed(self, gen: int, result: Analysis | None, error: str):
        if gen != self._gen:
            return
        self.toast.hide()
        if result is None:
            self.toast.show_message(error or NOT_FOUND)
            return
        if not result.rewards:
            self.toast.show_message(f"Found the {TITLES[result.kind]} window but no rewards in it.")
            return
        self._analysis = result
        spec = self.layout.windows[result.kind]
        unknown = [i for i, r in enumerate(result.rewards) if not r.name and r.icon is not None]
        if unknown and not self.settings.get("rewards.hover_learn", True):
            for i in unknown:
                result.rewards[i].extra["why"] = (
                    "Not recognised from its picture, and learning new items (hover and copy) is "
                    "switched off in the Reward Prices settings.")
        else:
            self._learn_queue = unknown               # hovered and copied one by one below
        self.overlay.show_on(self._game, result.anchor.u, spec.get("label", "right"))
        self._refresh_tags()
        timeout = int(self.settings.get("rewards.timeout", DEFAULT_TIMEOUT))
        if timeout:
            self._timeout.start(timeout * 1000)
        self._watch, self._changed = [], 0
        if self._frame is not None:
            h, w = self._frame.shape[:2]
            self._watch = [(r, self._frame[r.y:r.bottom, r.x:r.right].copy())
                           for r in detect.watch_areas(result.anchor, self.layout, w, h)]
            self._frame = None
        self._focus.start()
        self._hover.start()
        for i, r in enumerate(result.rewards):
            if r.name:
                self._price(gen, i, r)
        if self._learn_queue:
            self._cursor = gamewindow.cursor_pos()
            QTimer.singleShot(0, lambda: self._learn_next(gen))

    def _price(self, gen: int, i: int, r: Reward):
        if self._unpriced_unique(r):
            return                                 # identified only: no trade search
        if self._names_only() and self._analysis is not None and self._analysis.kind == RITUAL:
            return                                 # names only: nothing is priced
        league = self.league()
        ninja_only = self._analysis is not None and self._analysis.kind == REMNANT

        def work():
            stale = self._stale(gen)
            if r.kind == "gem":                    # "Skill Level 20: <gem>": a gem on the trade site
                return pricing.trade_price(self.rates, league, r.name, cancelled=stale,
                                           query=pricing.gem_query(r.name, r.extra.get("level", 1)))
            if ninja_only:                         # other Rune Remnant rewards: poe.ninja only
                p = pricing.ninja_price(self.ninja, self.rates, league, r.name, "", stale)
                return p or pricing.Price(None, "ninja", "not on poe.ninja")
            if r.kind == "exchange":
                p = pricing.ninja_price(self.ninja, self.rates, league, r.name, "", stale)
                return p or pricing.trade_price(self.rates, league, r.name, unique=False, cancelled=stale)
            if r.kind == "unique":                 # Ritual uniques: poe.ninja only
                p = pricing.ninja_unique_price(self.ninja, league, r.name, r.base, stale)
                return p or pricing.Price(None, "ninja", "not on poe.ninja")
            return pricing.trade_price(self.rates, league, r.name, r.base, cancelled=stale)

        self._run(work, lambda p, e: self.signals.priced.emit(gen, i, p, e))

    def _on_priced(self, gen: int, i: int, price, error: str):
        if gen != self._gen:
            return
        self._prices[i] = price if price is not None else pricing.Price(None, "", error)
        self._refresh_tags()

    def _on_rate(self, gen: int, divine):
        if gen == self._gen and divine:
            self._divine = divine
            self._refresh_tags()

    def _refresh_tags(self):
        a = self._analysis
        if a is None:
            return
        values = {i: p.exalted * a.rewards[i].count for i, p in self._prices.items()
                  if p.exalted is not None}
        best = max(values, key=values.get) if len(values) > 1 else None
        tags = []
        names_only = a.kind == RITUAL and self._names_only()
        for i, r in enumerate(a.rewards):
            if r.extra.get("skipped"):
                continue
            p = self._prices.get(i)
            # Remnant names are already on screen beside the tag; Ritual pictures aren't labelled.
            name = r.name if a.kind == RITUAL else ""
            reason = ""
            if not r.name:
                text, sub = ("…" if i in self._learn_queue else "?"), "unknown item"
                if text == "?":
                    reason = r.extra.get("why") or "Not recognised from its picture."
            elif names_only:
                text, sub = r.name, ""
            elif self._unpriced_unique(r):
                text, sub, reason = r.name, "unique · not priced", NOT_PRICED
            elif p is None:
                text, sub = "…", name
            elif p.exalted is None:
                text, sub = "?", p.note or "no price"
                reason = self._no_price_reason(r, p)
            else:
                text = pricing.fmt_price(values[i], self._divine)
                each = f"{pricing.fmt_price(p.exalted, self._divine)} each" if r.count > 1 else ""
                age = pricing.fmt_age(p)
                sub = " · ".join(s for s in (name, each, age) if s)
                if age:
                    reason = self._old_price_note(p)
            wanted = self._is_wanted(r.name)
            if wanted:
                text = f"★ {text}"
            tags.append(Tag(r.rect, text, p.source if p else "", sub, i == best, wanted,
                            names_only and bool(r.name), reason))
        self.overlay.set_tags(tags)

    @staticmethod
    def _old_price_note(p: pricing.Price) -> str:
        days = max(1, int(pricing.age_seconds(p) // 86400))
        when = "a day" if days == 1 else f"{days} days"
        return (f"This trade price was fetched over {when} ago and comes from MultiTool's cache "
                "(trade prices are fetched again after two days). Clear cached trade prices in the "
                "Reward Prices settings to fetch it now.")

    def _no_price_reason(self, r: Reward, p: pricing.Price) -> str:
        """Why a reward has no price, for its tag's hover box."""
        why = self._no_price_why(r, p)
        return f"{why}\n\n{self._old_price_note(p)}" if pricing.is_stale(p) else why

    def _no_price_why(self, r: Reward, p: pricing.Price) -> str:
        what = r.name + (f" (level {r.extra['level']})" if r.kind == "gem" else "")
        if r.kind == "unique" and r.base and r.base != r.name:
            what += f", {r.base}"
        where = {"ninja": "poe.ninja", "trade": "the trade site"}.get(p.source, "")
        league = self.league()
        if r.extra.get("unidentified"):
            return (f"The game copied this unique unidentified, so only its base type ({r.name}) "
                    f"is known, and poe.ninja has no unique by that name to price.")
        note = p.note or "no price"
        if note == "no listings":
            return f"Nobody is selling {what} on {where} in {league} right now."
        if note == "no priced listings":
            return f"{what} is listed on {where} in {league}, but no listing has a price MultiTool can convert."
        if note == "not on poe.ninja":
            return f"poe.ninja has no price for {what} in {league}."
        return f"Couldn't price {what}: {note}"

    def _check_hover(self):
        """Show the reason of a "?" tag while the cursor is over it."""
        game = self._game
        if not self.overlay.isVisible() or game is None or self._learn_queue:
            return
        cursor = gamewindow.cursor_pos()
        if cursor is None:
            self.overlay.hover_at(None, None)
        else:
            self.overlay.hover_at(cursor[0] - game.x, cursor[1] - game.y)

    def _check_focus(self):
        """Hide the tags once they no longer belong to what is on screen: the game lost focus, or
        the reward window closed or changed (rerolled, an item bought)."""
        if not self.overlay.isVisible() or self._learn_queue:
            return
        if not sendkeys.game_is_foreground():
            self.clear()
            return
        if self._window_changed():
            self._changed += 1
            if self._changed >= CHANGED_POLLS:
                self.clear()
        else:
            self._changed = 0

    def _window_changed(self) -> bool:
        a, game = self._analysis, self._game
        if not self._watch or a is None or game is None:
            return False
        cursor = gamewindow.cursor_pos()
        if cursor and a.area is not None and a.area.contains(cursor[0] - game.x, cursor[1] - game.y):
            return False                # an item's tooltip may cover the window: wait
        x0 = min(r.x for r, _ in self._watch)
        y0 = min(r.y for r, _ in self._watch)
        box = Rect(x0, y0, max(r.right for r, _ in self._watch) - x0,
                   max(r.bottom for r, _ in self._watch) - y0)
        try:
            now = capture.grab(Rect(game.x + box.x, game.y + box.y, box.w, box.h))
        except capture.CaptureError:
            return False
        return any(detect.looks_changed(before, now[r.y - y0:r.bottom - y0, r.x - x0:r.right - x0], a.anchor.u)
                   for r, before in self._watch)

    # ----- learning unknown Ritual pictures: hover + copy -----
    def _learn_next(self, gen: int):
        if gen != self._gen:
            return
        if not self._learn_queue or not sendkeys.game_is_foreground():
            for i in self._learn_queue:
                self._analysis.rewards[i].extra["why"] = (
                    "Not recognised from its picture. MultiTool couldn't hover it to learn what it "
                    "is because the game lost focus; press the hotkey again to retry.")
            self._learn_queue.clear()
            self._restore_cursor()
            self._refresh_tags()
            return
        r = self._analysis.rewards[self._learn_queue[0]]
        gamewindow.set_cursor(self._game.x + r.rect.x + r.rect.w // 2, self._game.y + r.rect.y + r.rect.h // 2)
        QTimer.singleShot(HOVER_MS, lambda: self._copy_hovered(gen))

    def _copy_hovered(self, gen: int):
        if gen != self._gen:
            return
        self.copier.copy(lambda text: self._learned(gen, text), lambda e: self._learned(gen, "", e))

    def _learned(self, gen: int, text: str, error: str = ""):
        if gen != self._gen or not self._learn_queue:
            return
        i = self._learn_queue.pop(0)
        r = self._analysis.rewards[i]
        item = parse(text, self.data.find_base) if text else None
        if not text:
            r.extra["why"] = ("Not recognised from its picture, and the game didn't copy the item "
                              f"when MultiTool hovered it and pressed Ctrl+Alt+C ({error or 'nothing copied'}).")
        elif item is None or not (item.name or item.base):
            r.extra["why"] = ("Not recognised from its picture, and the text the game copied for it "
                              "wasn't an item MultiTool could read.")
        if (item is not None and item.rarity == "Unique" and self._uniques() == IGNORE
                and not self._is_wanted(item.name)):
            r.extra["skipped"] = True              # uniques are switched off: no tag
            item = None
        if item is not None and (item.name or item.base):
            unique = item.rarity == "Unique"
            r.name = item.name if unique and item.name else (item.name or item.base)
            r.kind, r.base = ("unique", item.base) if unique else ("exchange", "")
            unidentified = unique and any(ln.strip() == "Unidentified" for ln in text.splitlines())
            if unidentified:
                r.extra["unidentified"] = True     # only the base type is known: don't learn it
            else:
                try:
                    self.icons.learn(r.icon, r.name, r.kind, r.base)
                except OSError:
                    pass
            self._price(gen, i, r)
        self._refresh_tags()
        self._learn_next(gen)

    def _restore_cursor(self):
        if self._cursor is not None:
            gamewindow.set_cursor(*self._cursor)
            self._cursor = None

    # ----- main window page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        desc = QLabel(self.description)
        desc.setWordWrap(True)
        lay.addWidget(desc)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)
        lay.addStretch(1)
        self._page = w
        self._update_hint()
        self.settings.changed.connect(lambda k: k == "hotkeys.rewards_check" and self._update_hint())
        return w

    def _update_hint(self):
        hk = self.settings.get("hotkeys.rewards_check") or "(no hotkey set)"
        self.hint.setText(
            f"<b>How to use:</b> open a Ritual window or a Rune Remnant reward window and press "
            f"<b>{hk}</b>. Press it again (or leave the game) to hide the prices.<br>"
            "The first time a Ritual item is seen, MultiTool briefly moves the mouse over it and copies "
            "it (Ctrl+Alt+C) to learn what it is; after that it is recognised from its picture. Omens and "
            "most uniques are recognised from poe.ninja's pictures without a hover (unique pictures are "
            "downloaded in the background the first time, so they help from the next window on).<br>"
            "Prices use the league chosen for Price Check. Blue tags come from poe.ninja, gold tags "
            "from the trade site, and the green tag marks the most valuable reward. Uniques and omens on "
            "your Wanted list (in the settings) get a pink ★ tag. To just see what each Ritual item is, "
            "switch on \"show item names only\" in the settings.<br>"
            "Trade prices are remembered for two days to stay under the trade site's rate limits; a tag "
            "marked \"1d old\" shows a remembered price fetched more than a day ago.")

    def settings_widget(self) -> QWidget | None:
        box = QGroupBox("Reward prices")
        form = QFormLayout(box)
        timeout = QComboBox()
        for s in TIMEOUTS:
            timeout.addItem("until hidden" if s == 0 else f"{s} seconds", s)
        timeout.setCurrentIndex(max(0, timeout.findData(int(self.settings.get("rewards.timeout", DEFAULT_TIMEOUT)))))
        timeout.currentIndexChanged.connect(lambda: self.settings.set("rewards.timeout", timeout.currentData()))
        form.addRow("Show prices for", timeout)
        learn = QCheckBox("Hover and copy Ritual items it doesn't recognise yet")
        learn.setChecked(bool(self.settings.get("rewards.hover_learn", True)))
        learn.toggled.connect(lambda v: self.settings.set("rewards.hover_learn", v))
        form.addRow(learn)
        uniques = QComboBox()
        for mode, text in UNIQUE_MODES:
            uniques.addItem(text, mode)
        mode = self.settings.get("rewards.uniques", DEFAULT_UNIQUES)
        uniques.setCurrentIndex(max(0, uniques.findData(mode if mode in (IDENTIFY, PRICE, IGNORE)
                                                        else DEFAULT_UNIQUES)))
        uniques.currentIndexChanged.connect(lambda: self.settings.set("rewards.uniques", uniques.currentData()))
        form.addRow("Uniques in Ritual windows", uniques)
        names = QCheckBox("Ritual windows: show item names only, no prices")
        names.setToolTip("Every item, uniques included, gets its name under it and nothing is price "
                         "checked. Items on the Wanted list are still highlighted.")
        names.setChecked(self._names_only())
        uniques.setEnabled(not names.isChecked())

        def set_names(v):
            self.settings.set("rewards.names_only", v)
            uniques.setEnabled(not v)

        names.toggled.connect(set_names)
        form.addRow(names)
        wanted = QPlainTextEdit()
        wanted.setPlaceholderText("One unique or omen name per line")
        wanted.setFixedHeight(90)
        wanted.setPlainText("\n".join(self.settings.get("rewards.wanted", []) or []))
        wanted.textChanged.connect(lambda: self.settings.set(
            "rewards.wanted", [ln.strip() for ln in wanted.toPlainText().splitlines() if ln.strip()]))
        form.addRow("Wanted (highlighted in Ritual windows)", wanted)
        debug = QCheckBox("Save the last capture and the text read from it (for troubleshooting)")
        debug.setChecked(bool(self.settings.get("rewards.save_debug", False)))
        debug.toggled.connect(lambda v: self.settings.set("rewards.save_debug", v))
        form.addRow(debug)
        forget = QPushButton()

        def label():
            forget.setText(f"Forget learned Ritual items ({self.icons.learned_count})")

        def clear():
            self.icons.clear_learned()
            label()

        label()
        forget.clicked.connect(clear)
        form.addRow(forget)
        cached = QPushButton()

        def cached_label():
            cached.setText(f"Clear cached trade prices ({len(pricing.TRADE_CACHE)})")

        def clear_cached():
            pricing.TRADE_CACHE.clear()
            cached_label()

        cached_label()
        cached.clicked.connect(clear_cached)
        form.addRow(cached)
        return box
