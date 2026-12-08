"""Build "PoE MultiTool.exe" in the repo root.

Usage:  python scripts/build_exe.py      (needs: pip install pyinstaller)

The exe is a small launcher for the source checkout, so there's no need to rebuild it after
updating: the app's Update button pulls new code and the exe runs it next time.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
NAME = "PoE MultiTool"
WORK = ROOT / "build" / "launcher"


def make_icon(path: Path) -> bool:
    try:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication.instance() or QGuiApplication([])  # painting needs an app
        from multitool.app import _make_icon
        ok = _make_icon(256).pixmap(256, 256).save(str(path), "ICO")
        del app
        return ok
    except Exception as e:  # noqa: BLE001 - an icon is optional
        print(f"(no icon: {e})")
        return False


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    icon = WORK / "multitool.ico"
    args = [sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole", "--noconfirm",
            "--name", NAME, "--distpath", str(ROOT), "--workpath", str(WORK / "work"),
            "--specpath", str(WORK)]
    if make_icon(icon):
        args += ["--icon", str(icon)]
    args.append(str(ROOT / "scripts" / "launcher.py"))
    if subprocess.run(args).returncode != 0:
        print("PyInstaller failed. Install it with: python -m pip install pyinstaller")
        return 1
    pyw = Path(sys.executable).with_name("pythonw.exe")
    (ROOT / "launcher.cfg").write_text(str(pyw if pyw.exists() else sys.executable), encoding="utf-8")
    shutil.rmtree(WORK / "work", ignore_errors=True)
    print(f"\nBuilt {ROOT / (NAME + '.exe')}  (runs Python: {(ROOT / 'launcher.cfg').read_text()})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
