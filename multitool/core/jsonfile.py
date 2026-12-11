"""Reading a JSON save file without ever losing it.

A file that exists but can't be read right now (locked by antivirus or a sync tool) must not be
saved over: the store keeps its changes in memory instead. A file that reads but isn't valid JSON,
or holds the wrong shape, is set aside as `<name>.bad` before the store starts afresh.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from . import paths

READ_TRIES = 5          # a file briefly locked by antivirus / a sync tool
READ_RETRY_S = 0.1


def load(path: Path, what: str) -> tuple[Any, str]:
    """(data, error). data is None when the file is missing or was set aside as unusable.
    error is non-empty when the file exists but couldn't be read: don't save over it."""
    path = Path(path)
    for attempt in range(READ_TRIES):
        try:
            text = path.read_text(encoding="utf-8")
            break
        except FileNotFoundError:
            return None, ""
        except OSError as e:
            if attempt == READ_TRIES - 1:
                return None, f"Couldn't read {what} ({e.strerror or e}); changes won't be saved " \
                             f"until MultiTool restarts."
            time.sleep(READ_RETRY_S)
    try:
        return json.loads(text), ""
    except ValueError:
        set_aside(path)
        return None, ""


def set_aside(path: Path) -> None:
    """Keep a copy of a file we couldn't use, before the next save replaces it."""
    try:
        Path(path).replace(paths.backup_name(Path(path), ".bad"))
    except OSError:
        pass
