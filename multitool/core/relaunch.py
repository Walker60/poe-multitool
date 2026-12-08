"""Detached helper the updater starts: finish the update once the app has exited, then relaunch.

Run as `python -m multitool.core.relaunch <pid> <console_python> <windowed_python> <root> <pending>`.
Standard library only: it must not load PySide6 (or anything pip may be upgrading), so the
dependency install can replace files the old app process had locked.
"""
from __future__ import annotations

import ctypes
import json
import subprocess
import sys
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
SYNCHRONIZE = 0x00100000
EXIT_WAIT_MS = 120_000
PIP_TIMEOUT_S = 600


def install_pending(console_python: str, pending: Path) -> str | None:
    """pip-install the dependency list saved in `pending`. Returns an error message, or None.

    The file is removed only after a successful install, so a failed install is retried by
    the next update (or relaunch) instead of being forgotten.
    """
    try:
        deps = json.loads(pending.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        return f"Couldn't read the pending dependency list: {e}"
    if deps:
        try:
            r = subprocess.run([console_python, "-m", "pip", "install", "--quiet", *deps],
                               capture_output=True, text=True, encoding="utf-8", errors="replace",
                               stdin=subprocess.DEVNULL, timeout=PIP_TIMEOUT_S,
                               creationflags=CREATE_NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired) as e:
            return f"Installing dependencies failed: {e}"
        if r.returncode != 0:
            return ("Installing dependencies failed:\n"
                    + (r.stderr or r.stdout).strip()[-1500:])
    try:
        pending.unlink()
    except OSError:
        pass
    return None


def _wait_for_exit(pid: int) -> None:
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(SYNCHRONIZE, False, pid)
    if h:
        k.WaitForSingleObject(h, EXIT_WAIT_MS)
        k.CloseHandle(h)


def main(argv: list[str]) -> int:
    pid, console_py, windowed_py, root, pending = argv
    _wait_for_exit(int(pid))
    err = install_pending(console_py, Path(pending))
    if err:
        try:
            deps = " ".join(f'"{d}"' for d in json.loads(Path(pending).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            deps = "<dependencies from pyproject.toml>"
        ctypes.windll.user32.MessageBoxW(
            None, f"MultiTool updated its code, but:\n{err}\n\n"
            f"If MultiTool doesn't start, run this in a terminal and reopen it:\n"
            f"\"{console_py}\" -m pip install {deps}", "PoE MultiTool", 0x30)
    subprocess.Popen([windowed_py, "-m", "multitool"], cwd=root,
                     creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP, close_fds=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
