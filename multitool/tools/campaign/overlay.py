"""The campaign overlay window: frameless, always on top, movable, resizable."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea,
                               QSizeGrip, QToolButton, QVBoxLayout, QWidget)

from . import xp
from .richtext import to_qt_html

if TYPE_CHECKING:
    from .guide import Item, Section
    from .tool import CampaignTool
    from .xp_zones import ZoneXpInfo

NOTE_STYLE = {
    "cue": ("#1e2a36", "#7fc8ff"),
    "tip": ("#232323", "#b8bec6"),
    "change": ("#2c2616", "#f2d27a"),
    "warning": ("#341c1c", "#ff8f80"),
    "league": ("#24183a", "#c79bff"),
}

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 235); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 15px; font-weight: 600; color: #f2d27a; }
#Sub { color: #8a8f98; font-size: 11px; }
#XpBox { border-radius: 5px; padding: 4px 8px; }
#Footer { color: #8a8f98; font-size: 11px; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 2px 5px; font-size: 13px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QToolButton:checked { color: #f2d27a; }
QCheckBox::indicator { width: 15px; height: 15px; }
QScrollArea, #Steps { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
"""


class _StepRow(QWidget):
    toggled = Signal(str, bool)

    def __init__(self, item: "Item", done: bool, parent=None):
        super().__init__(parent)
        self.item = item
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(6)
        self.box = QCheckBox()
        self.box.setChecked(done)
        self.box.setFocusPolicy(Qt.NoFocus)
        self.box.toggled.connect(self._on_toggle)
        self.label = QLabel(to_qt_html(item.html))
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.RichText)
        self.label.setCursor(Qt.PointingHandCursor)
        lay.addWidget(self.box, 0, Qt.AlignTop)
        lay.addWidget(self.label, 1)
        self._apply_style(done)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.box.toggle()

    def _on_toggle(self, checked: bool):
        self._apply_style(checked)
        self.toggled.emit(self.item.id, checked)

    def _apply_style(self, done: bool):
        if done:
            self.label.setStyleSheet("color:#6b7079; text-decoration: line-through;")
        elif self.item.optional:
            self.label.setStyleSheet("color:#9aa1ab;")
        else:
            self.label.setStyleSheet("")


class _NoteRow(QLabel):
    def __init__(self, item: "Item", parent=None):
        super().__init__(to_qt_html(item.html), parent)
        bg, accent = NOTE_STYLE.get(item.note, NOTE_STYLE["tip"])
        self.setWordWrap(True)
        self.setTextFormat(Qt.RichText)
        self.setStyleSheet(f"background:{bg}; border-left:3px solid {accent}; padding:4px 6px;"
                           " border-radius:3px; font-size:11px; color:#c9ced6;")


class _DragHeader(QWidget):
    def __init__(self, overlay: "CampaignOverlay"):
        super().__init__(overlay)
        self.overlay = overlay
        self._drag: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.overlay.locked:
            self._drag = e.globalPosition().toPoint() - self.overlay.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.overlay.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.overlay.geometry_changed()


class CampaignOverlay(QWidget):
    def __init__(self, tool: "CampaignTool"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Campaign Overlay")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(260, 180)
        self.locked = bool(self.settings.get("campaign.locked"))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        # Header
        self.header = _DragHeader(self)
        self.header.setCursor(Qt.SizeAllCursor)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel(objectName="Title")
        self.title.setWordWrap(True)
        self.sub = QLabel(objectName="Sub")
        self.sub.setWordWrap(True)
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.prev_btn = self._btn("◀", "Previous zone in guide", lambda: tool.navigate(-1))
        self.next_btn = self._btn("▶", "Next zone in guide", lambda: tool.navigate(1))
        self.menu_btn = self._btn("☰", "Options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.lock_btn.setCheckable(True)
        self.close_btn = self._btn("✕", "Hide overlay (hotkey shows it again)", self.hide)
        for b in (self.prev_btn, self.next_btn, self.menu_btn, self.lock_btn, self.close_btn):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        # XP panel
        self.xp_box = QLabel(objectName="XpBox")
        self.xp_box.setTextFormat(Qt.RichText)
        self.xp_box.setWordWrap(True)
        root.addWidget(self.xp_box)
        self.xp_badge = QLabel()
        self.xp_badge.setWordWrap(True)
        self.xp_badge.setTextFormat(Qt.RichText)
        root.addWidget(self.xp_badge)

        # Steps
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.steps_host = QWidget(objectName="Steps")
        self.steps_layout = QVBoxLayout(self.steps_host)
        self.steps_layout.setContentsMargins(0, 0, 4, 0)
        self.steps_layout.setSpacing(3)
        self.scroll.setWidget(self.steps_host)
        root.addWidget(self.scroll, 1)

        # Footer
        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.footer = QLabel(objectName="Footer")
        self.footer.setWordWrap(True)
        foot.addWidget(self.footer, 1)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_geometry)
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("campaign.opacity", 0.92)))
        self._apply_lock()

    # ----- helpers -----
    def _btn(self, text, tip, slot=None) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.ArrowCursor)
        if slot:
            b.clicked.connect(slot)
        return b

    def _restore_geometry(self):
        geo = self.settings.get("campaign.geometry")
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        self.setGeometry(screen.right() - 400, screen.top() + 120, 360, 460)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("campaign.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set("campaign.locked", self.locked)
        self._apply_lock()

    def _apply_lock(self):
        self.lock_btn.setChecked(self.locked)
        self.lock_btn.setText("🔒" if self.locked else "🔓")
        self.grip.setVisible(not self.locked)
        self.header.setCursor(Qt.ArrowCursor if self.locked else Qt.SizeAllCursor)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.show()
            self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    # ----- menu -----
    def _toggle_opt(self, key: str, checked: bool):
        self.settings.set(f"campaign.{key}", checked)
        self.tool.refresh()

    def _build_menu(self):
        m = self.menu
        m.clear()
        for key, label in (("hide_optional", "Hide optional steps (Alt run)"),
                           ("hide_done", "Hide completed steps"),
                           ("show_cues", "Show visual cues"),
                           ("show_notes", "Show tips && notes")):
            a = QAction(label, m, checkable=True)
            a.setChecked(bool(self.settings.get(f"campaign.{key}")))
            a.toggled.connect(lambda c, k=key: self._toggle_opt(k, c))
            m.addAction(a)
        m.addSeparator()

        guide = self.tool.guide
        if guide:
            jump = m.addMenu("Jump to zone")
            for act, act_name in guide.acts():
                sub = jump.addMenu(act_name)
                for s in guide.sections:
                    if s.act != act:
                        continue
                    done = self.tool.tracker.section_complete(s) if self.tool.tracker else False
                    a = sub.addAction(("✓ " if done else "   ") + s.title)
                    if self.tool.tracker and s.index == self.tool.tracker.cursor:
                        f = a.font()
                        f.setBold(True)
                        a.setFont(f)
                    a.triggered.connect(lambda _=False, i=s.index: self.tool.jump(i))

        prof = m.addMenu("Progress profile")
        group = QActionGroup(prof)
        auto = prof.addAction("Follow character from game log", )
        auto.setCheckable(True)
        auto.setChecked(not self.settings.get("campaign.profile"))
        auto.triggered.connect(lambda: self.tool.set_profile(""))
        group.addAction(auto)
        prof.addSeparator()
        for name in self.tool.known_profiles():
            a = prof.addAction(name)
            a.setCheckable(True)
            a.setChecked(self.settings.get("campaign.profile") == name)
            a.triggered.connect(lambda _=False, n=name: self.tool.set_profile(n))
            group.addAction(a)
        m.addAction("Mark this zone complete", self.tool.complete_current)
        m.addAction("Reset progress for this profile…", self.tool.confirm_reset)
        m.addSeparator()
        m.addAction("Show / hide layout guide", self.tool.layout.toggle_visible)
        m.addAction("Open MultiTool settings", self.tool.open_settings)

    # ----- content -----
    def show_message(self, title: str, text: str):
        self.title.setText(title)
        self.sub.setText("")
        self.xp_box.hide()
        self.xp_badge.hide()
        self._clear_steps()
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        self.steps_layout.addWidget(lbl)
        self.steps_layout.addStretch(1)
        self.footer.setText("")

    def _clear_steps(self):
        while self.steps_layout.count():
            it = self.steps_layout.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()

    def render(self, section: "Section", *, area_level: int | None, area_from_log: bool,
               xp_zone: str = "", zone_xp: "ZoneXpInfo | None" = None, act_end_note: str = "",
               char_name: str, char_level: int | None, off_guide: str | None,
               next_title: str | None, act_done: tuple[int, int]):
        self.title.setText(section.title)
        bits = [section.act_name]
        if section.tags:
            bits.append(" · ".join(section.tags))
        if section.level_min is not None:
            lv = (f"Lvl {section.level_min}" if section.level_min == section.level_max
                  else f"Lvl {section.level_min}–{section.level_max}")
            bits.append(lv + (" (prev. zone)" if section.guide_level_inherited else ""))
        if off_guide:
            bits.append(f"<span style='color:#e8b45a'>You are in {off_guide} (not in guide)</span>")
        self.sub.setText("  ·  ".join(bits))
        self.sub.setTextFormat(Qt.RichText)

        self._render_xp(area_level, area_from_log, char_name, char_level)
        self._render_badge(xp_zone, zone_xp, act_end_note, char_level)

        self._clear_steps()
        s = self.settings
        hide_opt, hide_done = s.get("campaign.hide_optional"), s.get("campaign.hide_done")
        show_cues, show_notes = s.get("campaign.show_cues"), s.get("campaign.show_notes")
        shown = 0
        for item in section.items:
            if item.kind == "note":
                if (item.note == "cue" and not show_cues) or (item.note != "cue" and not show_notes):
                    continue
                self.steps_layout.addWidget(_NoteRow(item))
                continue
            done = self.tool.progress.is_done(item.id)
            if (hide_opt and item.optional) or (hide_done and done):
                continue
            row = _StepRow(item, done)
            row.toggled.connect(self.tool.set_step_done)
            self.steps_layout.addWidget(row)
            shown += 1
        if shown == 0:
            lbl = QLabel("<i>All steps in this zone are done.</i>")
            lbl.setStyleSheet("color:#6fd08a;")
            self.steps_layout.addWidget(lbl)
        self.steps_layout.addStretch(1)
        self.scroll.verticalScrollBar().setValue(0)

        done, total = act_done
        nxt = f"Next: <b>{next_title}</b>" if next_title else "End of guide"
        self.footer.setText(f"{nxt}   ·   {section.act_name}: {done}/{total} steps")

    def _render_badge(self, zone, info, act_end_note, char_level):
        parts, style = [], ""
        if info and info.rating == "great":
            style = "background:#183020; border:1px solid #3f8f57; color:#bdf0cc;"
            parts.append(f"<b style='color:#6fd08a'>★ Great XP zone</b> — {zone}. Clear it fully."
                         + (f" {info.note}" if info.note else ""))
        elif info and info.rating == "low":
            style = "background:#2a2416; border:1px solid #6b5a2c; color:#e6d7a8;"
            parts.append(f"<b style='color:#e8b45a'>Low XP zone</b> — {info.note}")
        elif info and info.note:
            parts.append(info.note)
        if info and info.enter_level:
            behind = char_level is not None and char_level < info.enter_level
            colour = "#ff8f80" if behind else "#8a8f98"
            parts.append(f"<span style='color:{colour}'>Recommended level entering: "
                         f"{info.enter_level}{' — you are behind' if behind else ''}</span>")
        if act_end_note:
            parts.append(f"<span style='color:#c9ced6'>{act_end_note}</span>")
        if not parts:
            self.xp_badge.hide()
            return
        self.xp_badge.setText("<br>".join(parts))
        self.xp_badge.setStyleSheet((style or "background:#1f2630; color:#c9ced6;")
                                    + " border-radius:5px; padding:4px 8px; font-size:11px;")
        self.xp_badge.show()

    def _render_xp(self, area_level, area_from_log, char_name, char_level):
        if not area_level:
            self.xp_box.hide()
            return
        self.xp_box.show()
        lo, hi = xp.min_level(area_level), xp.max_level(area_level)
        src = "" if area_from_log else " <span style='color:#8a8f98'>(guide)</span>"
        text = (f"Area <b>{area_level}</b>{src}   ·   Min level <b style='font-size:14px'>{lo}</b>"
                f"   <span style='color:#8a8f98'>(no XP penalty {lo}–{hi})</span>")
        bg = "#1f2630"
        if char_level:
            who = char_name or "You"
            out = xp.levels_outside(char_level, area_level)
            where = "under" if char_level < area_level else "over"
            if out == 0:
                bg, state = "#183020", f"<span style='color:#6fd08a'>{who}: {char_level} ✓ full XP</span>"
            else:
                # Guide advice: 1 level outside is tolerable; 2+ costs a lot.
                bg, colour = ("#33290f", "#f2d27a") if out == 1 else ("#3a1d1d", "#ff8f80")
                lv = "level" if out == 1 else "levels"
                state = (f"<span style='color:{colour}'>{who}: {char_level} — {out} {lv} {where}-levelled, "
                         f"<b>{xp.penalty_estimate(out)} XP penalty</b> (rough)</span>")
            text += "<br>" + state
        self.xp_box.setText(text)
        self.xp_box.setStyleSheet(f"#XpBox {{ background:{bg}; }}")
