"""Main window: tool list on the left, selected tool's page on the right."""
from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QMainWindow, QStackedWidget, QVBoxLayout, QWidget

from .settings_page import SettingsPage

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
        lay = QHBoxLayout()
        outer.addLayout(lay, 1)
        self.nav = QListWidget()
        self.nav.setFixedWidth(190)
        self.stack = QStackedWidget()
        lay.addWidget(self.nav)
        lay.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        for tool in ctx.tools:
            self.nav.addItem(tool.name)
            self.stack.addWidget(tool.page())
            hw = tool.header_widget()
            if hw is not None:
                self.header.addWidget(hw)
        self.header.addStretch(1)
        self.nav.addItem("Settings")
        self.settings_page = SettingsPage(ctx)
        self.stack.addWidget(self.settings_page)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        file_menu = self.menuBar().addMenu("&File")
        quit_a = QAction("&Quit MultiTool", self)
        quit_a.setShortcut(QKeySequence("Ctrl+Q"))
        quit_a.triggered.connect(ctx.quit)
        file_menu.addAction(quit_a)

    def show_settings(self):
        self.nav.setCurrentRow(self.nav.count() - 1)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, e):
        # Closing the window keeps the app running in the tray (overlay + hotkeys stay live).
        if self.ctx.tray_available and not self.ctx.quitting:
            e.ignore()
            self.hide()
            self.ctx.notify_tray_once()
        else:
            e.accept()
