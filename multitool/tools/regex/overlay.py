"""In-game overlay: the current character's preset groups.

Click a group's title to highlight it; then modifier+1..0 pastes that group's 1st..10th regex.
Clicking an entry copies it to the clipboard.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QInputDialog, QLabel, QMenu, QScrollArea,
                               QSizeGrip, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from .presets import SLOT_KEYS

if TYPE_CHECKING:
    from .tool import RegexTool

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 235); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 15px; font-weight: 600; color: #f2d27a; }
#Sub, #Footer { color: #8a8f98; font-size: 11px; }
#Group { background: #1a1d22; border: 1px solid #2c3139; border-radius: 6px; }
#Group[active="true"] { border: 1px solid #f2d27a; background: #221f17; }
#GroupHead { border-radius: 4px; }
#GroupHead:hover { background: #2a2f37; }
#GroupName { font-weight: 600; color: #e6e9ee; }
#Group[active="true"] #GroupName { color: #f2d27a; }
#Entry { border-radius: 4px; }
#Entry:hover { background: #2a2f37; }
#Entry[copied="true"] { background: #183020; }
#Slot { color: #0f1114; background: #8a8f98; border-radius: 3px; font-size: 10px;
        font-weight: 700; padding: 0 4px; }
#Group[active="true"] #Slot { background: #f2d27a; }
#EntryName { color: #e6e9ee; }
#EntryRegex { color: #8a8f98; font-family: Consolas, monospace; font-size: 10px; }
QToolButton { color: #c9ced6; background: transparent; border: none; padding: 2px 5px; font-size: 13px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
QToolButton:checked { color: #f2d27a; }
#AddBtn { border: 1px dashed #4a515c; border-radius: 5px; font-size: 12px; padding: 4px; }
QScrollArea, #List { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: #2c3139; }
"""


def _repolish(w: QWidget):
    w.style().unpolish(w)
    w.style().polish(w)
    for child in w.findChildren(QWidget):
        child.style().unpolish(child)
        child.style().polish(child)


class _Entry(QFrame):
    clicked = Signal(str)

    def __init__(self, entry: dict, slot: str | None):
        super().__init__(objectName="Entry")
        self.entry_id = entry["id"]
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(entry["regex"])
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(6)
        badge = QLabel(slot or "·", objectName="Slot")
        badge.setAlignment(Qt.AlignCenter)
        badge.setMinimumWidth(18)
        lay.addWidget(badge, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        name = QLabel(entry["name"] or "(unnamed)", objectName="EntryName")
        name.setWordWrap(True)
        col.addWidget(name)
        self.preview = QLabel(objectName="EntryRegex")
        self.preview.setTextFormat(Qt.PlainText)
        self._full = entry["regex"]
        col.addWidget(self.preview)
        lay.addLayout(col, 1)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        w = max(40, self.preview.width())
        self.preview.setText(self.preview.fontMetrics().elidedText(self._full, Qt.ElideRight, w))

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.entry_id)

    def flash(self):
        self.setProperty("copied", True)
        _repolish(self)
        QTimer.singleShot(700, self._unflash)

    def _unflash(self):
        self.setProperty("copied", False)
        _repolish(self)


class _GroupHead(QWidget):
    clicked = Signal()

    def __init__(self):
        super().__init__(objectName="GroupHead")
        self.setAttribute(Qt.WA_StyledBackground)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class _GroupBox(QFrame):
    def __init__(self, overlay: "RegexOverlay", group: dict, active: bool, mod_label: str):
        super().__init__(objectName="Group")
        self.setProperty("active", active)
        self.entries: dict[str, _Entry] = {}
        tool = overlay.tool
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 6)
        lay.setSpacing(2)
        head = _GroupHead()
        head.setToolTip("Click to highlight: then " + mod_label + "+number pastes from this group."
                        " Click again to turn the number keys off.")
        head.clicked.connect(lambda gid=group["id"]: tool.toggle_active(gid))
        h = QHBoxLayout(head)
        h.setContentsMargins(2, 1, 0, 1)
        h.addWidget(QLabel(("▶ " if active else "") + group["name"], objectName="GroupName"), 1)
        rm = QToolButton()
        rm.setText("✕")
        rm.setToolTip("Remove this group from the overlay (the preset is kept)")
        rm.setFocusPolicy(Qt.NoFocus)
        rm.clicked.connect(lambda _=False, gid=group["id"]: tool.hide_group(gid))
        h.addWidget(rm)
        lay.addWidget(head)
        if not group["entries"]:
            empty = QLabel("No regexes in this group yet.")
            empty.setStyleSheet("color:#6b7079; font-size:11px; padding-left:4px;")
            lay.addWidget(empty)
        for n, entry in enumerate(group["entries"]):
            row = _Entry(entry, SLOT_KEYS[n] if n < len(SLOT_KEYS) else None)
            row.clicked.connect(lambda eid, gid=group["id"]: overlay.copy_entry(gid, eid))
            lay.addWidget(row)
            self.entries[entry["id"]] = row


class _DragHeader(QWidget):
    def __init__(self, overlay: "RegexOverlay"):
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


class RegexOverlay(QWidget):
    visibility_changed = Signal(bool)

    def __init__(self, tool: "RegexTool"):
        # Never takes focus, so the game keeps keyboard focus while you click here.
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Regex Overlay")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(220, 160)
        self.locked = bool(self.settings.get("regex.locked"))
        self._boxes: dict[str, _GroupBox] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = QFrame(objectName="Frame")
        outer.addWidget(frame)
        root = QVBoxLayout(frame)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        self.header = _DragHeader(self)
        self.header.setCursor(Qt.SizeAllCursor)
        h = QHBoxLayout(self.header)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel("Regex presets", objectName="Title"))
        self.sub = QLabel(objectName="Sub")
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.menu_btn = self._btn("☰", "Options")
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

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_host = QWidget(objectName="List")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 4, 0)
        self.list_layout.setSpacing(6)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        self.add_btn = QToolButton(objectName="AddBtn")
        self.add_btn.setText("+ Add preset group")
        self.add_btn.setFocusPolicy(Qt.NoFocus)
        self.add_btn.setPopupMode(QToolButton.InstantPopup)
        self.add_btn.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.add_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.add_menu = QMenu(self)
        self.add_menu.aboutToShow.connect(self._build_add_menu)
        self.add_btn.setMenu(self.add_menu)
        root.addWidget(self.add_btn)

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
        self._footer_timer = QTimer(self, singleShot=True, interval=2500)
        self._footer_timer.timeout.connect(self._default_footer)
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("regex.opacity", 0.92)))
        self._apply_lock()
        self.refresh()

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
        geo = self.settings.get("regex.geometry")
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.setGeometry(screen.left() + 40, screen.top() + 120, 300, 420)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("regex.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def showEvent(self, e):
        super().showEvent(e)
        self.visibility_changed.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set("regex.locked", self.locked)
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
            self.refresh()
            self.show()
            self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    # ----- menus -----
    def _build_add_menu(self):
        m = self.add_menu
        m.clear()
        shown = {g["id"] for g in self.tool.overlay_groups()}
        avail = [g for g in self.tool.presets.groups if g["id"] not in shown]
        for g in avail:
            m.addAction(f"{g['name']}  ({len(g['entries'])})",
                        lambda gid=g["id"]: self.tool.show_group(gid))
        if not avail:
            a = m.addAction("All preset groups are shown" if self.tool.presets.groups
                            else "No preset groups yet")
            a.setEnabled(False)
        m.addSeparator()
        m.addAction("Create or edit presets…", self.tool.open_page)

    def _build_menu(self):
        m = self.menu
        m.clear()
        chars = m.addMenu("Character")
        group = QActionGroup(chars)
        auto = chars.addAction("Follow character from game log")
        auto.setCheckable(True)
        auto.setChecked(not self.settings.get("regex.character"))
        auto.triggered.connect(lambda: self.tool.set_character(""))
        group.addAction(auto)
        chars.addSeparator()
        for name in self.tool.known_characters():
            a = chars.addAction(name)
            a.setCheckable(True)
            a.setChecked(self.settings.get("regex.character") == name)
            a.triggered.connect(lambda _=False, n=name: self.tool.set_character(n))
            group.addAction(a)
        chars.addSeparator()
        chars.addAction("Other character…", self._ask_character)
        a = QAction("Hide overlay after copying or pasting", m, checkable=True)
        a.setChecked(bool(self.settings.get("regex.hide_after_copy")))
        a.toggled.connect(lambda c: self.settings.set("regex.hide_after_copy", c))
        m.addAction(a)
        m.addSeparator()
        m.addAction("Create or edit presets…", self.tool.open_page)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    def _ask_character(self):
        name, ok = QInputDialog.getText(None, "Character", "Character name:")
        if ok and name.strip():
            self.tool.set_character(name.strip())

    # ----- content -----
    def _default_footer(self):
        active = self.tool.active_group()
        mod = self.tool.slot_modifier()
        if not active:
            self.footer.setText("Click a group's title to use " + mod + "+1…0 in game. "
                                "Click an entry to copy it.")
        elif not self.tool.slots_ready():
            self.footer.setText(f"{mod}+1…0 pastes from “{active['name']}” "
                                "while the game window is focused.")
        else:
            self.footer.setText(f"{mod}+1…0 pastes from “{active['name']}”.")

    def refresh(self):
        while self.list_layout.count():
            it = self.list_layout.takeAt(0)
            if it.widget():
                it.widget().hide()
                it.widget().deleteLater()
        self._boxes.clear()
        char = self.tool.character()
        self.sub.setText(f"Character: {char}")
        groups = self.tool.overlay_groups()
        active = self.tool.active_group()
        mod = self.tool.slot_modifier()
        if not groups:
            msg = ("No groups shown for this character. Use “+ Add preset group” below."
                   if self.tool.presets.groups else
                   "No preset groups yet. Create them in MultiTool → Regex Builder → Presets.")
            lbl = QLabel(msg)
            lbl.setWordWrap(True)
            lbl.setStyleSheet("color:#8a8f98;")
            self.list_layout.addWidget(lbl)
        for g in groups:
            box = _GroupBox(self, g, active is not None and g["id"] == active["id"], mod)
            self.list_layout.addWidget(box)
            self._boxes[g["id"]] = box
        self.list_layout.addStretch(1)
        self._default_footer()

    def copy_entry(self, gid: str, eid: str):
        g = self.tool.presets.group(gid)
        e = next((x for x in g["entries"] if x["id"] == eid), None) if g else None
        if not e:
            return
        QGuiApplication.clipboard().setText(e["regex"])
        self.flash(gid, eid, f"Copied “{e['name']}”. Paste it with Ctrl+V.")
        if self.settings.get("regex.hide_after_copy"):
            QTimer.singleShot(250, self.hide)

    def flash(self, gid: str, eid: str, message: str):
        box = self._boxes.get(gid)
        if box and eid in box.entries:
            box.entries[eid].flash()
        self.footer.setText(message)
        self._footer_timer.start()
