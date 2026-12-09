"""Saved Regex tab: three panels side by side, each feeding the one to its left.

Characters — which groups each character's overlay shows, in order.
Groups     — named groups of presets, in the order the overlay's number keys use.
Saved Regex — every saved regex (from a builder's "Add to Saved Regex" or the clipboard).

Characters and Groups are expandable trees (each character or group holding its groups or
presets). Drag a preset row onto a group, or a group onto a character, and drag inside a panel to
reorder. The drag widgets never change their own items: a drop changes the store, and the store's
change signal rebuilds the views.
"""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QItemSelectionModel, Qt, QTimer
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QMessageBox, QPushButton, QSplitter, QTableWidget, QTableWidgetItem,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from multitool.core.characters import CharacterStore

from .generators import SEARCH_LIMIT
from .presets import SLOT_KEYS, PresetStore

DEFAULT_CHAR = "default"  # the tool's character name when no profile is current
_ID = Qt.UserRole


def _buttons(specs) -> tuple[QHBoxLayout, list[QPushButton]]:
    row, made = QHBoxLayout(), []
    for text, tip, slot in specs:
        b = QPushButton(text)
        b.setToolTip(tip)
        if slot is not None:
            b.clicked.connect(slot)
        row.addWidget(b)
        made.append(b)
    row.addStretch(1)
    return row, made


def _pane(title: QLabel, body: QWidget, buttons: QHBoxLayout | None = None) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    title.setWordWrap(True)
    lay.addWidget(title)
    lay.addWidget(body, 1)
    if buttons is not None:
        lay.addLayout(buttons)
    return w


def _end_drop(view: QAbstractItemView, event):
    """Accept a drop without letting Qt move or delete any items, and reset the view's drag state."""
    event.setDropAction(Qt.CopyAction)
    event.accept()
    view.stopAutoScroll()
    view.setState(QAbstractItemView.NoState)
    view.viewport().update()


class _DropTree(QTreeWidget):
    """A two-level tree (parents holding children) that takes drags from itself and from the
    panel to its right (`source`, whose dragged items' keys `source_keys()` gives).

    Several items can be selected (Ctrl/Shift+click) and dragged at once. A drop calls
    on_drop(kind, items, to_parent, index), where items is [(key, from_parent)]:
      kind "parent": parents moved to top-level `index` (only if parents_movable)
      kind "child":  children (from_parent = their parent, or None when from `source`)
                     put into `to_parent` before its child at `index`
    """

    def __init__(self, headers: list[str], on_drop: Callable, parents_movable: bool = True):
        super().__init__()
        self.source: QWidget | None = None
        self.source_keys: Callable[[], list[str]] = lambda: []
        self._on_drop = on_drop
        self.parents_movable = parents_movable
        self.expanded: set[str] = set()  # parent keys kept open across rebuilds
        self.setHeaderLabels(headers)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAutoExpandDelay(500)
        self.setExpandsOnDoubleClick(False)
        self.header().setSectionResizeMode(0, QHeaderView.Interactive)
        self.header().setStretchLastSection(True)
        self.setColumnWidth(0, 220)
        self.itemExpanded.connect(lambda it: self._note_expanded(it, True))
        self.itemCollapsed.connect(lambda it: self._note_expanded(it, False))

    def _note_expanded(self, item: QTreeWidgetItem, on: bool):
        key = item.data(0, _ID)
        (self.expanded.add if on else self.expanded.discard)(key)

    # ----- selection helpers
    @staticmethod
    def _pair(it: QTreeWidgetItem | None) -> tuple[str | None, str | None]:
        """(parent key, child key) of an item; child key is None for a parent."""
        if it is None:
            return None, None
        if it.parent() is None:
            return it.data(0, _ID), None
        return it.parent().data(0, _ID), it.data(0, _ID)

    def selected(self) -> list[tuple[str, str | None]]:
        """(parent key, child key) of every selected item, in tree order."""
        out = []
        for i in range(self.topLevelItemCount()):
            top = self.topLevelItem(i)
            if top.isSelected():
                out.append((top.data(0, _ID), None))
            out += [(top.data(0, _ID), top.child(j).data(0, _ID)) for j in range(top.childCount())
                    if top.child(j).isSelected()]
        return out

    def selected_parents(self) -> list[str]:
        return [p for p, c in self.selected() if c is None]

    def selected_children(self) -> list[tuple[str, str]]:
        return [(p, c) for p, c in self.selected() if c is not None]

    def current(self) -> tuple[str | None, str | None]:
        return self._pair(self.currentItem())

    def parent_item(self, key: str | None) -> QTreeWidgetItem | None:
        for i in range(self.topLevelItemCount()):
            if self.topLevelItem(i).data(0, _ID) == key:
                return self.topLevelItem(i)
        return None

    def fill(self, parents, mono: QFont | None = None):
        """parents: [(key, texts, drag_enabled, [(key, texts, tooltip)])]. Keeps the selection."""
        keep, cur = set(self.selected()), self.current()
        self.blockSignals(True)
        self.clear()
        flags = Qt.ItemIsEnabled | Qt.ItemIsSelectable
        current, picked = None, False
        for key, texts, draggable, kids in parents:
            top = QTreeWidgetItem(list(texts))
            top.setData(0, _ID, key)
            top.setFlags(flags | Qt.ItemIsDropEnabled | (Qt.ItemIsDragEnabled if draggable
                                                          else Qt.NoItemFlags))
            top.setForeground(1, Qt.gray)
            self.addTopLevelItem(top)
            items = [((key, None), top)]
            for kkey, ktexts, tip in kids:
                c = QTreeWidgetItem(top, list(ktexts))
                c.setData(0, _ID, kkey)
                c.setFlags(flags | Qt.ItemIsDragEnabled)
                if tip:
                    c.setToolTip(0, tip)
                    c.setToolTip(1, tip)
                if mono is not None:
                    c.setFont(1, mono)
                items.append(((key, kkey), c))
            top.setExpanded(key in self.expanded)
            for pair, it in items:
                if pair == cur:
                    current = it
                if pair in keep:
                    it.setSelected(True)
                    picked = True
        if current is None:  # the child went away: its parent, or else the first one
            current = self.parent_item(cur[0]) or self.topLevelItem(0)
        if current is not None:
            if picked:
                self.setCurrentItem(current, 0, QItemSelectionModel.NoUpdate)
            else:
                self.setCurrentItem(current)
        self.blockSignals(False)
        self.itemSelectionChanged.emit()

    # ----- drag and drop
    def _dragged(self, event) -> tuple[str, list[tuple[str, str | None]]] | None:
        """(kind, [(key, from_parent)]) of what is being dragged, or None if it can't drop here."""
        if self.source is not None and event.source() is self.source:
            keys = self.source_keys()
            return ("child", [(k, None) for k in keys]) if keys else None
        if event.source() is self:
            sel = self.selected()
            tops = [(p, None) for p, c in sel if c is None]
            if tops:  # parents win: a child under a dragged parent goes along with it
                return ("parent", tops) if self.parents_movable else None
            return ("child", [(c, p) for p, c in sel]) if sel else None
        return None

    def dragEnterEvent(self, event):
        if self._dragged(event) is None:
            event.ignore()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)
        what = self._dragged(event)
        if what is None or (what[0] == "child"
                            and self.itemAt(event.position().toPoint()) is None):
            event.ignore()  # a child has to land in a parent

    def dropEvent(self, event):
        what = self._dragged(event)
        target = self._target(event, what[0]) if what else None
        if target is not None:
            kind, items = what
            to_parent, index = target
            if kind == "child":
                self.expanded.add(to_parent)
            self._on_drop(kind, items, to_parent, index)
        _end_drop(self, event)

    def _target(self, event, kind: str) -> tuple[str | None, int] | None:
        it = self.itemAt(event.position().toPoint())
        ind = self.dropIndicatorPosition()
        above = ind == QAbstractItemView.AboveItem
        if kind == "parent":
            if it is None:
                return None, self.topLevelItemCount()
            top = it if it.parent() is None else it.parent()
            idx = self.indexOfTopLevelItem(top)
            return None, idx if (above and it is top) else idx + 1
        if it is None:
            return None
        if it.parent() is not None:  # between two children
            parent = it.parent()
            row = parent.indexOfChild(it)
            return parent.data(0, _ID), row if above else row + 1
        idx = self.indexOfTopLevelItem(it)
        if above and idx > 0 and self.topLevelItem(idx - 1).isExpanded():
            prev = self.topLevelItem(idx - 1)  # just under the last child of the open one above
            return prev.data(0, _ID), prev.childCount()
        if ind == QAbstractItemView.BelowItem and it.isExpanded():
            return it.data(0, _ID), 0  # just above its first child
        return it.data(0, _ID), it.childCount()  # onto a parent: the end of it


class _RowDragTable(QTableWidget):
    """A table whose selected rows are reordered by dragging: calls on_move(to_row). Its rows
    can also be dragged out onto a _DropTree."""

    def __init__(self, columns: int, on_move: Callable[[int], None]):
        super().__init__(0, columns)
        self._on_move = on_move
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropOverwriteMode(False)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)

    def dragEnterEvent(self, event):
        if event.source() is not self:
            event.ignore()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        super().dragMoveEvent(event)
        if event.source() is not self:
            event.ignore()

    def dropEvent(self, event):
        if event.source() is self and self.selected_rows():
            pos = event.position().toPoint()
            row = self.rowAt(pos.y())
            if row < 0:
                row = self.rowCount()
            else:
                ind = self.dropIndicatorPosition()
                lower = pos.y() > self.visualRect(self.model().index(row, 0)).center().y()
                if ind == QAbstractItemView.BelowItem or (ind == QAbstractItemView.OnItem and lower):
                    row += 1
            self._on_move(row)
        _end_drop(self, event)

    def selected_rows(self) -> list[int]:
        return sorted(i.row() for i in self.selectionModel().selectedRows())

    def select_rows(self, rows: list[int], current: int | None):
        sm, model = self.selectionModel(), self.model()
        sm.clearSelection()
        for r in rows:
            sm.select(model.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        if current is not None:
            sm.setCurrentIndex(model.index(current, 0), QItemSelectionModel.NoUpdate)


class PresetsPage(QWidget):
    def __init__(self, store: PresetStore, slot_modifier: Callable[[], str],
                 characters: CharacterStore | None = None):
        super().__init__()
        self.store = store
        self.slot_modifier = slot_modifier
        self.characters = characters
        self._filling = False
        # Deferred refresh: store changes can come from inside a table edit or a drop. A direct
        # refresh() cancels it, so it can't rebuild a view (and close an editor) afterwards.
        self._refresh_timer = QTimer(self, singleShot=True, interval=0)
        self._refresh_timer.timeout.connect(self.refresh)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        self._mono = mono

        lay = QVBoxLayout(self)
        intro = QLabel("Save regexes in <b>Saved Regex</b> (a builder's <b>Add to Saved Regex</b>, or "
                       "<b>Add from clipboard</b>), drag them onto <b>Groups</b>, then drag groups "
                       "onto your <b>Characters</b> to show them in the overlay. In game, click a "
                       "group to highlight it and press the modifier + the row number to paste "
                       "that regex.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:gray;")
        lay.addWidget(intro)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setTextFormat(Qt.PlainText)
        self.warning.setStyleSheet("color:#ff8f80;")
        lay.addWidget(self.warning)

        self.panels = QSplitter(Qt.Horizontal)
        self.panels.setChildrenCollapsible(False)
        self.panels.addWidget(self._build_characters())
        self.panels.addWidget(self._build_groups())
        self.panels.addWidget(self._build_presets())
        self.panels.setSizes([280, 360, 360])
        lay.addWidget(self.panels, 1)
        # keep the three columns' content level: every title takes the tallest title's height
        self._titles = [self.chars_title, self.group_title, self.presets_title]
        self._syncing = False
        for t in self._titles:
            t.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            t.installEventFilter(self)
        # each panel drags into the one on its left
        self.group_tree.source, self.group_tree.source_keys = self.table, self._selected_presets
        self.chars.source, self.chars.source_keys = self.group_tree, self.group_tree.selected_parents

        store.changed.connect(self._schedule_refresh)
        if characters is not None:
            characters.changed.connect(self._schedule_refresh)
            if characters.current():
                self.chars.expanded.add(characters.current())
        self.refresh()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize and obj in getattr(self, "_titles", ()):
            self._sync_titles()
        return super().eventFilter(obj, event)

    def _sync_titles(self):
        if self._syncing:
            return
        self._syncing = True
        try:
            for t in self._titles:
                t.setMinimumHeight(0)
            h = max(t.heightForWidth(t.width()) for t in self._titles)
            for t in self._titles:
                t.setMinimumHeight(h)
        finally:
            self._syncing = False

    # ================================================================ building
    def _build_characters(self) -> QWidget:
        self.chars = _DropTree(["Character / group", ""], self._chars_drop,
                               parents_movable=False)
        self.chars.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        row, b = _buttons((("Remove", "Remove the selected groups from those characters' "
                                      "overlays (the groups are kept)", self._char_remove),))
        self.char_remove_button = b[0]
        self.chars.itemSelectionChanged.connect(self._update_buttons)
        self.chars_title = QLabel("<b>Characters</b> — drag groups here from the middle, in the "
                                  "order the overlay shows them. Add or rename characters in the "
                                  "Characters tool.")
        return _pane(self.chars_title, self.chars, row)

    def _build_groups(self) -> QWidget:
        self.group_tree = _DropTree(["Group / regex", "Regex"], self._groups_drop)
        self.group_tree.itemDoubleClicked.connect(self._group_double_clicked)
        row, b = _buttons((("New group…", "New group", self._new_group),
                           ("Rename…", "Rename the selected group", self._rename_group),
                           ("Remove", "Remove the selected regexes from their groups, and delete "
                                      "the selected groups (their saved regexes are kept)",
                            self._group_remove)))
        self.rename_button, self.group_remove_button = b[1:]
        self.group_tree.itemSelectionChanged.connect(self._update_buttons)
        self.group_title = QLabel()
        return _pane(self.group_title, self.group_tree, row)

    def _selected_presets(self) -> list[str]:
        """Ids of the selected preset rows, top to bottom."""
        return [self.table.item(r, 0).data(_ID) for r in self.table.selected_rows()
                if self.table.item(r, 0)]

    def _build_presets(self) -> QWidget:
        self.presets_title = title = QLabel(
            "<b>Saved Regex</b> — drag onto a group, or drag to reorder. Ctrl- or "
            "Shift-click to pick several. Double-click a name or regex to edit it.")
        self.table = _RowDragTable(3, self._preset_dropped)
        self.table.setHorizontalHeaderLabels(["Name", "Regex", "Chars"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Interactive)
        hh.setSectionResizeMode(1, QHeaderView.Stretch)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.setColumnWidth(0, 170)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
                                   | QAbstractItemView.AnyKeyPressed)
        self.table.itemChanged.connect(self._cell_edited)
        row, b = _buttons((("Add", "Add an empty regex", self._add_preset),
                           ("Add from clipboard", "Add the copied regex", self._add_clipboard),
                           ("Copy", "Copy the current regex", self._copy_preset),
                           ("Delete", "Delete the selected regexes", self._delete_preset)))
        self.copy_button, self.delete_button = b[2:]
        self.table.itemSelectionChanged.connect(self._update_buttons)
        return _pane(title, self.table, row)

    # ================================================================ refresh
    def _schedule_refresh(self):
        self._refresh_timer.start()

    def _warning_text(self) -> str:
        if self.store.save_error:
            return self.store.save_error
        if self.store.backup_path:
            return (f"The presets file couldn't be read, so it was copied to "
                    f"{self.store.backup_path} before starting empty.")
        return ""

    def refresh(self):
        self._refresh_timer.stop()
        text = self._warning_text()
        self.warning.setText(text)
        self.warning.setVisible(bool(text))
        self._fill_chars()
        self._fill_groups()
        self._fill_presets()
        self._update_buttons()

    def _character_names(self) -> list[str]:
        """The character profiles, plus "default" (what the overlay uses while no profile is
        current) whenever it is in use or still holds groups, so those stay reachable."""
        names = self.characters.names() if self.characters is not None else []
        current = self.characters.current() if self.characters is not None else ""
        if DEFAULT_CHAR not in names and (not current or self.store.overlay_groups(DEFAULT_CHAR)):
            names = names + [DEFAULT_CHAR]
        return names

    @staticmethod
    def _count(n: int, word: str) -> str:
        return f"{n} {word}{'' if n == 1 else 's'}"

    def _fill_chars(self):
        current = self.characters.current() if self.characters is not None else ""
        parents = []
        for name in self._character_names():
            groups = self.store.overlay_groups(name)
            active = self.store.active_group(name)
            kids = [(g["id"], (g["name"] + ("  — highlighted" if active and active["id"] == g["id"]
                                            else ""), self._count(len(g["presets"]), "preset")),
                     "") for g in groups]
            label = name + ("  — current" if name == current else "")
            parents.append((name, (label, self._count(len(groups), "group")), False, kids))
        self.chars.fill(parents)

    def _fill_groups(self):
        mod = self.slot_modifier()
        self.group_title.setText(
            f"<b>Groups</b> — drag saved regexes here from the right, and drag a group onto a "
            f"character. The number before a regex is its key in game: {mod}+number "
            f"(the 10th is {mod}+0).")
        if getattr(self, "_titles", None):
            self._sync_titles()
        parents = []
        for g in self.store.groups:
            entries = self.store.entries(g["id"])
            kids = [(p["id"], (f"{SLOT_KEYS[r] if r < len(SLOT_KEYS) else '–'}   {p['name']}",
                               p["regex"]), p["regex"]) for r, p in enumerate(entries)]
            parents.append((g["id"], (g["name"], self._count(len(entries), "preset")), True, kids))
        self.group_tree.fill(parents, self._mono)

    def _fill_presets(self):
        keep, cur = set(self._selected_presets()), self._table_id(self.table)
        rows, current = [], None
        self._filling = True
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r, p in enumerate(self.store.presets):
            self.table.insertRow(r)
            name = QTableWidgetItem(p["name"])
            name.setData(_ID, p["id"])
            regex = QTableWidgetItem(p["regex"])
            regex.setFont(self._mono)
            regex.setToolTip(p["regex"])
            n = len(p["regex"])
            chars = QTableWidgetItem(str(n))
            chars.setFlags(chars.flags() & ~Qt.ItemIsEditable)
            chars.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if n > SEARCH_LIMIT:
                chars.setForeground(Qt.red)
                chars.setToolTip(f"Longer than the game's {SEARCH_LIMIT}-character limit")
            for c, it in enumerate((name, regex, chars)):
                self.table.setItem(r, c, it)
            if p["id"] in keep:
                rows.append(r)
            if p["id"] == cur:
                current = r
        self.table.select_rows(rows, current)
        self.table.blockSignals(False)
        self._filling = False

    def _update_buttons(self):
        self.char_remove_button.setEnabled(bool(self.chars.selected_children()))
        sel = self.group_tree.selected()
        self.group_remove_button.setEnabled(bool(sel))
        self.rename_button.setEnabled(len(sel) == 1 and sel[0][1] is None)
        rows = self.table.selected_rows()
        self.delete_button.setEnabled(bool(rows))
        self.copy_button.setEnabled(self.table.currentRow() >= 0)

    @staticmethod
    def _table_id(table: QTableWidget) -> str | None:
        row = table.currentRow()
        it = table.item(row, 0) if row >= 0 else None
        return it.data(_ID) if it else None

    # ================================================================ characters
    def _chars_drop(self, kind, items, to_char, index):
        if kind == "child" and to_char:
            self.store.place_char_group(to_char, [k for k, _ in items], index,
                                        [f for _, f in items])

    def _char_remove(self):
        by_char: dict[str, list[str]] = {}
        for char, gid in self.chars.selected_children():
            by_char.setdefault(char, []).append(gid)
        with self.store.batch():
            for char, gids in by_char.items():
                self.store.hide_group(char, gids)

    # ================================================================ groups
    def _groups_drop(self, kind, items, to_gid, index):
        keys = [k for k, _ in items]
        if kind == "parent":
            self.store.place_group(keys, index)
        elif to_gid:
            self.store.place_in_group(to_gid, keys, index, [f for _, f in items])

    def _group_double_clicked(self, item: QTreeWidgetItem, _col: int):
        if item.parent() is None:
            self._rename_group()

    def _new_group(self):
        name, ok = QInputDialog.getText(self, "New group", "Group name:",
                                        text=f"Group {len(self.store.groups) + 1}")
        if ok and name.strip():
            g = self.store.add_group(name.strip())
            self.refresh()
            self.group_tree.setCurrentItem(self.group_tree.parent_item(g["id"]))

    def _rename_group(self):
        gid, pid = self.group_tree.current()
        g = self.store.group(gid) if pid is None else None
        if not g:
            return
        name, ok = QInputDialog.getText(self, "Rename group", "Group name:", text=g["name"])
        if ok and name.strip():
            self.store.rename_group(g["id"], name.strip())

    def _group_remove(self):
        """Delete the selected groups and take the selected presets out of their groups."""
        groups = [g for g in map(self.store.group, self.group_tree.selected_parents()) if g]
        doomed = {g["id"] for g in groups}
        by_group: dict[str, list[str]] = {}
        for gid, pid in self.group_tree.selected_children():
            if gid not in doomed:
                by_group.setdefault(gid, []).append(pid)
        if groups:
            names = ", ".join(f"“{g['name']}”" for g in groups[:5])
            names += f" and {len(groups) - 5} more" if len(groups) > 5 else ""
            what = "the group" if len(groups) == 1 else f"{len(groups)} groups:"
            also = (f"\n{sum(map(len, by_group.values()))} selected regex(es) will also be "
                    "taken out of their groups." if by_group else "")
            if QMessageBox.question(
                    self, "Delete groups",
                    f"Delete {what} {names}? Their saved regexes are kept.\nThey are also removed "
                    f"from every character's overlay.{also}") != QMessageBox.Yes:
                return
        with self.store.batch():
            for gid, pids in by_group.items():
                self.store.remove_from_group(gid, pids)
            if groups:
                self.store.remove_group(list(doomed))

    # ================================================================ presets
    def _add(self, name: str, regex: str, edit_name: bool):
        self.store.add_preset(name, regex)
        self.refresh()
        row = len(self.store.presets) - 1
        self.table.selectRow(row)
        if edit_name:
            self.table.editItem(self.table.item(row, 0))

    def _add_preset(self):
        self._add("New regex", "", edit_name=True)

    def _add_clipboard(self):
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            QMessageBox.information(self, "Saved Regex", "The clipboard is empty. Copy a regex from a "
                                                     "builder tab first.")
            return
        name, ok = QInputDialog.getText(self, "Add regex", "Name for this regex:")
        if ok:
            self._add(name.strip() or "Regex", text, edit_name=False)

    def _cell_edited(self, item: QTableWidgetItem):
        if self._filling:
            return
        id_item = self.table.item(item.row(), 0)
        field = {0: "name", 1: "regex"}.get(item.column())
        if id_item and field:
            text = item.text().strip()
            if text != item.text():         # show what is saved, even when nothing else changed
                self._filling = True
                item.setText(text)
                self._filling = False
            self.store.update_preset(id_item.data(_ID), **{field: text})

    def _preset_dropped(self, to_row: int):
        pids = self._selected_presets()
        if pids:
            self.store.place_preset(pids, to_row)

    def _copy_preset(self):
        p = self.store.preset(self._table_id(self.table))
        if p:
            QGuiApplication.clipboard().setText(p["regex"])

    def _delete_preset(self):
        """Delete the selected presets, asking first if any of them is in a group."""
        presets = [p for p in map(self.store.preset, self._selected_presets()) if p]
        if not presets:
            return
        used = [p for p in presets if self.store.groups_using(p["id"])]
        if used:
            if len(presets) == 1:
                groups = self.store.groups_using(used[0]["id"])
                text = (f"“{used[0]['name']}” is in {len(groups)} group(s): "
                        f"{', '.join(g['name'] for g in groups)}.\nDelete it from all of them?")
            else:
                text = (f"Delete {len(presets)} saved regexes? {len(used)} of them are in groups and "
                        "will be removed from those groups too.")
            if QMessageBox.question(self, "Delete saved regexes", text) != QMessageBox.Yes:
                return
        self.store.remove_preset([p["id"] for p in presets])
