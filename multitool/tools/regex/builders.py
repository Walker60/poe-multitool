"""The four builder pages (Vendor, Waystone, Tablet, Relic) and their shared widgets."""
from __future__ import annotations

import copy
from typing import Any, Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication, QIntValidator
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
                               QRadioButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import generators as gen

PRICE_CURRENCIES = ["exalted", "divine"]


# ---------------------------------------------------------------- small helpers
def _get(cfg: dict, path: tuple) -> Any:
    node: Any = cfg
    for p in path:
        if isinstance(node, dict):
            node = node.get(p)
        elif isinstance(node, list) and isinstance(p, int) and p < len(node):
            node = node[p]
        else:
            return None
    return node


def _set(cfg: dict, path: tuple, value: Any) -> None:
    node = cfg
    for p in path[:-1]:
        node = node.setdefault(p, {})
    node[path[-1]] = value


def _section_label(text: str, spaced: bool = True) -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet("color:#8a8f98; font-weight:600;" + (" margin-top:6px;" if spaced else ""))
    return lbl


def _num_edit(width: int = 60, top: int = 999) -> QLineEdit:
    e = QLineEdit()
    e.setValidator(QIntValidator(0, top))
    e.setFixedWidth(width)
    return e


class Card(QGroupBox):
    def __init__(self, title: str, header: QWidget | None = None):
        super().__init__(title.replace("&", "&&"))  # '&' would mark a shortcut key
        outer = QVBoxLayout(self)
        outer.setSpacing(3)
        if header:
            outer.addWidget(header)
        self.body = outer

    def add(self, w: QWidget):
        self.body.addWidget(w)
        return w

    def add_row(self, label: str, w: QWidget):
        row = QHBoxLayout()
        row.addWidget(QLabel(label))
        row.addStretch(1)
        row.addWidget(w)
        self.body.addLayout(row)
        return w


class Choice(QWidget):
    """Two or more radio buttons that read/write a string value."""
    changed = Signal()

    def __init__(self, label: str, options: list[tuple[str, str]]):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        if label:
            lay.addWidget(QLabel(label))
        self.group = QButtonGroup(self)
        self.buttons: dict[str, QRadioButton] = {}
        for value, text in options:
            b = QRadioButton(text)
            self.group.addButton(b)
            self.buttons[value] = b
            lay.addWidget(b)
            b.toggled.connect(lambda on: on and self.changed.emit())
        lay.addStretch(1)
        next(iter(self.buttons.values())).setChecked(True)

    def value(self) -> str:
        return next((v for v, b in self.buttons.items() if b.isChecked()), next(iter(self.buttons)))

    def set_value(self, v: str):
        b = self.buttons.get(v) or next(iter(self.buttons.values()))
        b.setChecked(True)


# ---------------------------------------------------------------- modifier list
def display_name(mod: dict, with_value: bool) -> str:
    name = mod["name"].replace("|", " • ")
    return name.replace("#", "", 1) if with_value else name.replace("##", "#")


class _ModRow(QWidget):
    changed = Signal()

    def __init__(self, mod: dict):
        super().__init__()
        self.mod = mod
        self.has_value = gen.accepts_value(mod)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.box = QCheckBox()
        self.box.toggled.connect(lambda _: self.changed.emit())
        lay.addWidget(self.box, 0, Qt.AlignTop)
        self.value = None
        if self.has_value:
            lo, hi = (int(x) for x in gen.roll_bounds(mod))
            self.value = QLineEdit()
            self.value.setValidator(QIntValidator(0, 999))
            self.value.setPlaceholderText(f"{lo}-{hi}")
            self.value.setFixedWidth(56)
            self.value.setToolTip("Minimum value (optional)")
            self.value.textEdited.connect(self._value_edited)
            lay.addWidget(self.value, 0, Qt.AlignTop)
        self.label = QLabel(display_name(mod, self.has_value))
        self.label.setWordWrap(True)
        self.label.setCursor(Qt.PointingHandCursor)
        self.label.mousePressEvent = lambda e: self.box.toggle()
        lay.addWidget(self.label, 1)

    def _value_edited(self, text: str):
        if text and not self.box.isChecked():
            self.box.setChecked(True)  # emits changed
        else:
            self.changed.emit()

    def get(self) -> dict | None:
        if not self.box.isChecked():
            return None
        v = self.value.text().strip() if self.value else ""
        return {"id": self.mod["id"], "value": int(v) if v else None}

    def set(self, sel: dict | None):
        self.box.setChecked(sel is not None)
        if self.value:
            v = sel.get("value") if sel else None
            self.value.setText("" if v is None else str(v))


class ModList(QWidget):
    changed = Signal()

    def __init__(self, searchable: bool = False):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.search = None
        if searchable:
            self.search = QLineEdit()
            self.search.setPlaceholderText("Filter modifiers…")
            self.search.setClearButtonEnabled(True)
            self.search.textChanged.connect(self._filter)
            lay.addWidget(self.search)
        self.host = QVBoxLayout()
        self.host.setSpacing(2)
        lay.addLayout(self.host)
        self.rows: list[_ModRow] = []

    def set_mods(self, mods: list[dict]):
        keep = self.get()
        for r in self.rows:
            r.hide()
            r.deleteLater()
        self.rows = []
        for m in mods:
            row = _ModRow(m)
            row.changed.connect(self.changed)
            self.host.addWidget(row)
            self.rows.append(row)
        self.set(keep)
        if self.search:
            self._filter(self.search.text())

    def _filter(self, text: str):
        t = text.strip().lower()
        for r in self.rows:
            r.setVisible(not t or t in r.mod["name"].lower())

    def get(self) -> list[dict]:
        return [s for s in (r.get() for r in self.rows) if s]

    def set(self, selection: list[dict]):
        by_id = {s.get("id"): s for s in selection or []}
        for r in self.rows:
            r.blockSignals(True)
            r.box.blockSignals(True)
            r.set(by_id.get(r.mod["id"]))
            r.box.blockSignals(False)
            r.blockSignals(False)


# ---------------------------------------------------------------- output bar
class OutputBar(QWidget):
    reset = Signal()
    custom_changed = Signal()
    add_preset = Signal(str)  # the current regex, to save as a named preset

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlaceholderText("Pick options below to build a search string.")
        f = QFont("Consolas")
        f.setStyleHint(QFont.Monospace)
        self.text.setFont(f)
        self.text.setFixedHeight(64)
        lay.addWidget(self.text)

        row = QHBoxLayout()
        self.count = QLabel()
        row.addWidget(self.count)
        row.addStretch(1)
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self._copy)
        self.preset_btn = QPushButton("Add to Saved Regex…")
        self.preset_btn.setToolTip("Save this regex under a name in the Saved Regex tab")
        self.preset_btn.clicked.connect(lambda: self.add_preset.emit(self.text.toPlainText()))
        reset = QPushButton("Reset")
        reset.clicked.connect(self.reset)
        row.addWidget(self.copy_btn)
        row.addWidget(self.preset_btn)
        row.addWidget(reset)
        lay.addLayout(row)

        crow = QHBoxLayout()
        crow.addWidget(QLabel("Custom text"))
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("Added to the end, e.g. \"!corr\"")
        self.custom.textChanged.connect(self.custom_changed)
        crow.addWidget(self.custom, 1)
        lay.addLayout(crow)

    def set_regex(self, regex: str):
        self.text.setPlainText(regex)
        n = len(regex)
        over = n > gen.SEARCH_LIMIT
        self.count.setText(f"{n} / {gen.SEARCH_LIMIT} characters" + ("  — too long for the game"
                                                                      if over else ""))
        self.count.setStyleSheet("color:#ff8f80;" if over else "color:#8a8f98;")
        self.copy_btn.setEnabled(bool(regex))
        self.preset_btn.setEnabled(bool(regex))

    def _copy(self):
        QGuiApplication.clipboard().setText(self.text.toPlainText())
        self.copy_btn.setText("Copied ✓")
        QTimer.singleShot(1200, lambda: self.copy_btn.setText("Copy"))

    def preset_added(self):
        self.preset_btn.setText("Added ✓")
        QTimer.singleShot(1200, lambda: self.preset_btn.setText("Add to Saved Regex…"))


# ---------------------------------------------------------------- builder base
class Builder(QWidget):
    """A builder page. Subclasses add cards and implement read()/write()."""
    kind = ""
    title = ""
    mod_kind = ""  # moddata list this builder's modifiers come from ("" = none)
    changed = Signal()

    def __init__(self, mods_for: Callable[[str], list[dict]]):
        super().__init__()
        self.mods_for = mods_for
        self._loading = False
        self._checks: dict[tuple, QCheckBox] = {}
        self._edits: dict[tuple, QLineEdit] = {}
        self._choices: dict[tuple, Choice] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.output = OutputBar()
        self.output.custom_changed.connect(self._emit)
        outer.addWidget(self.output)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        self.grid = QGridLayout(host)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)
        self._next_cell = 0
        self.build()
        self.write(gen.default_config(self.kind))

    # ----- layout helpers for subclasses -----
    def add_card(self, card: QWidget, span: int = 1):
        if span == 2 and self._next_cell % 2:
            self._next_cell += 1
        r, c = divmod(self._next_cell, 2)
        self.grid.addWidget(card, r, c, 1, span, Qt.AlignTop)
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        self._next_cell += span

    def check(self, path: tuple, label: str) -> QCheckBox:
        b = QCheckBox(label)
        b.toggled.connect(self._emit)
        self._checks[path] = b
        return b

    def number(self, path: tuple, width: int = 60, top: int = 999) -> QLineEdit:
        e = _num_edit(width, top)
        e.textChanged.connect(self._emit)
        self._edits[path] = e
        return e

    def choice(self, path: tuple, label: str, options: list[tuple[str, str]]) -> Choice:
        c = Choice(label, options)
        c.changed.connect(self._emit)
        self._choices[path] = c
        return c

    def price_card(self) -> Card:
        card = Card("Price (listed items)")
        card.add(self.check(("price", "enabled"), "Match listed price"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Min"))
        row.addWidget(self.number(("price", "min")))
        row.addWidget(QLabel("Max"))
        row.addWidget(self.number(("price", "max")))
        self.currency = QComboBox()
        self.currency.addItems(PRICE_CURRENCIES)
        self.currency.currentIndexChanged.connect(self._emit)
        row.addWidget(self.currency)
        row.addStretch(1)
        card.body.addLayout(row)
        return card

    # ----- state -----
    def _emit(self, *_):
        if not self._loading:
            self.changed.emit()

    def read(self) -> dict:
        cfg = gen.default_config(self.kind)
        for path, b in self._checks.items():
            _set(cfg, path, b.isChecked())
        for path, e in self._edits.items():
            _set(cfg, path, e.text().strip())
        for path, c in self._choices.items():
            _set(cfg, path, c.value())
        if hasattr(self, "currency"):
            cfg["price"]["currency"] = self.currency.currentText()
        cfg["custom"] = self.output.custom.text()
        self.read_extra(cfg)
        return cfg

    def write(self, cfg: dict):
        cfg = copy.deepcopy(cfg)
        base = gen.default_config(self.kind)
        self._loading = True
        try:
            for path, b in self._checks.items():
                v = _get(cfg, path)
                b.setChecked(bool(v if v is not None else _get(base, path)))
            for path, e in self._edits.items():
                v = _get(cfg, path)
                v = _get(base, path) if v is None else v
                e.setText("" if v in (None, "") else str(v))
            for path, c in self._choices.items():
                c.set_value(_get(cfg, path) or _get(base, path))
            if hasattr(self, "currency"):
                i = self.currency.findText(_get(cfg, ("price", "currency")) or "exalted")
                self.currency.setCurrentIndex(max(0, i))
            self.output.custom.setText(cfg.get("custom", ""))
            self.write_extra(cfg)
        finally:
            self._loading = False
        self.changed.emit()

    def regex(self) -> str:
        return gen.generate(self.kind, self.read(), self.mod_lookup())

    def mod_lookup(self) -> dict:
        return {m["id"]: m for m in self.mods_for(self.mod_kind)} if self.mod_kind else {}

    def reload_mods(self):
        pass

    # ----- subclass hooks -----
    def build(self):
        raise NotImplementedError

    def read_extra(self, cfg: dict):
        pass

    def write_extra(self, cfg: dict):
        pass


# ---------------------------------------------------------------- vendor
class VendorBuilder(Builder):
    kind = "vendor"
    title = "Vendor"

    def build(self):
        self.groups: list[dict] = [gen.new_vendor_group()]
        self.current = 0
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Grouping"))
        self.group_combo = QComboBox()
        self.group_combo.currentIndexChanged.connect(self._switch_group)
        bar.addWidget(self.group_combo)
        self.condition = Choice("Within group:", [("OR", "OR"), ("AND", "AND")])
        self.condition.changed.connect(self._emit)
        bar.addWidget(self.condition)
        bar.addStretch(1)
        bar2 = QHBoxLayout()
        add = QPushButton("+ Add grouping")
        add.clicked.connect(self._add_group)
        rem = QPushButton("✕ Remove current grouping")
        rem.clicked.connect(self._remove_group)
        bar2.addWidget(add)
        bar2.addWidget(rem)
        bar2.addStretch(1)
        hint = QLabel("Groupings are combined with AND. Within a grouping, terms match with OR "
                      "(any) or AND (all).")
        hint.setStyleSheet("color:#8a8f98;")
        hint.setWordWrap(True)
        top = QWidget()
        tl = QVBoxLayout(top)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addLayout(bar)
        tl.addLayout(bar2)
        tl.addWidget(hint)
        self.add_card(top, span=2)

        for title, sections in gen.VENDOR_CARDS:
            card = Card(title)
            if title == "Levels & rarity":
                for label, key in (("Item level", "item_level"), ("Character level", "char_level")):
                    card.add(_section_label(label, spaced=key != "item_level"))
                    row = QHBoxLayout()
                    row.addWidget(QLabel("Min level"))
                    row.addWidget(self.number((key, 0), top=100))
                    row.addWidget(QLabel("Max level"))
                    row.addWidget(self.number((key, 1), top=100))
                    row.addStretch(1)
                    card.body.addLayout(row)
            for n, (heading, opts) in enumerate(sections):
                if heading:
                    card.add(_section_label(heading, spaced=n > 0 or title == "Levels & rarity"))
                for key, label in opts:
                    card.add(self.check((key,), label))
            self.add_card(card)
        self._refresh_combo()

    # Level fields are stored as [min, max] lists; route them through tuple paths.
    def _read_group(self) -> dict:
        g = gen.new_vendor_group()
        for path, b in self._checks.items():
            if b.isChecked():
                g[path[0]] = True
        for key in ("item_level", "char_level"):
            g[key] = [gen.to_int(self._edits[(key, i)].text()) for i in (0, 1)]
        g["condition"] = self.condition.value()
        return g

    def _write_group(self, g: dict):
        was = self._loading
        self._loading = True
        for path, b in self._checks.items():
            b.setChecked(bool(g.get(path[0])))
        for key in ("item_level", "char_level"):
            vals = g.get(key) or [0, 0]
            for i in (0, 1):
                v = gen.to_int(vals[i]) if i < len(vals) else 0
                self._edits[(key, i)].setText(str(v) if v else "")
        self.condition.set_value(g.get("condition", "OR"))
        self._loading = was

    def _refresh_combo(self):
        self.group_combo.blockSignals(True)
        while self.group_combo.count() > len(self.groups):
            self.group_combo.removeItem(self.group_combo.count() - 1)
        for i, g in enumerate(self.groups):
            n = len(gen.vendor_group_terms(g))
            text = f"Group {i + 1} ({n} term{'s' if n != 1 else ''})"
            if i < self.group_combo.count():
                self.group_combo.setItemText(i, text)
            else:
                self.group_combo.addItem(text)
        self.group_combo.setCurrentIndex(self.current)
        self.group_combo.blockSignals(False)

    def _sync(self):
        self.groups[self.current] = self._read_group()

    def _switch_group(self, idx: int):
        if idx < 0 or idx == self.current:
            return
        self._sync()
        self.current = idx
        self._write_group(self.groups[idx])
        self._emit()

    def _add_group(self):
        self._sync()
        self.groups.append(gen.new_vendor_group())
        self.current = len(self.groups) - 1
        self._write_group(self.groups[self.current])
        self._refresh_combo()
        self._emit()

    def _remove_group(self):
        self.groups.pop(self.current)
        if not self.groups:
            self.groups.append(gen.new_vendor_group())
        self.current = min(self.current, len(self.groups) - 1)
        self._write_group(self.groups[self.current])
        self._refresh_combo()
        self._emit()

    def _emit(self, *_):
        if self._loading:
            return
        self._sync()
        self._refresh_combo()
        self.changed.emit()

    def read(self) -> dict:
        if not self._loading:
            self._sync()
        return {"groups": copy.deepcopy(self.groups), "custom": self.output.custom.text()}

    def write(self, cfg: dict):
        self._loading = True
        try:
            self.groups = copy.deepcopy(cfg.get("groups") or [gen.new_vendor_group()])
            self.current = 0
            self._write_group(self.groups[0])
            self.output.custom.setText(cfg.get("custom", ""))
            self._refresh_combo()
        finally:
            self._loading = False
        self.changed.emit()


# ---------------------------------------------------------------- waystone
class WaystoneBuilder(Builder):
    kind = "waystone"
    title = "Waystone"
    mod_kind = "waystone"

    def build(self):
        q = Card("Quantity & yield")
        for key, label, _ in gen.WAYSTONE_STATS:
            q.add_row(label + " (min %)", self.number((key,)))
        self.add_card(q)

        t = Card("Tier & revives")
        t.add_row("Minimum tier", self.number(("tier", 0), top=16))
        t.add_row("Maximum tier", self.number(("tier", 1), top=16))
        t.add_row("Minimum revives", self.number(("revives", 0), top=6))
        t.add_row("Maximum revives", self.number(("revives", 1), top=6))
        warn = QLabel("Setting min and max revives to 0 finds 6+ modifier waystones. "
                      "There is currently <b>no</b> way to search for <b>8 mods</b>.")
        warn.setWordWrap(True)
        warn.setStyleSheet("color:#e6d7a8; background:#2a2416; padding:4px; border-radius:4px;")
        t.add(warn)
        self.add_card(t)

        r = Card("Rarity & state")
        r.add(_section_label("Waystone rarity", spaced=False))
        for key, label in (("rare", "Rare"), ("magic", "Magic"), ("normal", "Normal")):
            r.add(self.check(("rarity", key), label))
        r.add(_section_label("State"))
        r.add(self.check(("corrupted",), "Corrupted waystones"))
        r.add(self.check(("uncorrupted",), "Uncorrupted waystones"))
        r.add(self.check(("delirious",), "Players in area are #% delirious"))
        r.add(_section_label("Global settings"))
        r.add(self.check(("round10",), "Round down to nearest 10 (saves a lot of space)"))
        self.add_card(r)
        self.add_card(self.price_card())

        self.unwanted = ModList()
        self.unwanted.changed.connect(self._emit)
        u = Card("I don't want any of these mods")
        u.add(self.unwanted)
        self.add_card(u)

        self.wanted = ModList()
        self.wanted.changed.connect(self._emit)
        w = Card("I want these mods",
                 self.choice(("wanted_match",), "Match", [("any", "Any"), ("all", "All")]))
        w.add(self.wanted)
        self.add_card(w)
        self.reload_mods()

    def reload_mods(self):
        mods = self.mods_for(self.mod_kind)
        self.unwanted.set_mods(mods)
        self.wanted.set_mods(mods)

    def read_extra(self, cfg):
        cfg["tier"] = [gen.to_int(cfg["tier"][0]), gen.to_int(cfg["tier"][1])]
        # A blank maximum means "any" (6), like a blank maximum tier means 16. Only a typed 0
        # gives the 0-0 search for 6+ modifier waystones.
        cfg["revives"] = [gen.to_int(cfg["revives"][0]), gen.to_int(cfg["revives"][1], default=6)]
        cfg["wanted"] = self.wanted.get()
        cfg["unwanted"] = self.unwanted.get()

    def write_extra(self, cfg):
        self._edits[("tier", 0)].setText(str(cfg["tier"][0]) if cfg["tier"][0] else "")
        self._edits[("tier", 1)].setText(str(cfg["tier"][1]) if cfg["tier"][1] else "")
        self.wanted.set(cfg.get("wanted", []))
        self.unwanted.set(cfg.get("unwanted", []))


# ---------------------------------------------------------------- tablet
class TabletBuilder(Builder):
    kind = "tablet"
    title = "Tablet"
    mod_kind = "tablet"

    def build(self):
        r = Card("Tablet rarity")
        for key, label in (("rare", "Rare"), ("magic", "Magic"), ("normal", "Normal")):
            r.add(self.check(("rarity", key), label))
        self.add_card(r)

        t = Card("Tablet type")
        for key, label, _ in gen.TABLET_TYPES:
            t.add(self.check(("types", key), label))
        self.add_card(t)

        m = Card("Modifier")
        m.add(self.check(("uses_enabled",), "Min. uses remaining"))
        m.add_row("Min uses remaining", self.number(("uses_min",), top=18))
        m.add(_section_label("Affix value matching"))
        m.add(self.check(("round10",), "Round down to nearest 10 (saves a lot of space)"))
        self.add_card(m)
        self.add_card(self.price_card())

        self.affixes = ModList(searchable=True)
        self.affixes.changed.connect(self._emit)
        a = Card("Modifiers to include",
                 self.choice(("match",), "", [("any", "Match any"), ("all", "Match all")]))
        a.add(self.affixes)
        self.add_card(a, span=2)
        self.reload_mods()

    def reload_mods(self):
        self.affixes.set_mods(self.mods_for(self.mod_kind))

    def read_extra(self, cfg):
        cfg["uses_min"] = min(max(gen.to_int(cfg["uses_min"], 1), 1), 18)
        cfg["affixes"] = self.affixes.get()

    def write_extra(self, cfg):
        self.affixes.set(cfg.get("affixes", []))


# ---------------------------------------------------------------- relic
class RelicBuilder(Builder):
    kind = "relic"
    title = "Relic"
    mod_kind = "relic"

    def build(self):
        self.prefixes = ModList()
        self.prefixes.changed.connect(self._emit)
        p = Card("Prefix modifiers",
                 self.choice(("match",), "", [("any", "Match any"), ("both", "Match both")]))
        p.add(self.prefixes)
        self.add_card(p)
        self.suffixes = ModList()
        self.suffixes.changed.connect(self._emit)
        s = Card("Suffix modifiers")
        s.add(self.suffixes)
        self.add_card(s)
        self.reload_mods()

    def reload_mods(self):
        mods = self.mods_for(self.mod_kind)
        self.prefixes.set_mods([m for m in mods if m.get("affix") == "PREFIX"])
        self.suffixes.set_mods([m for m in mods if m.get("affix") == "SUFFIX"])

    def read_extra(self, cfg):
        cfg["prefixes"] = self.prefixes.get()
        cfg["suffixes"] = self.suffixes.get()

    def write_extra(self, cfg):
        self.prefixes.set(cfg.get("prefixes", []))
        self.suffixes.set(cfg.get("suffixes", []))


BUILDERS = [VendorBuilder, WaystoneBuilder, TabletBuilder, RelicBuilder]
