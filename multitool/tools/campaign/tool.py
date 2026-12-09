"""Campaign overlay tool: wires log events, guide, progress and the overlay."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QFormLayout, QGroupBox, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout, QWidget)

from multitool.core import paths
from multitool.core.logparse import act_from_area_code
from multitool.tools.base import HotkeyAction, Tool

from . import guide as guide_mod
from . import scraper
from .layout import LayoutOverlay
from .overlay import CampaignOverlay
from .progress import Progress
from .tracker import Tracker
from .xp_zones import XpZones


class _Relay(QObject):
    """Lives on the UI thread; emitting from the worker thread delivers results there (queued)."""
    done = Signal(object, str)  # guide dict or None, error message


def _run_update(relay: _Relay):
    try:
        data, error = scraper.build_guide(), ""
    except Exception as e:  # network errors, layout changes, validation
        data, error = None, str(e)
    relay.done.emit(data, error)


class CampaignTool(Tool):
    id = "campaign"
    name = "Campaign Overlay"
    description = ("Two overlay windows: a checklist of leveling-guide steps (with the minimum level "
                   "that avoids an XP penalty) and a layout guide with zone maps and navigation tips.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.game = self.settings.get("game")
        self.guide = None
        self.tracker: Tracker | None = None
        self.progress: Progress | None = None
        self.char_name = ""
        self.char_level: int | None = None
        self.live_zone: str | None = None
        self.live_act: int | None = None
        self.live_area_level = 0
        self.live_section: int | None = None
        self.overlay = CampaignOverlay(self)
        self.layout = LayoutOverlay(self)
        self._page: QWidget | None = None
        self._update_thread: threading.Thread | None = None
        self._relay = _Relay()
        self._relay.done.connect(self._on_update_done)
        self._rendered_index: int | None = None

        ctx.log.zone_entered.connect(self.on_zone_entered)
        ctx.log.character_changed.connect(self.on_character)
        ctx.log.status_changed.connect(lambda _: self._update_page())
        self.settings.changed.connect(self._on_setting)
        self.load_game(self.game)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("campaign_toggle", "Show / hide campaign overlay", self.overlay.toggle_visible),
                HotkeyAction("layout_toggle", "Show / hide campaign layout guide", self.layout.toggle_visible),
                HotkeyAction("campaign_lock", "Lock / unlock campaign overlay", self.overlay.toggle_lock)]

    def on_game_changed(self, game: str):
        self.load_game(game)

    def shutdown(self):
        if self.progress and self.tracker:
            self.progress.cursor = self.tracker.cursor
            self.progress.save()

    # ----- state -----
    def load_game(self, game: str):
        self.game = game
        self.guide = guide_mod.load(game)
        self.xp_zones = XpZones.load(game)
        self._open_profile()
        self.refresh()

    def _profile_name(self) -> str:
        return self.settings.get("campaign.profile") or self.char_name or "default"

    def _open_profile(self):
        if self.progress and self.tracker:
            self.progress.cursor = self.tracker.cursor
            self.progress.save()
        self.progress = Progress(self.game, self._profile_name())
        self.tracker = Tracker(self.guide, self.progress.is_done, self.progress.cursor) if self.guide else None
        self._reenter_live_zone()

    def _reenter_live_zone(self):
        """Point the (new) tracker at the zone the character is in, keeping its act."""
        self.live_section = None
        if self.tracker and self.live_zone:
            sec = self.tracker.enter_zone(self.live_zone, self.live_act)
            self.live_section = sec.index if sec else None

    def known_profiles(self) -> list[str]:
        names = set(Progress.profiles(self.game))
        if self.char_name:
            names.add(self.char_name)
        return sorted(names)

    def set_profile(self, name: str):
        self.settings.set("campaign.profile", name)
        self._open_profile()
        self.refresh()

    # ----- log events -----
    def on_character(self, char: str, _cls: str, level: int, _backfill: bool):
        changed = char != self.char_name
        # Level 0: switched to by a death or chat line before this character was seen levelling.
        self.char_name, self.char_level = char, level or None
        if changed and not self.settings.get("campaign.profile"):
            self._open_profile()
        self.refresh()

    def on_zone_entered(self, name: str, code: str, level: int, _backfill: bool):
        self.live_zone = name
        self.live_area_level = level
        self.live_act = act_from_area_code(code)
        if self.tracker:
            sec = self.tracker.enter_zone(name, self.live_act)
            self.live_section = sec.index if sec else None
            self.progress.cursor = self.tracker.cursor
            self.progress.save()
        self.refresh()

    # ----- user actions (from overlay) -----
    def navigate(self, delta: int):
        if self.tracker:
            self.tracker.step(delta)
            self._after_nav()

    def jump(self, index: int):
        if self.tracker:
            self.tracker.go_to(index)
            self._after_nav()

    def _after_nav(self):
        self.progress.cursor = self.tracker.cursor
        self.progress.save()
        self.refresh()

    def set_step_done(self, step_id: str, done: bool):
        self.progress.set_done(step_id, done)
        self.refresh()

    def complete_current(self):
        if not self.tracker:
            return
        for st in self.tracker.current.steps:
            self.progress.done.add(st.id)
        self.progress.save()
        self.refresh()

    def confirm_reset(self):
        if not self.tracker:
            return
        r = QMessageBox.question(None, "Reset progress",
                                 f"Clear all checked steps for profile “{self.progress.profile}”?")
        if r == QMessageBox.Yes:
            self.progress.reset()
            self.tracker.cursor = 0
            self.refresh()

    def open_settings(self):
        self.ctx.show_settings()

    # ----- rendering -----
    def _act_done(self, act: int) -> tuple[int, int]:
        steps = [st for s in self.guide.sections if s.act == act for st in s.steps]
        return sum(1 for st in steps if self.progress.is_done(st.id)), len(steps)

    def refresh(self):
        ov = self.overlay
        if not self.guide or not self.tracker:
            game_name = paths.GAMES.get(self.game, self.game)
            ov.show_message("Campaign guide",
                            f"No campaign guide is available for {game_name} yet.\n\n"
                            "Switch the game in MultiTool settings to use the PoE2 guide.")
            self._update_page()
            return
        sec = self.tracker.current
        on_live = self.live_section == sec.index and self.live_area_level > 0
        area = self.live_area_level if on_live else sec.level_max
        nxt = self.tracker.next_section()
        sb = ov.scroll.verticalScrollBar().value()
        # Sub-areas not in the step guide (e.g. Tomb of the Consort) still get XP info.
        xp_zone = self.tracker.off_guide_zone or sec.zone
        zone_xp = self.xp_zones.lookup(xp_zone, sec.act)
        self.layout.show_zone(xp_zone, sec.act)
        is_act_end = nxt is None or nxt.act != sec.act
        ov.render(sec, area_level=area, area_from_log=on_live, xp_zone=xp_zone, zone_xp=zone_xp,
                  act_end_note=self.xp_zones.end_note(sec.act) if is_act_end else "",
                  char_name=self.char_name, char_level=self.char_level,
                  off_guide=self.tracker.off_guide_zone, next_title=nxt.title if nxt else None,
                  act_done=self._act_done(sec.act))
        if self._rendered_index == sec.index:
            QTimer.singleShot(0, lambda: ov.scroll.verticalScrollBar().setValue(sb))
        self._rendered_index = sec.index
        self._update_page()

    def _on_setting(self, key: str):
        if key == "campaign.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
            self.layout.set_opacity(float(self.settings.get(key)))

    # ----- main-window page -----
    def page(self) -> QWidget:
        if self._page is None:
            w = QWidget()
            lay = QVBoxLayout(w)
            title = QLabel(f"<h2>{self.name}</h2><p>{self.description}</p>")
            title.setWordWrap(True)
            lay.addWidget(title)
            self._status = QLabel()
            self._status.setWordWrap(True)
            self._status.setTextFormat(Qt.RichText)
            lay.addWidget(self._status)
            row = QHBoxLayout()
            b = QPushButton("Show / hide overlay")
            b.clicked.connect(self.overlay.toggle_visible)
            row.addWidget(b)
            b2 = QPushButton("Show / hide layout guide")
            b2.clicked.connect(self.layout.toggle_visible)
            row.addWidget(b2)
            row.addStretch(1)
            lay.addLayout(row)
            tip = QLabel("<p style='color:gray'>Tip: run the game in <b>Windowed</b> or "
                         "<b>Windowed Fullscreen</b> mode. Overlays can't draw over exclusive fullscreen.</p>")
            tip.setWordWrap(True)
            lay.addWidget(tip)
            lay.addStretch(1)
            self._page = w
        self._update_page()
        return self._page

    def _update_page(self):
        if self._page is None:
            return
        hk = self.settings.get("hotkeys.campaign_toggle") or "(not set)"
        hk2 = self.settings.get("hotkeys.layout_toggle") or "(not set)"
        sec = self.tracker.current.title if self.tracker else "—"
        char = (f"{self.char_name} (level {self.char_level or '?'})" if self.char_name
                else "not seen yet")
        self._status.setText(
            f"<b>Hotkeys:</b> checklist {hk}, layout guide {hk2}<br><b>Game log:</b> {self.ctx.log.status}<br>"
            f"<b>Current zone:</b> {self.live_zone or 'unknown'}<br>"
            f"<b>Guide section:</b> {sec}<br><b>Character:</b> {char}<br>"
            f"<b>Progress profile:</b> {self.progress.profile if self.progress else '—'}")

    # ----- settings section -----
    def settings_widget(self) -> QWidget:
        box = QGroupBox("Campaign overlay")
        form = QFormLayout(box)
        form.addRow("Overlay opacity", self.opacity_slider("campaign", 0.92))

        row = QHBoxLayout()
        self._update_btn = QPushButton("Update guide from website")
        self._update_btn.clicked.connect(self.update_guide)
        self._update_status = QLabel(self._guide_source_text())
        self._update_status.setWordWrap(True)
        row.addWidget(self._update_btn)
        row.addWidget(self._update_status, 1)
        form.addRow("PoE2 guide", row)
        return box

    def _guide_source_text(self) -> str:
        p = guide_mod.user_guide_path("poe2")
        return "Using downloaded copy." if p.exists() else "Using bundled copy."

    def update_guide(self):
        if self._update_thread is not None:
            return
        self._update_btn.setEnabled(False)
        self._update_status.setText("Downloading…")
        # A daemon thread: quitting mid-download just drops it (a running QThread would abort Qt).
        self._update_thread = threading.Thread(target=_run_update, args=(self._relay,), daemon=True)
        self._update_thread.start()

    def _on_update_done(self, data, error: str):
        self._update_thread = None
        self._update_btn.setEnabled(True)
        if data is None:
            self._update_status.setText(f"Update failed, kept existing guide: {error}")
            return
        try:
            guide_mod.save_user_guide("poe2", data)
        except OSError as e:
            self._update_status.setText(f"Downloaded, but couldn't save the guide: {e}")
            return
        n = len(data["sections"])
        self._update_status.setText(f"Updated: {n} zones. Using downloaded copy.")
        if self.game == "poe2":
            cursor = self.tracker.cursor if self.tracker else 0
            self.guide = guide_mod.load("poe2")
            self.tracker = Tracker(self.guide, self.progress.is_done, cursor) if self.guide else None
            self._reenter_live_zone()      # section indexes may differ in the new guide
            self.refresh()
