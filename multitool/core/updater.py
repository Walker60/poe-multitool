"""Self-update.

Two modes. A frozen exe (the GitHub Release build) checks the repo's latest GitHub Release,
downloads the new exe, verifies its SHA-256 and swaps it in place; see "release mode" below.
A source checkout updates from git, described next.

Git mode: checks the current branch's upstream (e.g. origin/main) for new commits, pulls them
fast-forward only, then relaunches the app. Changed dependencies are installed by the
relaunch helper (multitool/core/relaunch.py) after this process has exited, so pip can
replace packages (e.g. PySide6) that the running app has loaded.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import tomllib
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from . import paths
from .. import version
from .relaunch import CREATE_NEW_PROCESS_GROUP, DETACHED_PROCESS, install_pending

ROOT = Path(__file__).resolve().parents[2]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHECK_INTERVAL_MS = 30 * 60 * 1000
# Never let a background fetch pop up a credential prompt (terminal or Git Credential Manager).
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
RELEASES_API = "https://api.github.com/repos/Walker60/poe-multitool/releases/latest"
EXE_ASSET = "PoEMultiTool.exe"
HTTP_TIMEOUT_S = 30
RELAUNCH_ARG = "--relaunch-after"


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    behind: int = 0                 # git mode: commits behind upstream
    subjects: list[str] = field(default_factory=list)   # commit subjects / release-note lines
    version: str = ""               # release mode: the new version, e.g. "0.2.0"
    asset_url: str = ""
    sha_url: str = ""


def _git(*args: str, timeout: int = 60) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                           env={**os.environ, **_GIT_ENV}, timeout=timeout,
                           creationflags=_NO_WINDOW)
    except FileNotFoundError:
        raise UpdateError("git is not installed or not on PATH.") from None
    except subprocess.TimeoutExpired:
        raise UpdateError(f"git {args[0]} timed out.") from None
    if r.returncode != 0:
        raise UpdateError((r.stderr or r.stdout).strip() or f"git {args[0]} failed")
    return r.stdout.strip()


def is_git_checkout() -> bool:
    return (ROOT / ".git").exists()


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def check() -> UpdateInfo:
    """Report whether an update exists (latest release when frozen, else upstream commits)."""
    return check_release() if is_frozen() else check_git()


def check_git() -> UpdateInfo:
    """Fetch the upstream branch and report how many commits HEAD is behind it."""
    _git("rev-parse", "--abbrev-ref", "@{u}")      # raises if the branch has no upstream
    _git("fetch", "--quiet")
    behind = int(_git("rev-list", "--count", "HEAD..@{u}") or 0)
    subjects = _git("log", "--format=%s", "-n", "15", "HEAD..@{u}").splitlines() if behind else []
    return UpdateInfo(behind, subjects)


def _dependencies(pyproject_text: str) -> list[str]:
    return list(tomllib.loads(pyproject_text).get("project", {}).get("dependencies", []))


def pending_deps_file() -> Path:
    """Dependency list still to be installed (written by apply(), consumed by the helper)."""
    return paths.app_data_dir() / "pending_dependencies.json"


def apply(info: UpdateInfo | None = None) -> None:
    """Install the update: swap in the new exe when frozen, else pull the new commits."""
    if is_frozen():
        if info is None:
            raise UpdateError("No release to install.")
        apply_release(info)
    else:
        apply_git()


def apply_git() -> None:
    """Pull the new commits. If pyproject.toml's dependencies changed, or an earlier install
    never finished, record them for install_pending() / the relaunch helper."""
    old_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    _git("pull", "--ff-only", "--quiet", timeout=180)
    new_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pending = pending_deps_file()
    if new_deps and (new_deps != old_deps or pending.exists()):
        pending.write_text(json.dumps(new_deps), encoding="utf-8")


# ---- release mode (frozen exe) -------------------------------------------------------
def parse_version(text: str) -> tuple[int, ...]:
    """'v0.2.1' / '0.2.1-beta' / '0.0.0+dev' -> (0, 2, 1); () if there's no number."""
    m = re.match(r"\s*v?(\d+(?:\.\d+)*)", text or "")
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def _padded(v: tuple[int, ...], n: int) -> tuple[int, ...]:
    return v + (0,) * (n - len(v))


def _fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json",
                                               "User-Agent": "app-updater"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r:
            return json.load(r)
    except OSError as e:
        raise UpdateError(f"Couldn't reach GitHub: {e}") from None
    except ValueError:
        raise UpdateError("GitHub returned an unreadable response.") from None


def _download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "app-updater"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as r, open(dest, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    except OSError as e:
        raise UpdateError(f"Download failed: {e}") from None


def check_release() -> UpdateInfo:
    """Compare the latest GitHub Release with this build's version."""
    data = _fetch_json(RELEASES_API)
    tag = str(data.get("tag_name", ""))
    latest, current = parse_version(tag), parse_version(version.__version__)
    n = max(len(latest), len(current))
    if not latest or _padded(latest, n) <= _padded(current, n):      # "0.2" is "0.2.0"
        return UpdateInfo()
    assets = {a.get("name"): a.get("browser_download_url", "") for a in data.get("assets", [])}
    if not assets.get(EXE_ASSET):
        raise UpdateError(f"Release {tag} has no {EXE_ASSET} file.")
    notes = [ln.strip().lstrip("*-• ").strip() for ln in str(data.get("body") or "").splitlines()]
    notes = [ln for ln in notes if ln and not ln.startswith("#")][:15]
    return UpdateInfo(behind=1, subjects=notes, version=tag.lstrip("vV"),
                      asset_url=assets[EXE_ASSET], sha_url=assets.get(EXE_ASSET + ".sha256", ""))


def exe_path() -> Path:
    return Path(sys.executable)


def cleanup_old_exe() -> None:
    """Remove the previous exe left beside this one by the last update (best effort)."""
    if is_frozen():
        try:
            exe_path().with_name(exe_path().name + ".old").unlink(missing_ok=True)
        except OSError:
            pass


def swap_exe(new: Path, target: Path) -> None:
    """Replace `target` (possibly the running exe) with `new`. Windows lets a running exe be
    renamed but not overwritten, so move it aside first; roll back if the new one won't go in."""
    old = target.with_name(target.name + ".old")
    try:
        old.unlink(missing_ok=True)
        target.rename(old)
    except OSError as e:
        raise UpdateError(f"Couldn't replace {target.name}: {e}") from None
    try:
        os.replace(new, target)
    except OSError as e:
        try:
            old.rename(target)
        except OSError:
            pass
        raise UpdateError(f"Couldn't install the new version: {e}") from None


def apply_release(info: UpdateInfo) -> None:
    """Download the release exe next to the running one, verify it, and swap it in."""
    if not info.sha_url:
        raise UpdateError("The release has no checksum file, so it can't be verified.")
    target = exe_path()
    new = target.with_name(target.name + ".new")
    try:
        _download(info.asset_url, new)
        sha = paths.app_data_dir() / "update.sha256"
        _download(info.sha_url, sha)
        words = sha.read_text(encoding="utf-8", errors="replace").split()
        expected = words[0].lower() if words else ""
        h = hashlib.sha256()
        with open(new, "rb") as f:
            while chunk := f.read(1 << 20):
                h.update(chunk)
        if h.hexdigest() != expected:
            raise UpdateError("The downloaded update failed its checksum, so it wasn't installed.")
        swap_exe(new, target)
    finally:
        new.unlink(missing_ok=True)       # gone already after a successful swap


def relaunch_frozen() -> None:
    """Start the (new) exe; it waits for this process to exit before opening."""
    env = {**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"}   # don't reuse our onefile temp dir
    subprocess.Popen([sys.executable, RELAUNCH_ARG, str(os.getpid())], env=env,
                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True)


def install_pending_deps() -> None:
    """Install the recorded dependency list now (in this process). Raises UpdateError."""
    err = install_pending(_console_python(), pending_deps_file())
    if err:
        raise UpdateError(err)


def _python_variant(name: str) -> str:
    exe = Path(sys.executable)
    cand = exe.with_name(name)
    return str(cand) if cand.exists() else str(exe)


def _console_python() -> str:
    return _python_variant("python.exe")


def _windowed_python() -> str:
    return _python_variant("pythonw.exe")


def schedule_relaunch() -> None:
    """Start a helper that installs pending dependencies and relaunches the app once this
    process has exited."""
    if is_frozen():
        relaunch_frozen()
        return
    subprocess.Popen([_windowed_python(), "-m", "multitool.core.relaunch", str(os.getpid()),
                      _console_python(), _windowed_python(), str(ROOT), str(pending_deps_file())],
                     cwd=ROOT, creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
                     close_fds=True)


class Updater(QObject):
    """Background checks on a timer; signals are delivered on the GUI thread."""
    available = Signal(object)      # UpdateInfo
    check_failed = Signal(str)
    up_to_date = Signal()
    applied = Signal()
    apply_failed = Signal(str)
    busy = Signal()                 # a check was skipped: another check or the update is running

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = is_frozen() or is_git_checkout()
        self._info: UpdateInfo | None = None
        self._lock = threading.Lock()   # one git operation at a time
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check_now)

    def start(self, first_delay_ms: int = 5000):
        cleanup_old_exe()
        if self.enabled:
            QTimer.singleShot(first_delay_ms, self.check_now)
            self._timer.start(CHECK_INTERVAL_MS)

    def _run(self, fn, ok, fail, wait: bool, busy=None):
        def work():
            # A check skips if one is already running (busy() says so); an apply waits for it.
            if not self._lock.acquire(blocking=wait):
                if busy is not None:
                    busy()
                return
            try:
                result = fn()
            except Exception as e:  # noqa: BLE001 - report every failure to the UI
                fail(str(e))
            else:
                ok(result)
            finally:
                self._lock.release()
        threading.Thread(target=work, daemon=True).start()

    def check_now(self):
        if not self.enabled:
            self.check_failed.emit("This copy isn't a release build or a git checkout, so it can't update itself.")
            return
        def found(info):
            self._info = info
            self.available.emit(info) if info.behind else self.up_to_date.emit()
        self._run(check, found, self.check_failed.emit, wait=False, busy=self.busy.emit)

    def apply_update(self):
        self._run(lambda: apply(self._info), lambda _: self.applied.emit(),
                  self.apply_failed.emit, wait=True)
