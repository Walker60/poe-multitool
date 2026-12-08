"""Tiny launcher that scripts/build_exe.py turns into "PoE MultiTool.exe".

It starts the app from the source checkout next to it (pythonw -m multitool), so updates
pulled by the in-app Update button take effect without rebuilding the exe.
Uses only the standard library to keep the exe small.
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
from pathlib import Path

DETACHED = 0x00000008 | 0x00000200   # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


def _here() -> Path:
    return Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent


def find_root(start: Path) -> Path | None:
    for d in (start, *start.parents):
        if (d / "multitool" / "__init__.py").exists():
            return d
    return None


def find_python(root: Path, exe_dir: Path) -> str | None:
    cands = [root / ".venv" / "Scripts" / "pythonw.exe"]
    cfg = exe_dir / "launcher.cfg"          # written by build_exe.py: the Python it was built with
    if cfg.exists():
        cands.append(Path(cfg.read_text(encoding="utf-8").strip()))
    for c in cands:
        if c.exists():
            return str(c)
    return shutil.which("pythonw") or shutil.which("pyw")


def _error(msg: str) -> int:
    ctypes.windll.user32.MessageBoxW(None, msg, "PoE MultiTool", 0x10)
    return 1


def main() -> int:
    exe_dir = _here()
    root = find_root(exe_dir)
    if root is None:
        return _error(f"Couldn't find the MultiTool source folder from {exe_dir}.\n"
                      "Keep the exe inside the poe-multitool folder.")
    py = find_python(root, exe_dir)
    if py is None:
        return _error("Couldn't find Python (pythonw.exe). Install Python 3.11+ and rebuild the exe "
                      "with: python scripts/build_exe.py")
    try:
        subprocess.Popen([py, "-m", "multitool", *sys.argv[1:]], cwd=root, creationflags=DETACHED,
                         close_fds=True)
    except OSError as e:
        return _error(f"Couldn't start MultiTool with {py}:\n{e}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
