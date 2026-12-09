"""Item / gem / passive icons from the Mobalytics CDN, cached on disk and loaded off the UI thread."""
from __future__ import annotations

import hashlib
import time
import urllib.request
from urllib.parse import urlparse

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QPixmap

from multitool.core import paths
from multitool.core.workers import DaemonPool

HOSTS = {"cdn.mobalytics.gg"}       # only ever download from here
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MultiTool/0.1"
MAX_BYTES = 2_000_000                # an icon bigger than this is not an icon
RETRY_AFTER_S = 300                  # a failed icon (offline, timeout) is tried again after this


class _Fetch:
    def __init__(self, cache: "IconCache", url: str):
        self.cache, self.url = cache, url

    def run(self):
        ok = False
        if not IconCache.closing:
            try:
                req = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT})
                with urllib.request.urlopen(req, timeout=10) as r:
                    ctype = r.headers.get("Content-Type", "")
                    data = r.read(MAX_BYTES + 1)
                if len(data) > MAX_BYTES or ctype.startswith("text/"):
                    raise ValueError("not an icon")      # too big, or an HTML error page
                f = self.cache.file(self.url)
                tmp = f.with_suffix(".part")
                tmp.write_bytes(data)
                tmp.replace(f)                           # never leave a half-written icon
                ok = True
            except Exception:
                pass
        if not IconCache.closing:
            self.cache.fetched.emit(self.url, ok)


class IconCache(QObject):
    loaded = Signal(str)            # url of an icon that is now available
    fetched = Signal(str, bool)

    closing = False                 # set at shutdown: late downloads are dropped

    def __init__(self):
        super().__init__()
        self.dir = paths.app_data_dir() / "build_icons"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.pool = DaemonPool(4, "icons")
        self._mem: dict[str, QPixmap] = {}
        self._pending: set[str] = set()
        self._failed: dict[str, float] = {}     # url -> when it failed
        self.fetched.connect(self._on_fetched)

    def file(self, url: str):
        return self.dir / (hashlib.sha1(url.encode()).hexdigest() + ".img")

    def get(self, url: str) -> QPixmap | None:
        """The icon if it is already here; otherwise start downloading it (`loaded` fires later)."""
        if not url or urlparse(url).hostname not in HOSTS:
            return None
        failed = self._failed.get(url)
        if failed is not None:
            if time.monotonic() - failed < RETRY_AFTER_S:
                return None
            del self._failed[url]
        pm = self._mem.get(url)
        if pm is not None:
            return pm
        f = self.file(url)
        if f.exists():
            pm = QPixmap(str(f))
            if not pm.isNull():
                self._mem[url] = pm
                return pm
            self._failed[url] = time.monotonic()    # a format Qt can't read: delete it, retry later
            try:
                f.unlink()
            except OSError:
                pass
            return None
        if url not in self._pending:
            self._pending.add(url)
            self.pool.start(_Fetch(self, url))
        return None

    def _on_fetched(self, url: str, ok: bool):
        self._pending.discard(url)
        if ok and self.get(url) is not None:
            self.loaded.emit(url)
        else:
            self._failed[url] = time.monotonic()

    def shutdown(self):
        IconCache.closing = True
        self.pool.clear()           # a download still running is a daemon thread: not waited for
