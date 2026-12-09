"""Main window: tool list on the left, selected tool's page on the right."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QMainWindow, QMessageBox, QPushButton,
                               QStackedWidget, QVBoxLayout, QWidget)

from multitool import version
from multitool.core.updater import (UpdateError, Updater, install_pending_deps, is_frozen,
                                    schedule_relaunch)

from .characters import CharacterPicker
from .settings_page import SettingsDialog

if TYPE_CHECKING:
    from multitool.app import AppContext


class MainWindow(QMainWindow):
    def __init__(self, ctx: "AppContext"):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("PoE MultiTool")
        self.resize(1000, 700)
        central = QWidget()
        outer = QVBoxLayout(central)
        self.header = QHBoxLayout()
        self.header.setContentsMargins(4, 4, 4, 0)
        outer.addLayout(self.header)
        self.header.addWidget(CharacterPicker(ctx.characters))   # one character for every tool
        lay = QHBoxLayout()
        outer.addLayout(lay, 1)
        self.nav = QListWidget()
        self.nav.setFixedWidth(190)
        self.stack = QStackedWidget()
        lay.addWidget(self.nav)
        lay.addWidget(self.stack, 1)
        ver = QLabel(f"v{version.__version__}")
        ver.setAlignment(Qt.AlignRight)
        ver.setStyleSheet("color:#888; font-size:10px;")
        ver.setContentsMargins(0, 0, 4, 2)
        outer.addWidget(ver)
        self.setCentralWidget(central)

        for tool in ctx.tools:
            self.nav.addItem(tool.name)
            self.stack.addWidget(tool.page())
            hw = tool.header_widget()
            if hw is not None:
                self.header.addWidget(hw)
        self.header.addStretch(1)
        self.update_btn = QPushButton()
        self.update_btn.setStyleSheet(
            "QPushButton { background:#2e7d32; color:white; font-weight:bold; padding:4px 12px;"
            " border-radius:4px; } QPushButton:disabled { background:#555; }")
        self.update_btn.clicked.connect(self._start_update)
        self.update_btn.hide()
        self.header.addWidget(self.update_btn)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.settings_dialog = SettingsDialog(ctx, self)
        self.settings_page = self.settings_dialog.page

        file_menu = self.menuBar().addMenu("&File")
        quit_a = QAction("&Quit MultiTool", self)
        quit_a.setShortcut(QKeySequence("Ctrl+Q"))
        quit_a.triggered.connect(ctx.quit)
        settings_a = QAction("&Settings…", self)
        settings_a.setShortcut(QKeySequence("Ctrl+,"))
        settings_a.triggered.connect(self.show_settings)
        check_a = QAction("Check for &updates", self)
        check_a.triggered.connect(self._manual_check)
        file_menu.addAction(settings_a)
        file_menu.addAction(check_a)
        file_menu.addSeparator()
        file_menu.addAction(quit_a)

        self._manual = False
        up = self.updater = Updater(self)
        up.available.connect(self._on_update_available)
        up.up_to_date.connect(self._on_up_to_date)
        up.check_failed.connect(self._on_check_failed)
        up.applied.connect(self._on_update_applied)
        up.apply_failed.connect(self._on_update_failed)
        up.busy.connect(self._on_check_busy)
        self._notified_version = None    # the update the tray already announced
        up.start()

    # ---- updates -------------------------------------------------------------------
    def _manual_check(self):
        self._manual = True
        self.updater.check_now()

    def _on_update_available(self, info):
        self._manual = False
        n = info.behind
        label = f"v{info.version}" if info.version else f"{n} change{'s' if n != 1 else ''}"
        self.update_btn.setText(f"⬇ Update available ({label})")
        self.update_btn.setToolTip("Download and restart:\n" + "\n".join(f"• {s}" for s in info.subjects))
        self.update_btn.setEnabled(True)
        self.update_btn.show()
        if self.ctx.tray and not self.isVisible() and self._notified_version != label:
            self._notified_version = label   # once per update, not at every 30-minute check
            self.ctx.tray.showMessage("PoE MultiTool", "An update is available.", self.ctx.icon, 4000)

    def _on_check_busy(self):
        if self._manual:            # the running check answers instead; tell the user now
            self._manual = False
            QMessageBox.information(self, "PoE MultiTool",
                                    "An update check or download is already running. Try again in a moment.")

    def _on_up_to_date(self):
        if self._manual:
            QMessageBox.information(self, "PoE MultiTool", "You're on the latest version.")
        self._manual = False

    def _on_check_failed(self, msg):
        if self._manual:   # background failures (e.g. offline) stay quiet
            QMessageBox.warning(self, "PoE MultiTool", f"Couldn't check for updates:\n\n{msg}")
        self._manual = False

    def _start_update(self):
        self.update_btn.setEnabled(False)
        self.update_btn.setText("Updating…")
        self.updater.apply_update()

    def _on_update_applied(self):
        try:
            schedule_relaunch()
        except OSError as e:
            # No helper to install new dependencies after exit: do it now, as best we can
            # (a git checkout only: the exe has no dependencies to install).
            note = ""
            if not is_frozen():
                try:
                    install_pending_deps()
                except UpdateError as dep_err:
                    note = f"\n\n{dep_err}"
            QMessageBox.warning(self, "PoE MultiTool",
                                f"Updated, but couldn't restart automatically ({e}). "
                                f"Please reopen MultiTool.{note}")
        self.ctx.quit()

    def _on_update_failed(self, msg):
        self.update_btn.setText("⬇ Retry update")
        self.update_btn.setEnabled(True)
        QMessageBox.warning(self, "PoE MultiTool", f"Update failed:\n\n{msg}")

    def show_settings(self):
        self.settings_dialog.open_window()

    def closeEvent(self, e):
        # Closing the window keeps the app running in the tray (overlay + hotkeys stay live).
        if self.ctx.tray_available and not self.ctx.quitting:
            e.ignore()
            self.hide()
            self.ctx.notify_tray_once()
        else:
            e.accept()
