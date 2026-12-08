"""Self-update from the git checkout the app runs from.

Checks the current branch's upstream (e.g. origin/main) for new commits, pulls them
fast-forward only, installs any changed dependencies, then relaunches the app.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

ROOT = Path(__file__).resolve().parents[2]
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CHECK_INTERVAL_MS = 30 * 60 * 1000


class UpdateError(Exception):
    pass


@dataclass
class UpdateInfo:
    behind: int = 0
    subjects: list[str] = field(default_factory=list)


def _git(*args: str, timeout: int = 60) -> str:
    try:
        r = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                           timeout=timeout, creationflags=_NO_WINDOW)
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


def apply() -> None:
    """Pull the new commits; install dependencies if pyproject.toml's list changed."""
    old_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    _git("pull", "--ff-only", "--quiet", timeout=180)
    new_deps = _dependencies((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    if new_deps and new_deps != old_deps:
        r = subprocess.run([_console_python(), "-m", "pip", "install", "--quiet", *new_deps],
                           capture_output=True, text=True, timeout=600, creationflags=_NO_WINDOW)
        if r.returncode != 0:
            raise UpdateError("Updated the code, but installing dependencies failed:\n"
                              + (r.stderr or r.stdout).strip()[-1500:])


def _python_variant(name: str) -> str:
    exe = Path(sys.executable)
    cand = exe.with_name(name)
    return str(cand) if cand.exists() else str(exe)


def _console_python() -> str:
    return _python_variant("python.exe")


def _windowed_python() -> str:
    return _python_variant("pythonw.exe")


# Runs in a detached helper: wait for the old process to exit, then start the app again.
_RELAUNCH = r"""
import ctypes, subprocess, sys
pid, py, root = int(sys.argv[1]), sys.argv[2], sys.argv[3]
k = ctypes.windll.kernel32
h = k.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
if h:
    k.WaitForSingleObject(h, 30000)
    k.CloseHandle(h)
subprocess.Popen([py, "-m", "multitool"], cwd=root, creationflags=0x00000008 | 0x00000200)
"""


def schedule_relaunch() -> None:
    """Start a helper that relaunches the app once this process has exited."""
    py = _windowed_python()
    subprocess.Popen([py, "-c", _RELAUNCH, str(os.getpid()), py, str(ROOT)], cwd=ROOT,
                     creationflags=0x00000008 | 0x00000200 | _NO_WINDOW,  # DETACHED | NEW_GROUP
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
