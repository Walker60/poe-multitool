"""Builds tool: paste a Mobalytics PoE2 build link or a Path of Building code, then read the build in an
in-game overlay."""
from __future__ import annotations

import re

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QVBoxLayout, QWidget)

from multitool.core.workers import DaemonPool
from multitool.tools.base import HotkeyAction, Tool

from . import mobalytics, pob
from .icons import IconCache
from .overlay import BuildsOverlay
from .store import BuildStore


class _Signals(QObject):
    done = Signal(str, object, str, bool)       # build link (downloads only), build, error, refused


class _Job:
    closing = False           # set at shutdown: a late result is dropped, not emitted

    def __init__(self, work, signals: _Signals, link: str = ""):
        self.work, self.signals, self.link = work, signals, link

    def run(self):
        refused = False
        try:
            build, error = self.work(), ""
        except mobalytics.Refused as e:
            build, error, refused = None, str(e), True
        except mobalytics.BuildError as e:
            build, error = None, str(e)
        except Exception as e:      # the page's data had a shape we don't know
            build, error = None, f"Couldn't read that build ({type(e).__name__}: {e})."
        if not _Job.closing:
            self.signals.done.emit(self.link, build, error, refused)


class BuildsTool(Tool):
    id = "builds"
    name = "Builds"
    description = ("Paste a Mobalytics PoE2 build guide link or a Path of Building code and read the build (gear, skills, passives and "
                   "notes for each stage of the guide) in an overlay while you play.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.store = BuildStore()
        self.icons = IconCache()
        self.pool = DaemonPool(1, "builds")     # one at a time: results arrive in order
        self.signals = _Signals()
        self.signals.done.connect(self._on_done)
        self.overlay = BuildsOverlay(self)
        self._page: QWidget | None = None
        self._browser = None        # browser.PageWindow, made the first time it's needed
        self._shut_down = False
        self.store.changed.connect(self._store_changed)
        self.settings.changed.connect(self._on_setting)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("builds_toggle", "Show / hide build overlay", self.overlay.toggle_visible)]

    def shutdown(self):
        if self._shut_down:
            return
        self._shut_down = True
        _Job.closing = True
        self.pool.clear()           # a download still running is a daemon thread: not waited for
        self.icons.shutdown()
        if self._browser is not None:
            self._browser.stop()
            self._browser.deleteLater()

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
        """Download and save the build behind a Mobalytics link (or slug), then show it.

        A Path of Building code is imported directly instead."""
        if pob.looks_like_code(text):
            self.import_code(text)
            return
        if not mobalytics.parse_link(text):
            self._status("That isn't a Mobalytics PoE2 build link (mobalytics.gg/poe-2/builds/…) "
                         "or a Path of Building code.", error=True)
            return
        self._status("Downloading build…")
        self.overlay.flash("Downloading build…")
        self.pool.start(_Job(lambda: mobalytics.load(text), self.signals, link=text))

    def import_code(self, code: str, replace: str = ""):
        """Save the build in a Path of Building export code, then show it. `replace`: the slug of
        a saved PoB build this code is a newer export of (it takes that build's place)."""
        self._status("Reading Path of Building code…")

        def work():
            build = pob.parse_code(code)
            if replace:
                build["slug"] = replace
            return build
        self.pool.start(_Job(work, self.signals))

    def load_page(self, html: str, problem: str = ""):
        """Load a build from a saved Mobalytics page (for when the site refuses direct downloads)."""
        if problem or not mobalytics.looks_like_page(html):
            msg = problem or "That isn't a Mobalytics build page's source."
            self._status(msg, error=True)
            self.overlay.flash(msg)
            return
        self._status("Reading saved page…")
        self.pool.start(_Job(lambda: mobalytics.parse_html(html), self.signals))

    def _open_in_browser(self, link: str, refused_msg: str):
        """The site refused the download: open the guide in the built-in browser window instead."""
        ref = mobalytics.parse_link(link)
        try:
            if self._browser is None:
                from .browser import PageWindow
                self._browser = PageWindow()
                self._browser.captured.connect(self._on_captured)
                self._browser.cancelled.connect(self._on_browser_cancelled)
        except ImportError:         # no Qt WebEngine: fall back to the saved-page instructions
            self._status(refused_msg, error=True)
            self.overlay.flash(refused_msg)
            return
        if self._browser.busy:      # don't silently drop the guide that is still opening
            msg = "Another guide is still opening in the browser window. Finish or close it first."
            self._status(msg, error=True)
            self.overlay.flash(msg)
            return
        msg = ("Mobalytics refused the direct download, so the guide is opening in a browser window. "
               "If it asks you to confirm you're human, do that there; the build loads by itself.")
        self._status(msg)
        self.overlay.flash("Opening the guide in a browser window…")
        self._browser.open(ref[1] if ref else link)

    def _on_captured(self, state: str, url: str):
        self._status("Reading build…")
        self.pool.start(_Job(lambda: mobalytics.parse_state(state, url), self.signals))

    def _on_browser_cancelled(self):
        msg = "The browser window was closed before the build loaded."
        self._status(msg, error=True)
        self.overlay.flash(msg)

    def load_file(self):
        path, _ = QFileDialog.getOpenFileName(None, "Saved Mobalytics build page", "",
                                              "Web pages or page source (*.html *.htm *.mhtml *.mht *.txt);;All files (*)")
        if path:
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError as e:
                self._status(f"Couldn't read that file ({e.strerror}).", error=True)
                return
            self.load_page(*mobalytics.read_saved(data))

    def reload_build(self, slug: str):
        b = self.store.get(slug)
        if b and not b["url"]:
            # A PoB build is updated from a new export of it on the clipboard.
            text = QGuiApplication.clipboard().text()
            if pob.looks_like_code(text) and re.sub(r"\s+", "", text) != b.get("pob"):
                self.import_code(text, replace=slug)
                return
            msg = ("This build came from a Path of Building code. To update it, export it again in "
                   "Path of Building (Import/Export Build → Generate), copy the code, then press Update.")
            self._status(msg, error=True)
            self.overlay.flash(msg)
        elif b:
            self.load_build(b["url"])

    def add_from_clipboard(self):
        text = QGuiApplication.clipboard().text()
        if pob.looks_like_code(text):
            self.import_code(text)
        elif mobalytics.looks_like_page(text):
            self.load_page(text)
        elif mobalytics.parse_link(text, allow_bare=False):   # a stray word isn't a build
            self.load_build(text)
        else:
            self.overlay.flash("The clipboard doesn't hold a Mobalytics PoE2 build link or a Path of Building code.")

    def select_build(self, slug: str):
        self.store.set_active(slug)

    def _on_done(self, link: str, build, error: str, refused: bool = False):
        if build is None and refused and link and not self._shut_down:
            self._open_in_browser(link, error)
            return
        if build is None:
            self._status(error, error=True)
            self.overlay.flash(error)
            return
        first = self.store.get(build["slug"]) is None
        self.store.add(build)
        msg = f"{'Added' if first else 'Updated'} “{build['name']}”."
        if self.store.save_error:
            msg += " " + self.store.save_error
        self._status(msg, error=bool(self.store.save_error))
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
        self.url_edit.setPlaceholderText("Mobalytics link (https://mobalytics.gg/poe-2/builds/…) or Path of Building code")
        self.url_edit.setClearButtonEnabled(True)
        self.url_edit.setMaxLength(1 << 24)     # PoB codes can be longer than the 32767 default
        self.url_edit.returnPressed.connect(self._submit)
        self.load_btn = QPushButton("Load build")
        self.load_btn.clicked.connect(self._submit)
        row.addWidget(self.url_edit, 1)
        row.addWidget(self.load_btn)
        v.addLayout(row)
        alt = QHBoxLayout()
        file_btn = QPushButton("Load saved page…")
        file_btn.setToolTip("If Mobalytics refuses the download: open the guide in your browser, save it "
                            "(Ctrl+S) as “Webpage, HTML only”, then pick the file here. A page source (Ctrl+U) saved as a .txt file works too.")
        file_btn.clicked.connect(self.load_file)
        clip_btn = QPushButton("Load from clipboard")
        clip_btn.setToolTip("Loads a Mobalytics link, a Path of Building code, or a guide's page source (in the "
                            "browser press Ctrl+U on the guide, then Ctrl+A and Ctrl+C; then press this).")
        clip_btn.clicked.connect(self.add_from_clipboard)
        alt.addWidget(file_btn)
        alt.addWidget(clip_btn)
        alt.addStretch(1)
        v.addLayout(alt)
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
        if b and b["url"]:
            QDesktopServices.openUrl(QUrl(b["url"]))
        elif b:
            self._status("This build came from a Path of Building code, so it has no web page.", error=True)

    def _remove_selected(self):
        slug = self._selected_slug()
        if slug:
            self.store.remove(slug)

    def _update_hint(self):
        hk = self.settings.get("hotkeys.builds_toggle") or "(no hotkey set)"
        self.hint.setText(
            f"<b>How to use:</b> press <b>{hk}</b> in game to show or hide the overlay. Pick a stage of the "
            "guide (for example “Act 3” or “Mid-Endgame”) at the top, and switch between its gear, skills, "
            "passives and notes. The ☰ menu switches builds, or adds one from a link or Path of Building code on "
            "your clipboard. "
            "Builds are saved, so they work offline. Use <b>Update</b> after the author changes the guide.<br>"
            "<b>Path of Building:</b> in PoB use Import/Export Build → Generate, copy the code and paste it "
            "above. PoB doesn't store passive names, so the Passives tab shows only the point count.<br>"
            "<b>If the site refuses the download</b>, the guide opens in a small browser window instead and "
            "the build is read from it once it has loaded (confirm you're human there if the site asks). "
            "You can also save the guide from your own browser (Ctrl+S, file type <b>Webpage, HTML only</b>) "
            "and use <b>Load saved page…</b>, or copy its page source (Ctrl+U) and use "
            "<b>Load from clipboard</b>.")
