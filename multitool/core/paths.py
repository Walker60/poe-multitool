"""Filesystem locations: app data dir and default game log paths."""
from __future__ import annotations

import os
import re
from pathlib import Path

GAMES = {"poe1": "Path of Exile", "poe2": "Path of Exile 2"}


def app_data_dir() -> Path:
    base = os.environ.get("MULTITOOL_HOME") or os.path.join(
        os.environ.get("APPDATA", str(Path.home())), "MultiTool")
    p = Path(base)
    p.mkdir(parents=True, exist_ok=True)
    return p


def backup_name(path: Path, suffix: str) -> Path:
    """A free name for a copy of `path` set aside as unreadable: `<name><suffix>`, then
    `<name>.<timestamp><suffix>`, so a later failure never overwrites an earlier copy."""
    first = path.with_name(path.name + suffix)
    if not first.exists():
        return first
    import time
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out, n = path.with_name(f"{path.name}.{stamp}{suffix}"), 1
    while out.exists():
        out, n = path.with_name(f"{path.name}.{stamp}-{n}{suffix}"), n + 1
    return out


def _steam_root_from_registry() -> Path | None:
    """Steam's install folder as Steam records it (finds installs outside Program Files)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            value, _ = winreg.QueryValueEx(k, "SteamPath")
    except (ImportError, OSError):
        return None
    return Path(value) if isinstance(value, str) and value else None


def _steam_libraries() -> list[Path]:
    roots = [Path(r"C:\Program Files (x86)\Steam"), Path(r"C:\Program Files\Steam")]
    reg = _steam_root_from_registry()
    if reg is not None and all(str(reg).lower() != str(r).lower() for r in roots):
        roots.insert(0, reg)
    libs: list[Path] = []
    for root in roots:
        if not root.exists():
            continue
        libs.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        try:
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
        except OSError:
            pass
    return libs


def candidate_log_paths(game: str) -> list[Path]:
    folder = GAMES.get(game)
    if folder is None:
        return []
    cands = [lib / "steamapps" / "common" / folder / "logs" / "Client.txt" for lib in _steam_libraries()]
    for pf in (r"C:\Program Files (x86)", r"C:\Program Files"):
        cands.append(Path(pf) / "Grinding Gear Games" / folder / "logs" / "Client.txt")
    cands.append(Path(r"C:\Games") / folder / "logs" / "Client.txt")
    seen: set[str] = set()
    out = []
    for c in cands:
        k = str(c).lower()
        if k not in seen:
            seen.add(k)
            out.append(c)
    return out


def detect_log_path(game: str) -> Path | None:
    return next((p for p in candidate_log_paths(game) if p.exists()), None)
