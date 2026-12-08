"""Self-update from the git checkout the app runs from.

Checks the current branch's upstream (e.g. origin/main) for new commits, pulls them
fast-forward only, then relaunches the app. Changed dependencies are installed by the
relaunch helper (multitool/core/relaunch.py) after this process has exited, so pip can
replace packages (e.g. PySide6) that the running app has loaded.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from . import paths
from .relaunch import CREATE_NEW_PROCESS_GROUP, DETACHED_PROCESS, install_pending

ROOT = Path(__file__).resolve().parents[2]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHECK_INTERVAL_MS = 30 * 60 * 1000
# Never let a background fetch pop up a credential prompt (terminal or Git Credential Manager).
_GIT_ENV = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    behind: int = 0
    subjects: list[str] = field(default_factory=list)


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


def check() -> UpdateInfo:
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


def apply() -> None:
    """Pull the new commits. If pyproject.toml's dependencies changed, or an earlier install
    never finished, record them for install_pending() / the relaunch helper."""
    old_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    _git("pull", "--ff-only", "--quiet", timeout=180)
    new_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pending = pending_deps_file()
    if new_deps and (new_deps != old_deps or pending.exists()):
        pending.write_text(json.dumps(new_deps), encoding="utf-8")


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

    def __init__(self, parent=None):
        super().__init__(parent)
        self.enabled = is_git_checkout()
        self._lock = threading.Lock()   # one git operation at a time
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check_now)

    def start(self, first_delay_ms: int = 5000):
        if self.enabled:
            QTimer.singleShot(first_delay_ms, self.check_now)
            self._timer.start(CHECK_INTERVAL_MS)

    def _run(self, fn, ok, fail, wait: bool):
        def work():
            # A check skips if git is busy; an apply waits for a running check to finish.
            if not self._lock.acquire(blocking=wait):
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
            self.check_failed.emit("This copy isn't a git checkout, so it can't update itself.")
            return
        self._run(check,
                  lambda info: self.available.emit(info) if info.behind else self.up_to_date.emit(),
                  self.check_failed.emit, wait=False)

    def apply_update(self):
        self._run(apply, lambda _: self.applied.emit(), self.apply_failed.emit, wait=True)
