"""Builds tool: paste a Mobalytics PoE2 build link, then read the build in an in-game overlay."""
from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QSlider, QVBoxLayout, QWidget)

from multitool.tools.base import HotkeyAction, Tool

from . import mobalytics
from .icons import IconCache
from .overlay import BuildsOverlay
from .store import BuildStore


class _Signals(QObject):
    done = Signal(str, object, str)       # request text, build, error


class _Job(QRunnable):
    closing = False           # set at shutdown: a late result is dropped, not emitted

    def __init__(self, text: str, signals: _Signals):
        super().__init__()
        self.text, self.signals = text, signals

    def run(self):
        try:
            build, error = mobalytics.load(self.text), ""
        except mobalytics.BuildError as e:
            build, error = None, str(e)
        except Exception as e:      # the page's data had a shape we don't know
            build, error = None, f"Couldn't read that build ({type(e).__name__}: {e})."
        if not _Job.closing:
            self.signals.done.emit(self.text, build, error)


class BuildsTool(Tool):
    id = "builds"
    name = "Builds"
    description = ("Paste a Mobalytics PoE2 build guide link and read the build (gear, skills, passives and "
                   "notes for each stage of the guide) in an overlay while you play.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = BuildStore()
        self.icons = IconCache()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(1)
        self.signals = _Signals()
        self.signals.done.connect(self._on_done)
        self.overlay = BuildsOverlay(self)
        self._page: QWidget | None = None
        self._busy = 0
        self._shut_down = False
        self.store.changed.connect(self._store_changed)
        self.settings.changed.connect(self._on_setting)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("builds_toggle", "Show / hide build overlay", self.overlay.toggle_visible)]

    def open_page(self):
        win = self.ctx.window
        win.nav.setCurrentRow(self.ctx.tools.index(self))
        win.showNormal()
        win.raise_()
        win.activateWindow()

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        _Job.closing = True
        self.pool.clear()
        self.pool.waitForDone(2000)
        self.icons.shutdown()

    def _on_setting(self, key: str):
        if key == "builds.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key == "hotkeys.builds_toggle" and self._page is not None:
            self._update_hint()

    def _store_changed(self):
        self.overlay.refresh()
        self._fill_list()

    # ----- loading builds -----
    def load_build(self, text: str):
        """Download and save the build behind a Mobalytics link (or slug), then show it."""
        slug = mobalytics.build_slug(text)
        if not slug:
            self._status("That doesn't look like a Mobalytics PoE2 build link "
                         "(mobalytics.gg/poe-2/builds/…).", error=True)
            return
        self._busy += 1
        self._status("Downloading build…")
        self.overlay.flash("Downloading build…")
        self.pool.start(_Job(text, self.signals))

    def reload_build(self, slug: str):
        self.load_build(mobalytics.build_url(slug))

    def add_from_clipboard(self):
        text = QGuiApplication.clipboard().text()
        if mobalytics.build_slug(text):
            self.load_build(text)
        else:
            self.overlay.flash("The clipboard doesn't hold a Mobalytics PoE2 build link.")

    def select_build(self, slug: str):
        self.store.set_active(slug)

    def _on_done(self, _text: str, build, error: str):
        self._busy = max(0, self._busy - 1)
        if build is None:
            self._status(error, error=True)
            self.overlay.flash(error)
            return
        first = self.store.get(build["slug"]) is None
        self.store.add(build)
        msg = f"{'Added' if first else 'Updated'} “{build['name']}”."
        self._status(msg)
        self.overlay.flash(msg)
        if first and not self.overlay.isVisible():
            self.overlay.present()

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

        box = QGroupBox("Add a build")
        v = QVBoxLayout(box)
        row = QHBoxLayout()
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://mobalytics.gg/poe-2/builds/…")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.returnPressed.connect(self._submit)
        self.load_btn = QPushButton("Load build")
        self.load_btn.clicked.connect(self._submit)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.load_btn)
        v.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        v.addWidget(self.status)
        lay.addWidget(box)

        saved = QGroupBox("Saved builds")
        sv = QVBoxLayout(saved)
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda _i: self._show_selected())
        sv.addWidget(self.list, 1)
        btns = QHBoxLayout()
        for text, slot in (("Show in overlay", self._show_selected), ("Update", self._update_selected),
                           ("Open in browser", self._open_selected), ("Remove", self._remove_selected)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            btns.addWidget(b)
        btns.addStretch(1)
        sv.addLayout(btns)
        lay.addWidget(saved, 1)

        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.RichText)
        lay.addWidget(self.hint)
        self._page = w
        self._fill_list()
        self._update_hint()
        return w

    def _status(self, text: str, error: bool = False):
        if self._page is not None:
            self.status.setStyleSheet("color:#c0392b;" if error else "")
            self.status.setText(text)

    def _submit(self):
        text = self.url_edit.text().strip()
        if text:
            self.load_build(text)

    def _fill_list(self):
        if self._page is None:
            return
        self.list.clear()
        for b in self.store.builds:
            who = b["ascendancy"] or b["class"]
            item = QListWidgetItem(f"{b['name']}\n{who} · {b['author']} · {len(b['variants'])} stages"
                                   if who else b["name"])
            item.setData(Qt.UserRole, b["slug"])
            self.list.addItem(item)
            if b["slug"] == self.store.active_slug:
                self.list.setCurrentItem(item)
                item.setText("▶ " + item.text())

    def _selected_slug(self) -> str:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item else ""

    def _show_selected(self):
        slug = self._selected_slug()
        if slug:
            self.store.set_active(slug)
            self.overlay.present()

    def _update_selected(self):
        slug = self._selected_slug()
        if slug:
            self.reload_build(slug)

    def _open_selected(self):
        b = self.store.get(self._selected_slug())
        if b:
            QDesktopServices.openUrl(QUrl(b["url"]))

    def _remove_selected(self):
        slug = self._selected_slug()
        if slug:
            self.store.remove(slug)

    def _update_hint(self):
        hk = self.settings.get("hotkeys.builds_toggle") or "(no hotkey set)"
        self.hint.setText(
            f"<b>How to use:</b> press <b>{hk}</b> in game to show or hide the overlay. Pick a stage of the "
            "guide (for example “Act 3” or “Mid-Endgame”) at the top, and switch between its gear, skills, "
            "passives and notes. The ☰ menu switches builds, or adds one from a link on your clipboard. "
            "Builds are saved, so they work offline. Use <b>Update</b> after the author changes the guide.")

    def settings_widget(self) -> QWidget | None:
        box = QGroupBox("Builds")
        form = QFormLayout(box)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(30, 100)
        slider.setValue(int(float(self.settings.get("builds.opacity", 0.95)) * 100))
        slider.valueChanged.connect(lambda v: self.settings.set("builds.opacity", v / 100))
        form.addRow("Overlay opacity", slider)
        return box
