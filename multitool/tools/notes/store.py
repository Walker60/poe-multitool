"""The user's notes, kept in notes.json in the app data folder:
  {"notes": [{"id": "<id>", "title": "<title>", "html": "<rich text>"}, ...]}
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from multitool.core import jsonfile, paths

DEFAULT_TITLE = "Notes"


def clean_html(html: str) -> str:
    """Drop the font Qt writes on <body>, so a note shows in the editor's own font and size
    (the overlay and the main window use different ones, and the size is a setting)."""
    return re.sub(r'<body style="[^"]*"', "<body", html, count=1)


class NotesStore(QObject):
    changed = Signal()                  # a note was added, renamed or deleted
    note_edited = Signal(str, object)   # (note id, the editor that changed it)

    def __init__(self, path: Path | None = None):
        super().__init__()
        self.path = path or (paths.app_data_dir() / "notes.json")
        self.notes: list[dict] = []
        data, self._read_error = jsonfile.load(self.path, "notes")
        if data is not None:
            try:
                for n in data.get("notes", []):
                    if isinstance(n, dict) and isinstance(n.get("id"), str) and n["id"]:
                        self.notes.append({"id": n["id"], "title": str(n.get("title") or DEFAULT_TITLE),
                                           "html": n.get("html") if isinstance(n.get("html"), str) else ""})
            except (AttributeError, TypeError):
                self.notes = []
                jsonfile.set_aside(self.path)
        self.save_error = self._read_error

    def _save(self) -> None:
        if self._read_error:            # the file is there but unreadable: don't overwrite it
            self.save_error = self._read_error
            return
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps({"notes": self.notes}, indent=2), encoding="utf-8")
            tmp.replace(self.path)
            self.save_error = ""
        except OSError as e:            # locked by antivirus / a sync tool: the next edit retries
            self.save_error = f"Couldn't save notes: {e}"

    # ----- reading -----
    def ids(self) -> list[str]:
        return [n["id"] for n in self.notes]

    def get(self, note_id: str) -> dict | None:
        return next((n for n in self.notes if n["id"] == note_id), None)

    def title(self, note_id: str) -> str:
        n = self.get(note_id)
        return n["title"] if n else ""

    def html(self, note_id: str) -> str:
        n = self.get(note_id)
        return n["html"] if n else ""

    def ensure_one(self) -> str:
        """The first note's id, creating an empty note when there are none."""
        return self.notes[0]["id"] if self.notes else self.add(DEFAULT_TITLE)

    # ----- changing -----
    def add(self, title: str) -> str:
        note_id = uuid.uuid4().hex[:12]
        self.notes.append({"id": note_id, "title": title.strip() or DEFAULT_TITLE, "html": ""})
        self._save()
        self.changed.emit()
        return note_id

    def rename(self, note_id: str, title: str) -> None:
        n = self.get(note_id)
        title = title.strip()
        if n and title and title != n["title"]:
            n["title"] = title
            self._save()
            self.changed.emit()

    def delete(self, note_id: str) -> None:
        n = self.get(note_id)
        if n:
            self.notes.remove(n)
            self._save()
            self.changed.emit()

    def reorder(self, ids: list[str]) -> None:
        """Put the notes in the order of `ids` (notes it leaves out go last)."""
        rank = {note_id: i for i, note_id in enumerate(ids)}
        order = sorted(self.notes, key=lambda n: rank.get(n["id"], len(rank)))
        if order != self.notes:
            self.notes = order
            self._save()
            self.changed.emit()

    def set_html(self, note_id: str, html: str, source: object = None) -> None:
        n = self.get(note_id)
        html = clean_html(html)
        if n and n["html"] != html:
            n["html"] = html
            self._save()
            self.note_edited.emit(note_id, source)
