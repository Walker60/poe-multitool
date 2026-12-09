"""Regex Builder tool: four builders, preset groups, and an in-game overlay per character."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout,
                               QInputDialog, QLabel, QPushButton, QTabWidget, QVBoxLayout,
                               QWidget)

from multitool.core import sendkeys
from multitool.tools.base import HotkeyAction, Tool

from . import moddata
from .builders import BUILDERS, Builder
from .generators import default_config
from .overlay import RegexOverlay
from .presets import SLOT_KEYS, PresetStore
from .presets_page import DEFAULT_CHAR, PresetsPage

SLOT_MODIFIERS = ["Shift", "Ctrl", "Alt", "Ctrl+Shift", "Ctrl+Alt"]
SLOT_RETRY_MS = 5000            # slot keys another program had taken are tried again after this


class _Relay(QObject):
    """Lives on the UI thread; emitting from the worker thread delivers results there (queued)."""
    done = Signal(object, str)


def _run_update(relay: _Relay):
    try:
        data, error = moddata.download(), ""
    except Exception as e:  # network errors, changed data format
        data, error = None, str(e)
    relay.done.emit(data, error)


class RegexTool(Tool):
    id = "regex"
    name = "Regex Builder"
    description = ("Build PoE2 search strings for vendor items, waystones, tablets and relics, "
                   "collect them in saved-regex groups, and paste them in game with hotkeys.")

    def __init__(self, ctx):
        super().__init__(ctx)
        self.data = moddata.ModData()
        self.presets = PresetStore()
        self._armed_with = ""          # modifier the slot hotkeys are registered with ("" = off)
        self._slot_error = ""
        self.overlay = RegexOverlay(self)
        # One rebuild after a burst of changes, and none while hidden (present() rebuilds).
        self._overlay_timer = QTimer(singleShot=True, interval=0)
        self._overlay_timer.timeout.connect(self._refresh_overlay)
        self.presets.changed.connect(self._overlay_timer.start)
        self.overlay.visibility_changed.connect(lambda _: self._update_slots())
        self.settings.changed.connect(self._on_setting)
        ctx.characters.changed.connect(self._overlay_timer.start)
        self._page: QWidget | None = None
        self.builders: dict[str, Builder] = {}
        # The slot keys are only registered while they can be used, so modifier+number
        # (e.g. "!" for Shift+1) types normally everywhere else.
        self._slot_timer = QTimer(interval=250)
        self._slot_timer.timeout.connect(self._update_slots)
        self._slot_timer.start()
        self._update_thread: threading.Thread | None = None
        self._relay = _Relay()
        self._relay.done.connect(self._on_update_done)

    # ----- Tool interface -----
    def hotkey_actions(self):
        return [HotkeyAction("regex_overlay_toggle", "Show / hide regex overlay",
                             self.overlay.toggle_visible)]

    def on_hotkeys_registered(self):
        self._armed_with = ""  # register_hotkeys() dropped them; the timer re-arms
        self._update_slots()

    def shutdown(self):
        self._slot_timer.stop()

    def open_page(self):
        super().open_page()
        if self._page is not None:
            self.tabs.setCurrentWidget(self.presets_page)

    def _on_setting(self, key: str):
        if key == "regex.opacity":
            self.overlay.set_opacity(float(self.settings.get(key)))
        elif key in ("regex.slot_modifier", "regex.slot_paste"):
            self._update_slots()
            self.overlay.refresh()
            if self._page is not None:
                self.presets_page.refresh()
                self._update_hint()
        elif key == "hotkeys.regex_overlay_toggle" and self._page is not None:
            self._update_hint()

    def _refresh_overlay(self):
        if self.overlay.isVisible():
            self.overlay.refresh()

    # ----- character -----
    def character(self) -> str:
        return self.ctx.characters.current() or DEFAULT_CHAR

    # ----- overlay groups -----
    def overlay_groups(self) -> list[dict]:
        return self.presets.overlay_groups(self.character())

    def active_group(self) -> dict | None:
        return self.presets.active_group(self.character())

    def show_group(self, gid: str):
        self.presets.show_group(self.character(), gid)

    def hide_group(self, gid: str):
        self.presets.hide_group(self.character(), gid)

    def toggle_active(self, gid: str):
        active = self.active_group()
        self.presets.set_active(self.character(), None if active and active["id"] == gid else gid)

    # ----- slot hotkeys (modifier + 1..0) -----
    def slot_modifier(self) -> str:
        m = self.settings.get("regex.slot_modifier") or "Shift"
        return m if m in SLOT_MODIFIERS else "Shift"

    def slots_ready(self) -> bool:
        return bool(self._armed_with)

    def _want_slots(self) -> bool:
        return (bool(self.settings.get("regex.slot_paste", True)) and self.overlay.isVisible()
                and self.active_group() is not None and sendkeys.game_is_foreground())

    def _update_slots(self):
        want = self.slot_modifier() if self._want_slots() else ""
        if want == self._armed_with:
            return
        hk = self.ctx.hotkeys
        for k in SLOT_KEYS:
            hk.unregister(f"regex_slot_{k}")
        errors = []
        if want:
            for n, k in enumerate(SLOT_KEYS):
                if not hk.register(f"regex_slot_{k}", f"{want}+{k}",
                                   lambda n=n: self.paste_slot(n)):
                    errors.append(hk.errors.get(f"regex_slot_{k}", ""))
        self._armed_with = want
        self._slot_error = errors[0] if errors else ""
        if self._slot_error:
            self.overlay.show_message(self._slot_error, transient=False)
            QTimer.singleShot(SLOT_RETRY_MS, self._retry_slots)
        else:
            self.overlay.refresh_footer()

    def _retry_slots(self):
        if self._slot_error and self._armed_with:
            self._armed_with = ""       # register them all again on this check
            self._update_slots()

    def paste_slot(self, n: int):
        g = self.active_group()
        if not g:
            return
        entries = self.presets.entries(g["id"])
        if n >= len(entries):
            self.overlay.show_message(f"“{g['name']}” has no regex {SLOT_KEYS[n]}.")
            return
        e = entries[n]
        QGuiApplication.clipboard().setText(e["regex"])
        self.overlay.flash_entry(g["id"], e["id"], f"Pasted “{e['name']}”.")

        def paste():
            sendkeys.release_modifiers()  # the hotkey's Shift may still be held
            sendkeys.ctrl_chord("V")

        def focus_search():
            sendkeys.release_modifiers()  # otherwise the game sees Ctrl+Shift+F
            if self.settings.get("regex.focus_search", True):
                sendkeys.ctrl_chord("F")
            QTimer.singleShot(60, paste)

        QTimer.singleShot(30, focus_search)
        if self.settings.get("regex.hide_after_copy"):
            QTimer.singleShot(300, self.overlay.hide)

    # ----- page -----
    def page(self) -> QWidget:
        if self._page is not None:
            return self._page
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel(f"<h2>{self.name}</h2>"))
        row = QHBoxLayout()
        self._hint = QLabel()
        self._hint.setWordWrap(True)
        self._hint.setStyleSheet("color:gray;")
        row.addWidget(self._hint, 1)
        b = QPushButton("Show / hide overlay")
        b.clicked.connect(self.overlay.toggle_visible)
        row.addWidget(b)
        lay.addLayout(row)

        self.tabs = QTabWidget()
        for cls in BUILDERS:
            builder = cls(self.data.mods)
            builder.changed.connect(lambda b=builder: b.output.set_regex(b.regex()))
            builder.output.set_regex(builder.regex())
            builder.output.reset.connect(lambda b=builder: b.write(default_config(b.kind)))
            builder.output.add_preset.connect(lambda rx, b=builder: self.save_preset(b, rx))
            self.builders[cls.kind] = builder
            self.tabs.addTab(builder, cls.title)
        self.presets_page = PresetsPage(self.presets, self.slot_modifier, self.ctx.characters)
        self.tabs.addTab(self.presets_page, "Saved Regex")
        lay.addWidget(self.tabs, 1)
        self._page = w
        self._update_hint()
        return w

    def save_preset(self, builder: Builder, regex: str):
        """Ask for a name and save the builder's regex in the preset list."""
        if not regex:
            return
        n = sum(1 for p in self.presets.presets if p["name"].startswith(builder.title)) + 1
        name, ok = QInputDialog.getText(builder, "Add to Saved Regex", "Name for this regex:",
                                        text=f"{builder.title} {n}")
        if ok:
            self.presets.add_preset(name.strip() or builder.title, regex)
            builder.output.preset_added()

    def _update_hint(self):
        hk = self.settings.get("hotkeys.regex_overlay_toggle") or "(no hotkey set)"
        mod = self.slot_modifier()
        self._hint.setText(f"Overlay hotkey: <b>{hk}</b>. In the overlay, click a group to highlight "
                           f"it, then <b>{mod}+1…0</b> pastes that group's regexes into the game.")

    # ----- settings -----
    def settings_widget(self) -> QWidget:
        box = QGroupBox("Regex builder")
        form = QFormLayout(box)

        paste = QCheckBox("Paste with modifier + number while a group is highlighted")
        paste.setChecked(bool(self.settings.get("regex.slot_paste", True)))
        paste.toggled.connect(lambda c: self.settings.set("regex.slot_paste", c))
        form.addRow("Saved Regex keys", paste)
        mod = QComboBox()
        mod.addItems(SLOT_MODIFIERS)
        mod.setCurrentText(self.slot_modifier())
        mod.currentTextChanged.connect(lambda t: self.settings.set("regex.slot_modifier", t))
        form.addRow("Modifier", mod)
        focus = QCheckBox("Press Ctrl+F first to focus the search box (replaces its text)")
        focus.setChecked(bool(self.settings.get("regex.focus_search", True)))
        focus.toggled.connect(lambda c: self.settings.set("regex.focus_search", c))
        form.addRow("", focus)
        note = QLabel("The number keys only work while the overlay is visible, a group is "
                      "highlighted and the game window is focused. Click the highlighted group "
                      "again to type the modifier+number normally (e.g. “!” for Shift+1).")
        note.setWordWrap(True)
        note.setStyleSheet("color:gray;")
        form.addRow("", note)

        row = QHBoxLayout()
        self._update_btn = QPushButton("Update mod data")
        self._update_btn.clicked.connect(self.update_data)
        self._update_status = QLabel(self._data_text())
        self._update_status.setWordWrap(True)
        row.addWidget(self._update_btn)
        row.addWidget(self._update_status, 1)
        form.addRow("Waystone/tablet/relic mods", row)
        return box

    def _data_text(self) -> str:
        return f"Using {self.data.source} copy (patch {self.data.patch or 'unknown'})."

    def update_data(self):
        if self._update_thread is not None:
            return
        self._update_btn.setEnabled(False)
        self._update_status.setText("Downloading…")
        # A daemon thread: quitting mid-download just drops it (a running QThread would abort Qt).
        self._update_thread = threading.Thread(target=_run_update, args=(self._relay,), daemon=True)
        self._update_thread.start()

    def _on_update_done(self, data, error: str):
        self._update_thread = None
        self._update_btn.setEnabled(True)
        if data is None:
            self._update_status.setText(f"Update failed, kept existing data: {error}")
            return
        moddata.save(data)
        self.data.reload()
        for b in self.builders.values():
            cfg = b.read()
            b.reload_mods()
            b.write(cfg)
        self._update_status.setText("Updated. " + self._data_text())
