"""General settings: game, log file, hotkeys, and each tool's own section."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QKeySequenceEdit, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QVBoxLayout, QWidget)

from multitool.core import paths

if TYPE_CHECKING:
    from multitool.app import AppContext


class _RecordingFilter(QObject):
    """Releases MultiTool's global hotkeys while a key edit has focus, so pressing a combo the
    app already uses records it instead of running its action."""

    def __init__(self, hotkeys, on_resume, parent=None):
        super().__init__(parent)
        self.hotkeys, self.on_resume = hotkeys, on_resume

    def eventFilter(self, obj, e):
        if e.type() == QEvent.FocusIn:
            self.hotkeys.suspend()
        elif e.type() == QEvent.FocusOut:
            self.hotkeys.resume()
            self.on_resume()
        return False


class HotkeyEdit(QWidget):
    """Single-chord key sequence editor with a clear button."""

    def __init__(self, value: str, on_change, hotkeys=None, on_resume=lambda: None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QKeySequenceEdit(QKeySequence(value))
        self.edit.setMaximumSequenceLength(1)
        if hotkeys is not None:
            self._filter = _RecordingFilter(hotkeys, on_resume, self)
            self.edit.installEventFilter(self._filter)
        self.edit.editingFinished.connect(
            lambda: on_change(self.edit.keySequence().toString(QKeySequence.PortableText)))
        clear = QPushButton("Clear")
        clear.clicked.connect(lambda: (self.edit.clear(), on_change("")))
        lay.addWidget(self.edit, 1)
        lay.addWidget(clear)


class SettingsPage(QScrollArea):
    def __init__(self, ctx: "AppContext"):
        super().__init__()
        self.ctx = ctx
        self.settings = ctx.settings
        self.setWidgetResizable(True)
        host = QWidget()
        self.setWidget(host)
        lay = QVBoxLayout(host)
        lay.addWidget(QLabel("<h2>Settings</h2>"))

        # --- Game ---
        game_box = QGroupBox("Game")
        gf = QFormLayout(game_box)
        self.game = QComboBox()
        for key, name in paths.GAMES.items():
            self.game.addItem(name, key)
        self.game.setCurrentIndex(self.game.findData(self.settings.get("game")))
        self.game.currentIndexChanged.connect(self._game_changed)
        gf.addRow("Game", self.game)

        path_row = QHBoxLayout()
        self.log_edit = QLineEdit()
        self.log_edit.setPlaceholderText("Auto-detect")
        self.log_edit.editingFinished.connect(self._log_edited)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        detect = QPushButton("Auto-detect")
        detect.clicked.connect(self._detect)
        path_row.addWidget(self.log_edit, 1)
        path_row.addWidget(browse)
        path_row.addWidget(detect)
        gf.addRow("Client.txt", path_row)
        self.log_status = QLabel()
        self.log_status.setWordWrap(True)
        gf.addRow("", self.log_status)
        ctx.log.status_changed.connect(self.log_status.setText)
        lay.addWidget(game_box)

        # --- Hotkeys ---
        hk_box = QGroupBox("Hotkeys (work while the game is focused)")
        self.hk_form = QFormLayout(hk_box)
        self.hk_errors: dict[str, QLabel] = {}
        for tool in ctx.tools:
            for action in tool.hotkey_actions():
                err = QLabel()
                err.setStyleSheet("color:#d9534f;")
                self.hk_errors[action.key] = err
                cell = QVBoxLayout()
                cell.addWidget(HotkeyEdit(self.settings.get(f"hotkeys.{action.key}") or "",
                                          lambda seq, k=action.key: self._hotkey_changed(k, seq),
                                          ctx.hotkeys, self.refresh_hotkey_errors))
                cell.addWidget(err)
                self.hk_form.addRow(action.label, cell)
        lay.addWidget(hk_box)

        # --- Tool sections ---
        for tool in ctx.tools:
            w = tool.settings_widget()
            if w is not None:
                lay.addWidget(w)
        lay.addStretch(1)
        self._load_game_fields()
        self.refresh_hotkey_errors()

    def _cur_game(self) -> str:
        return self.game.currentData()

    def _load_game_fields(self):
        g = self._cur_game()
        self.log_edit.setText(self.settings.get(f"log_paths.{g}") or "")
        found = paths.detect_log_path(g)
        self.log_edit.setPlaceholderText(f"Auto-detect ({found})" if found else
                                         "Auto-detect (not found — use Browse…)")
        self.log_status.setText(self.ctx.log.status)

    def _game_changed(self):
        self.settings.set("game", self._cur_game())
        self._load_game_fields()

    def _log_edited(self):
        self.settings.set(f"log_paths.{self._cur_game()}", self.log_edit.text().strip())

    def _browse(self):
        start = self.log_edit.text() or str(paths.detect_log_path(self._cur_game()) or "C:\\")
        fn, _ = QFileDialog.getOpenFileName(self, "Select Client.txt", start, "Client.txt (Client.txt);;Text (*.txt)")
        if fn:
            self.log_edit.setText(fn)
            self._log_edited()

    def _detect(self):
        key = f"log_paths.{self._cur_game()}"
        had_path = bool(self.settings.get(key))
        self.log_edit.clear()
        self._log_edited()          # clearing a saved path restarts the log by itself
        self._load_game_fields()
        if not had_path and self._cur_game() == self.settings.get("game"):
            self.ctx.restart_log()  # pick up a Client.txt that has appeared since start-up

    def _hotkey_changed(self, key: str, seq: str):
        # Settings.changed -> AppContext.register_hotkeys() refreshes the error labels.
        self.settings.set(f"hotkeys.{key}", seq)

    def refresh_hotkey_errors(self):
        for key, lbl in self.hk_errors.items():
            msg = self.ctx.hotkeys.errors.get(key, "")
            lbl.setText(msg)
            lbl.setVisible(bool(msg))


class SettingsDialog(QDialog):
    """Separate, non-modal window holding the settings page (File → Settings…).

    Built once and kept: closing it only hides it, so tool settings widgets keep their state.
    Changes apply as they are made, so there is no OK/Cancel, just Close."""

    def __init__(self, ctx: "AppContext", parent=None):
        super().__init__(parent)
        self.setWindowTitle("PoE MultiTool — Settings")
        self.resize(640, 720)
        lay = QVBoxLayout(self)
        self.page = SettingsPage(ctx)
        lay.addWidget(self.page, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        lay.addWidget(buttons)

    def open_window(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
