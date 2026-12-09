"""A small built-in browser window for build pages the site won't let us download directly.

The guide is opened in a real browser engine (Qt WebEngine), exactly as the user would open it
in their own browser; if the site asks them to confirm they're human, they do that themselves in
the window. Once the page has loaded, the build data it embeds (`window.__PRELOADED_STATE__`)
is handed back and the window closes. Nothing about the browser is disguised or automated.

Importing this module needs PySide6's QtWebEngine; callers import it lazily.
"""
from __future__ import annotations

import json

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWebEngineCore import (QWebEnginePage, QWebEngineProfile, QWebEngineScript,
                                     QWebEngineUrlRequestInterceptor)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from multitool.core import paths

# Runs before the page's own scripts: keep a copy of the build data when the page assigns it,
# because the site may drop it from `window` once its app has started.
_CAPTURE_JS = """
(function () {
  var value;
  Object.defineProperty(window, '__PRELOADED_STATE__', {
    configurable: true,
    get: function () { return value; },
    set: function (v) { value = v; try { window.__multitoolState = JSON.stringify(v); } catch (e) {} }
  });
})();
"""
# One JSON string back: Qt doesn't reliably convert a large array result.
_READ_JS = """
(function () {
  var link = document.querySelector('link[rel="canonical"]');
  return JSON.stringify([window.__multitoolState || null, link ? link.href : location.href]);
})();
"""
REVEAL_AFTER_MS = 12000     # show the window if the page is still loading by then

# Only the guide's own site and Cloudflare (whose "confirm you're human" check the site may show)
# are loaded; everything else (ad networks, trackers, embeds) is blocked.
ALLOWED_HOSTS = ("mobalytics.gg", "cloudflare.com")


IN_PAGE_SCHEMES = ("data", "blob", "about")    # stay inside the page; nothing is fetched


def allowed(scheme: str, host: str) -> bool:
    if scheme in IN_PAGE_SCHEMES:
        return True
    if scheme not in ("http", "https", "ws", "wss"):
        return False            # file:, ftp: and the like have no business in a build guide
    host = host.lower().rstrip(".")
    return any(host == d or host.endswith("." + d) for d in ALLOWED_HOSTS)


class _BlockOtherSites(QWebEngineUrlRequestInterceptor):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.blocked = 0

    def interceptRequest(self, info):
        url = info.requestUrl()
        if not allowed(url.scheme(), url.host()):
            self.blocked += 1
            info.block(True)


class PageWindow(QWidget):
    captured = Signal(str, str)      # page state (JSON), page url
    cancelled = Signal()

    def __init__(self):
        super().__init__(None, Qt.Window)
        self.setWindowTitle("MultiTool – opening build guide")
        self.resize(1000, 760)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.note = QLabel("Loading the guide… If the site asks you to confirm you're human, do that here; "
                           "the build is read as soon as the guide has loaded and this window closes.")
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        # The view (and the page it owns) is created before the profile, so it is deleted first.
        self.view = QWebEngineView(self)
        lay.addWidget(self.view, 1)
        self.profile = QWebEngineProfile("multitool-builds", self)
        store = paths.app_data_dir() / "browser"
        self.profile.setPersistentStoragePath(str(store))
        self.profile.setCachePath(str(store / "cache"))
        self._filter = _BlockOtherSites(self.profile)
        self.profile.setUrlRequestInterceptor(self._filter)
        script = QWebEngineScript()
        script.setName("multitool-capture")
        script.setSourceCode(_CAPTURE_JS)
        script.setInjectionPoint(QWebEngineScript.DocumentCreation)
        script.setWorldId(QWebEngineScript.MainWorld)
        script.setRunsOnSubFrames(False)
        self.profile.scripts().insert(script)
        self.page = QWebEnginePage(self.profile, self.view)
        self.view.setPage(self.page)
        self.page.loadFinished.connect(self._loaded)
        self._reveal_timer = QTimer(self, singleShot=True, interval=REVEAL_AFTER_MS)
        self._reveal_timer.timeout.connect(self._reveal)
        self._url = ""
        self._done = True

    @property
    def busy(self) -> bool:
        return not self._done

    def open(self, url: str):
        self._url, self._done = url, False
        self.page.load(QUrl(url))
        self._reveal_timer.start()

    def stop(self):
        self._done = True
        self._reveal_timer.stop()
        self.page.load(QUrl("about:blank"))
        self.hide()

    def _loaded(self, _ok: bool):
        if not self._done:
            self.page.runJavaScript(_READ_JS, QWebEngineScript.MainWorld, self._read)

    def _read(self, result):
        if self._done:
            return
        try:
            state, url = json.loads(result) if isinstance(result, str) else (None, None)
        except (ValueError, TypeError):
            state, url = None, None
        if isinstance(state, str) and state:
            self.stop()
            self.captured.emit(state, url or self._url)
        else:       # not the guide yet (a check page, or still loading): let the user see it
            self._reveal()

    def _reveal(self):
        if not self._done and not self.isVisible():
            self.show()
            self.raise_()
            self.activateWindow()

    def closeEvent(self, e):
        if not self._done:
            self.stop()
            self.cancelled.emit()
        super().closeEvent(e)
