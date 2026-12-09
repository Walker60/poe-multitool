"""In-game overlay: what changes if you equip the hovered item instead of what you wear."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QScrollArea, QSizeGrip, QToolButton, QVBoxLayout, QWidget)

from multitool.ui.characters import add_character_menu
from multitool.ui.overlay import DragHeader, OverlayWindow, clear_menu

from .stats import GENERIC_CLASSES, Comparison, ItemStats, Row, compare, slot_for

if TYPE_CHECKING:
    from .tool import CompareTool

GAIN, LOSS, SAME = "#7fd18b", "#e57373", "#8a8f98"

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 14px; font-weight: 600; color: #f2d27a; }
#Sub, #Footer { color: #8a8f98; font-size: 11px; }
#Section { color: #f2d27a; font-weight: 700; font-size: 12px; padding-top: 6px; }
#Name { color: #d9dde3; }
#Values { color: #8a8f98; font-size: 11px; }
#Muted { color: #8a8f98; }
#Error { color: #e57373; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QPushButton { color: #0f1114; background: #f2d27a; border: none; border-radius: 4px; padding: 3px 10px;
              font-weight: 600; }
QPushButton:hover { background: #f6dd96; }
QComboBox { background: #101215; color: #e6e9ee; border: 1px solid #343a43; border-radius: 3px; padding: 2px 6px; }
QComboBox QAbstractItemView { background: #1c1f24; color: #d9dde3; selection-background-color: #2c3139; }
QScrollArea, #Content { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
QMenu::item:disabled { color: #6b7079; }
"""


def _label(text: str, name: str = "Name", color: str = "", wrap: bool = True) -> QLabel:
    lbl = QLabel(text, objectName=name)
    lbl.setWordWrap(wrap)
    lbl.setTextFormat(Qt.PlainText)
    lbl.setTextInteractionFlags(Qt.NoTextInteraction)
    if color:
        lbl.setStyleSheet(f"color: {color};")
    return lbl


def _color(delta: float) -> str:
    return GAIN if delta > 1e-9 else LOSS if delta < -1e-9 else SAME


def _arrow(row: Row) -> str:
    if not row.old and not row.new:
        return ""
    return f"{row.old or '—'} → {row.new or '—'}"


class CompareOverlay(OverlayWindow):
    def __init__(self, tool: "CompareTool"):
        super().__init__(tool.settings, "compare", "Item Compare", min_size=(260, 180),
                         default_geometry=("right", 380, 120, 340, 460), default_opacity=0.95,
                         style=STYLE)
        self.tool = tool
        self.item: ItemStats | None = None          # the hovered item being compared
        self._last: ItemStats | None = None         # the item a message replaced (for `recent`)
        self.message = ("", False)                   # shown instead of a comparison
        self.recent: list[ItemStats] = []            # recently hovered items, newest first (not equipped)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = DragHeader(self)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = QLabel(objectName="Title")
        self.sub = QLabel(objectName="Sub")
        self.sub.setWordWrap(True)
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.menu_btn = self._btn("☰", "Saved gear and options")
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)
        self.menu = QMenu(self)
        self.menu.aboutToShow.connect(self._build_menu)
        self.menu_btn.setMenu(self.menu)
        self.lock_btn = self._btn("🔓", "Lock position and size", self.toggle_lock)
        self.lock_btn.setCheckable(True)
        close = self._btn("✕", "Hide overlay (hotkey shows it again)", self.hide)
        for b in (self.menu_btn, self.lock_btn, close):
            h.addWidget(b, 0, Qt.AlignTop)
        root.addWidget(self.header)

        self.against = QComboBox()
        self.against.setFocusPolicy(Qt.NoFocus)
        self.against.activated.connect(self._against_chosen)
        self._against_by_slot: dict[str, int] = {}     # slot key -> chosen saved index (rings)
        root.addWidget(self.against)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)

        foot = QHBoxLayout()
        foot.setContentsMargins(0, 0, 0, 0)
        self.footer = QLabel(objectName="Footer")
        self.footer.setWordWrap(True)
        foot.addWidget(self.footer, 1)
        self.equip_btn = QPushButton("Set as equipped")
        self.equip_btn.setFocusPolicy(Qt.NoFocus)
        self.equip_btn.setToolTip("You put this item on: compare future items against it")
        self.equip_btn.clicked.connect(self._equip_shown)
        foot.addWidget(self.equip_btn, 0, Qt.AlignBottom)
        self.grip = QSizeGrip(self)
        foot.addWidget(self.grip, 0, Qt.AlignBottom | Qt.AlignRight)
        root.addLayout(foot)

        self.finish_setup()
        self.refresh()

    # ----- what to show -----
    def show_message(self, text: str, error: bool = False):
        if self.item is not None:
            self._last = self.item      # a failed copy between two hovers keeps it in `recent`
        self.item = None
        self.message = (text, error)
        self.present()
        self.refresh()

    def show_item(self, item: ItemStats):
        prev = self.item if self.item is not None else self._last
        if prev is not None and prev.slot[0] != item.slot[0]:
            self.recent = []                       # a different type of item: start over
        elif prev is not None and prev.text != item.text and self.isVisible():
            self.recent = [prev] + [r for r in self.recent if r.text != prev.text]
            del self.recent[8:]
        self.item, self._last = item, None
        self.message = ("", False)
        self.present()
        self.refresh()

    def forget_choices(self):
        """The character changed: a saved index chosen for a ring or charm means another item now."""
        self._against_by_slot = {k: v for k, v in self._against_by_slot.items() if not isinstance(v, int)}

    def hideEvent(self, e):
        self.recent = []                           # closing the overlay ends the comparison session
        self._last = None
        super().hideEvent(e)

    def _candidates(self) -> list[tuple[int | str, ItemStats, bool, str]]:
        """(key, item, equipped, build label) to compare the shown item against: what is equipped in
        its slot (key = saved index), then recently hovered items of the same slot (key = item
        text), then the active build's gear for the slot (key = "build:...", label says which)."""
        if self.item is None:
            return []
        slot = self.item.slot[0]
        equipped = self.tool.store.equipped_indexed(self.tool.character(), slot)
        cands: list[tuple[int | str, ItemStats, bool, str]] = [(i, c, True, "") for i, c in equipped]
        seen = {c.text for _, c in equipped} | {self.item.text}
        for r in self.recent:
            if r.slot[0] == slot and r.text not in seen:
                seen.add(r.text)
                cands.append((r.text, r, False, ""))
        if self.tool.settings.get("compare.show_build_items", True):
            cands += [(key, c, False, label) for key, c, label in self.tool.build_items(slot)]
        return cands

    def _against_chosen(self, row: int):
        cands = self._candidates()
        if self.item is not None and 0 <= row < len(cands):
            self._against_by_slot[self.item.slot[0]] = cands[row][0]
        self.refresh()

    def _chosen_row(self, cands) -> int:
        want = self._against_by_slot.get(self.item.slot[0]) if self.item is not None else None
        return next((row for row, (i, *_rest) in enumerate(cands) if i == want), 0)

    def _equip_shown(self):
        if self.item is None:
            return
        cands = self._candidates()
        replace = None
        equipped = [c for c in cands if c[2]]
        if equipped and len(equipped) >= self.item.slot[2]:
            chosen = cands[self._chosen_row(cands)]
            replace = chosen[0] if chosen[2] else equipped[0][0]   # the saved index, not the row
        self.tool.equip(self.item, replace)

    # ----- menu -----
    def _build_menu(self):
        m = self.menu
        clear_menu(m)
        char = self.tool.character()
        saved = self.tool.store.all_equipped(char)
        sub = m.addMenu(f"Saved gear for {char}".replace("&", "&&"))
        if not saved:
            a = sub.addAction("Nothing saved yet")
            a.setEnabled(False)
        for slot, index, item in sorted(saved, key=lambda s: (s[2].slot[1], s[1])):
            label = f"{item.slot[1]}: {item.name}  — remove".replace("&", "&&")
            sub.addAction(label, lambda s=slot, i=index: self.tool.store.remove(char, s, i))
        add_character_menu(m, self.tool.ctx.characters)
        m.addSeparator()
        show = m.addAction("Show build items")
        show.setCheckable(True)
        show.setChecked(bool(self.tool.settings.get("compare.show_build_items", True)))
        show.toggled.connect(self._set_show_build)
        self.add_opacity_slider(m)
        m.addAction("Manage saved gear…", self.tool.open_page)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    def _set_show_build(self, on: bool):
        self.tool.settings.set("compare.show_build_items", on)
        self.refresh()

    # ----- content -----
    def refresh(self):
        """Show the current item (or message) against the saved gear; also re-run when gear or the character changes."""
        host = QWidget(objectName="Content")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(4)
        cands = self._candidates()
        row = self._chosen_row(cands)
        self.against.blockSignals(True)
        self.against.clear()
        n_equipped = sum(1 for c in cands if c[2])
        for n, (_, c, equipped, build_label) in enumerate(cands):
            if build_label:
                self.against.addItem(f"vs build: {build_label}")
            elif not equipped:
                self.against.addItem(f"vs {c.name} (not equipped)")
            elif n_equipped > 1:
                self.against.addItem(f"vs {self.item.slot[1]} {n + 1}: {c.name}")
            else:
                self.against.addItem(f"vs {c.name} (equipped)")
        self.against.setCurrentIndex(row)
        self.against.setVisible(len(cands) > 1 or any(not c[2] for c in cands))
        self.against.blockSignals(False)
        self.equip_btn.setVisible(self.item is not None)

        if self.item is None:
            text, error = self.message
            self.title.setText("Item Compare")
            self.sub.setText(self.tool.character())
            lay.addWidget(_label(text or self.tool.usage_text(), "Error" if error else "Muted"))
        else:
            old = cands[row][1] if cands else None
            self._show_comparison(lay, self.item, old)
        lay.addStretch(1)
        old_w = self.scroll.takeWidget()
        self.scroll.setWidget(host)
        if old_w is not None:
            old_w.deleteLater()

    def _show_comparison(self, lay: QVBoxLayout, item: ItemStats, old: ItemStats | None):
        _, slot_label, _ = item.slot
        self.title.setText(item.name)
        self.title.setToolTip(item.name)
        if old is None:
            self.sub.setText(f"{slot_label} · nothing saved as equipped")
            lay.addWidget(_label(
                f"No equipped {slot_label.lower()} is saved for {self.tool.character()}. Hover the "
                f"{slot_label.lower()} you wear and press {self.tool.equip_hotkey()}, or click "
                "Set as equipped if this is it. Until then, this is everything the item gives:", "Muted"))
        elif old.text == item.text:
            self.sub.setText(f"{slot_label} · this is your equipped item")
        else:
            self.sub.setText(f"{slot_label} · vs {old.name}")
        if (old is not None and slot_for(old.item_class)[0] == "weapon" and old.item_class != item.item_class
                and not {old.item_class, item.item_class} & GENERIC_CLASSES):
            lay.addWidget(_label(f"Different weapon type: {old.item_class} → {item.item_class}.", "Muted"))

        result: Comparison = compare(item, old)
        if result.dps:
            title = "DPS" if item.is_melee else "DPS (attack weapon)"
            lay.addWidget(_label(title.upper(), "Section"))
            self._grid(lay, result.dps, big_first=True)
        elif old is not None and old.dps() is not None:
            lay.addWidget(_label(f"Your equipped weapon does {old.dps()['Total']:.1f} DPS; "
                                 "this item has no attack damage.", "Muted"))
        if result.properties:
            lay.addWidget(_label("PROPERTIES", "Section"))
            self._grid(lay, result.properties)
        lay.addWidget(_label("MODIFIERS", "Section"))
        if not result.mods:
            lay.addWidget(_label("No modifier differences." if old is not None else "No modifiers.", "Muted"))
        for row in result.mods:
            line = QHBoxLayout()
            line.setSpacing(8)
            line.addWidget(_label(row.label, "Name", _color(row.delta)), 1)
            if old is not None:
                line.addWidget(_label(_arrow(row), "Values", wrap=False), 0, Qt.AlignTop)
            lay.addLayout(line)
        if result.unchanged:
            n = result.unchanged
            lay.addWidget(_label(f"{n} modifier{'s' if n != 1 else ''} the same on both items.", "Muted"))

    def _grid(self, lay: QVBoxLayout, rows: list[Row], big_first: bool = False):
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(2)
        for r, row in enumerate(rows):
            name = _label(row.label, "Name", wrap=False)
            values = _label(_arrow(row) if row.old else row.new, "Values", wrap=False)
            change = _label(row.change, "Name", _color(row.delta), wrap=False)
            if big_first and r == 0:
                name.setStyleSheet("color: #e6e9ee; font-size: 15px; font-weight: 700;")
                change.setStyleSheet(f"color: {_color(row.delta)}; font-size: 15px; font-weight: 700;")
            grid.addWidget(name, r, 0)
            grid.addWidget(values, r, 1, Qt.AlignRight)
            grid.addWidget(change, r, 2, Qt.AlignRight)
        grid.setColumnStretch(0, 1)
        lay.addLayout(grid)
