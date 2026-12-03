"""In-game build overlay: pick a stage of the guide, then read its gear, skills, passives and notes."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QScrollArea, QSizeGrip,
                               QToolButton, QVBoxLayout, QWidget)

if TYPE_CHECKING:
    from .tool import BuildsTool

STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel { color: #d9dde3; }
#Title { font-size: 14px; font-weight: 600; color: #f2d27a; }
#Sub, #Footer { color: #8a8f98; font-size: 11px; }
#Card { background: #1a1d22; border: 1px solid #2c3139; border-radius: 6px; }
#Card[unique="true"] { border: 1px solid #6b4f2a; background: #211c15; }
#Slot { color: #8a8f98; font-size: 10px; font-weight: 700; }
#ItemName { color: #e6e9ee; font-weight: 600; }
#Card[unique="true"] #ItemName { color: #e0935a; }
#Mod { color: #8fb4e6; font-size: 11px; }
#Stat { color: #8a8f98; font-size: 11px; }
#Gem { color: #e6e9ee; font-weight: 600; }
#Support { color: #b5bac3; font-size: 11px; }
#Section { color: #f2d27a; font-weight: 700; font-size: 12px; padding-top: 4px; }
#Head { color: #f2d27a; font-weight: 600; padding-top: 4px; }
#Body { color: #d9dde3; }
#Muted { color: #8a8f98; }
#Notable { color: #e6e9ee; }
#Kind { color: #0f1114; background: #8a8f98; border-radius: 3px; font-size: 9px; font-weight: 700; padding: 0 3px; }
#Kind[big="true"] { background: #f2d27a; }
QToolButton, QPushButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover { background: #2c3139; border-radius: 4px; }
#Tab { border-bottom: 2px solid transparent; font-weight: 600; }
#Tab:checked { color: #f2d27a; border-bottom: 2px solid #f2d27a; }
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

TABS = [("gear", "Gear"), ("skills", "Skills"), ("passives", "Passives"), ("notes", "Notes")]


class _Icon(QLabel):
    """A fixed-size icon that fills itself in when the download finishes."""

    def __init__(self, icons, url: str, size: int):
        super().__init__()
        self.icons, self.url, self.size_px = icons, url, size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        pm = icons.get(url)
        if pm is not None:
            self._set(pm)
        elif url:
            icons.loaded.connect(self._maybe)

    def _set(self, pm):
        if pm is not None:
            self.setPixmap(pm.scaled(self.size_px, self.size_px, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _maybe(self, url: str):
        if url == self.url:
            self._set(self.icons.get(url))
            try:
                self.icons.loaded.disconnect(self._maybe)
            except (RuntimeError, TypeError):
                pass


def _label(text: str, name: str = "Body", wrap: bool = True) -> QLabel:
    lbl = QLabel(text, objectName=name)
    lbl.setWordWrap(wrap)
    lbl.setTextFormat(Qt.PlainText)
    lbl.setTextInteractionFlags(Qt.NoTextInteraction)
    return lbl


class _DragHeader(QWidget):
    def __init__(self, overlay: "BuildsOverlay"):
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


class BuildsOverlay(QWidget):
    visibility_changed = Signal(bool)

    def __init__(self, tool: "BuildsTool"):
        # Never takes focus, so the game keeps keyboard focus while you click here.
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.tool = tool
        self.settings = tool.settings
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Build Overlay")
        self.setStyleSheet(STYLE)
        self.setMinimumSize(280, 220)
        self.locked = bool(self.settings.get("builds.locked"))
        self.tab = self.settings.get("builds.tab") or "gear"
        if self.tab not in dict(TABS):
            self.tab = "gear"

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
        self.title = QLabel(objectName="Title")
        self.sub = QLabel(objectName="Sub")
        titles.addWidget(self.title)
        titles.addWidget(self.sub)
        h.addLayout(titles, 1)
        self.menu_btn = self._btn("☰", "Builds and options")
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

        self.stage = QComboBox()
        self.stage.setFocusPolicy(Qt.NoFocus)
        self.stage.activated.connect(self._stage_picked)
        root.addWidget(self.stage)

        tabs = QHBoxLayout()
        tabs.setSpacing(0)
        self.tab_btns: dict[str, QToolButton] = {}
        for key, text in TABS:
            b = QToolButton(objectName="Tab")
            b.setText(text)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.clicked.connect(lambda _=False, k=key: self.set_tab(k))
            tabs.addWidget(b)
            self.tab_btns[key] = b
        tabs.addStretch(1)
        root.addLayout(tabs)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        root.addWidget(self.scroll, 1)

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
        self._footer_timer = QTimer(self, singleShot=True, interval=3000)
        self._footer_timer.timeout.connect(lambda: self.footer.setText(""))
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get("builds.opacity", 0.95)))
        self._apply_lock()
        self.refresh()

    # ----- window plumbing -----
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
        geo = self.settings.get("builds.geometry")
        if geo and len(geo) == 4:
            rect = QRect(*geo)
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.setGeometry(screen.right() - 400, screen.top() + 80, 360, 560)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set("builds.geometry", [g.x(), g.y(), g.width(), g.height()])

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
        self.settings.set("builds.locked", self.locked)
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
            self.present()

    def present(self):
        self.refresh()
        self.show()
        self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    def flash(self, message: str):
        self.footer.setText(message)
        self._footer_timer.start()

    # ----- menu -----
    def _build_menu(self):
        m = self.menu
        m.clear()
        store = self.tool.store
        if store.builds:
            sub = m.addMenu("Switch build")
            for b in store.builds:
                a = sub.addAction(self._build_label(b))
                a.setCheckable(True)
                a.setChecked(b["slug"] == store.active_slug)
                a.triggered.connect(lambda _=False, s=b["slug"]: self.tool.select_build(s))
        m.addAction("Add build from clipboard link", self.tool.add_from_clipboard)
        build = store.active()
        if build:
            m.addSeparator()
            m.addAction("Update this build from Mobalytics", lambda: self.tool.reload_build(build["slug"]))
            m.addAction("Open guide in browser", lambda: QDesktopServices.openUrl(QUrl(build["url"])))
            pob = m.addAction("Copy Path of Building code", self._copy_pob)
            pob.setEnabled(bool(build.get("pob")))
        m.addSeparator()
        m.addAction("Manage builds…", self.tool.open_page)
        m.addAction("Open MultiTool settings", self.tool.ctx.show_settings)

    @staticmethod
    def _build_label(b: dict) -> str:
        who = b.get("ascendancy") or b.get("class")
        label = f"{b['name']}  ({who})" if who else b["name"]
        return label.replace("&", "&&")        # a lone & would be eaten as a menu mnemonic

    def _copy_pob(self):
        build = self.tool.store.active()
        if build and build.get("pob"):
            QGuiApplication.clipboard().setText(build["pob"])
            self.flash("Copied the Path of Building code. Import it in PoB with Ctrl+V.")

    # ----- content -----
    def _stage_picked(self, index: int):
        build = self.tool.store.active()
        if build and 0 <= index < len(build["variants"]):
            self.tool.store.set_variant(build, index)

    def set_tab(self, key: str):
        self.tab = key
        self.settings.set("builds.tab", key)
        self._render()

    def refresh(self):
        build = self.tool.store.active()
        self.stage.blockSignals(True)
        self.stage.clear()
        if build:
            for v in build["variants"]:
                self.stage.addItem(v["title"])
            self.stage.setCurrentIndex(self.tool.store.variant_index(build))
            self.title.setText(build["name"])
            self.title.setToolTip(build["name"])
            self.sub.setText(" · ".join(x for x in (build["ascendancy"] or build["class"], build["author"]) if x))
        else:
            self.title.setText("Builds")
            self.sub.setText("")
        self.stage.setVisible(bool(build) and len(build["variants"]) > 1)
        self.stage.blockSignals(False)
        self._render()

    def _render(self):
        for key, b in self.tab_btns.items():
            b.setChecked(key == self.tab)
        host = QWidget(objectName="Content")
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(6)
        build = self.tool.store.active()
        if not build:
            lay.addWidget(_label("No build loaded yet. Paste a Mobalytics build link in MultiTool → Builds, "
                                 "or copy one and use ☰ → Add build from clipboard link.", "Muted"))
        else:
            var = build["variants"][self.stage.currentIndex() if self.stage.currentIndex() >= 0 else 0]
            getattr(self, f"_tab_{self.tab}")(lay, build, var)
        lay.addStretch(1)
        old = self.scroll.takeWidget()
        self.scroll.setWidget(host)
        self.scroll.verticalScrollBar().setValue(0)
        if old is not None:
            old.deleteLater()

    def _blocks(self, lay: QVBoxLayout, blocks: list[dict]):
        for b in blocks:
            t = b.get("t")
            if t == "title":
                lay.addWidget(_label(b["text"].upper(), "Section"))
            elif t == "h":
                lay.addWidget(_label(b["text"], "Head"))
            elif t == "li":
                lay.addWidget(_label("•  " + b["text"], "Body"))
            else:
                lay.addWidget(_label(b["text"], "Body"))

    def _tab_gear(self, lay, build, var):
        if not var["gear"]:
            lay.addWidget(_label("No gear is listed for this stage.", "Muted"))
        for it in var["gear"]:
            card = QFrame(objectName="Card")
            card.setProperty("unique", it["unique"])
            row = QHBoxLayout(card)
            row.setContentsMargins(6, 4, 6, 4)
            row.setSpacing(8)
            row.addWidget(_Icon(self.tool.icons, it["icon"], 40), 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(_label(it["label"].upper(), "Slot"))
            col.addWidget(_label(it["name"], "ItemName"))
            for text in it["stats"]:
                col.addWidget(_label(text, "Stat"))
            for text in it["runes"]:
                if text:
                    col.addWidget(_label("Rune: " + text, "Stat"))
            for text in it["mods"]:
                col.addWidget(_label(text, "Mod"))
            row.addLayout(col, 1)
            lay.addWidget(card)
        if var["notes"]["equipment"]:
            lay.addWidget(_label("GEAR NOTES", "Section"))
            self._blocks(lay, var["notes"]["equipment"])

    def _tab_skills(self, lay, build, var):
        if not var["gems"]:
            lay.addWidget(_label("No skill gems are listed for this stage.", "Muted"))
        for g in var["gems"]:
            card = QFrame(objectName="Card")
            row = QHBoxLayout(card)
            row.setContentsMargins(6, 4, 6, 4)
            row.setSpacing(8)
            row.addWidget(_Icon(self.tool.icons, g["icon"], 36), 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(1)
            lvl = f"  ·  level {g['level']}" if g["level"] else ""
            col.addWidget(_label(g["name"] + lvl, "Gem"))
            for s in g["supports"]:
                sr = QHBoxLayout()
                sr.setSpacing(5)
                sr.addWidget(_Icon(self.tool.icons, s["icon"], 18))
                sr.addWidget(_label(s["name"], "Support"), 1)
                col.addLayout(sr)
            row.addLayout(col, 1)
            lay.addWidget(card)
        if var["notes"]["gems"]:
            lay.addWidget(_label("SKILL NOTES", "Section"))
            self._blocks(lay, var["notes"]["gems"])

    def _tab_passives(self, lay, build, var):
        p = var["passives"]
        if not (p["points"] or p["notables"] or p["ascendancy"]):
            lay.addWidget(_label("No passive tree is listed for this stage.", "Muted"))
        else:
            lay.addWidget(_label(f"{p['points']} passive points allocated" +
                                 (f" · {p['jewels']} jewels" if p["jewels"] else ""), "Muted"))
        for title, nodes in (("ASCENDANCY", p["ascendancy"]), ("KEY NODES", p["notables"])):
            if not nodes:
                continue
            lay.addWidget(_label(title, "Section"))
            for n in nodes:
                row = QHBoxLayout()
                row.setSpacing(6)
                row.addWidget(_Icon(self.tool.icons, n["icon"], 26))
                row.addWidget(_label(n["name"], "Notable"), 1)
                lay.addLayout(row)
        if var["notes"]["tree"]:
            lay.addWidget(_label("TREE NOTES", "Section"))
            self._blocks(lay, var["notes"]["tree"])

    def _tab_notes(self, lay, build, var):
        if var["description"]:
            lay.addWidget(_label(var["title"].upper(), "Section"))
            self._blocks(lay, var["description"])
        self._blocks(lay, build["overview"])
        if not (var["description"] or build["overview"]):
            lay.addWidget(_label("This guide has no written notes.", "Muted"))
