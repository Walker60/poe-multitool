"""Application bootstrap: settings, log watcher, hotkeys, tools, tray."""
from __future__ import annotations

import signal
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from multitool.core.hotkeys import HotkeyManager
from multitool.core.log_watcher import LogWatcher
from multitool.core.settings import Settings


def _make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#1c1f24"))
    p.setPen(QColor("#f2d27a"))
    p.drawRoundedRect(2, 2, 60, 60, 12, 12)
    f = QFont("Segoe UI", 26, QFont.Bold)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "M")
    p.end()
    return QIcon(pm)


class AppContext:
    def __init__(self, app: QApplication):
        self.app = app
        self.settings = Settings()
        self.log = LogWatcher()
        self.hotkeys = HotkeyManager()
        self.tools = []
        self.window = None
        self.quitting = False
        self._tools_shut_down = False
        self.tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray_notified = False
        self.icon = _make_icon()
        app.setWindowIcon(self.icon)

    # Called by tools
    def show_settings(self):
        self.window.show_settings()

    def register_hotkeys(self):
        self.hotkeys.unregister_all()
        for tool in self.tools:
            for action in tool.hotkey_actions():
                seq = self.settings.get(f"hotkeys.{action.key}") or ""
                self.hotkeys.register(action.key, seq, action.callback)
        for tool in self.tools:
            tool.on_hotkeys_registered()
        if self.window:
            self.window.settings_page.refresh_hotkey_errors()

    def restart_log(self):
        self.log.start(self.settings.log_path())

    def on_setting_changed(self, key: str):
        if key.startswith("hotkeys."):
            self.register_hotkeys()
        elif key == "game":
            game = self.settings.get("game")
            for t in self.tools:
                t.on_game_changed(game)
            self.restart_log()
        elif key.startswith("log_paths."):
            self.restart_log()

    def notify_tray_once(self):
        if not self._tray_notified and self.tray:
            self.tray.showMessage("PoE MultiTool", "Still running in the tray. Hotkeys stay active.",
                                  self.icon, 3000)
            self._tray_notified = True

    def shutdown_tools(self):
        """Run every tool's shutdown once, whichever of quit() / aboutToQuit gets here first."""
        if self._tools_shut_down:
            return
        self._tools_shut_down = True
        for t in self.tools:
            t.shutdown()

    def quit(self):
        self.quitting = True
        self.shutdown_tools()
        self.hotkeys.unregister_all()
        if self.tray:
            self.tray.hide()
        for w in self.app.topLevelWidgets():
            w.close()
        self.app.quit()

    def build_tray(self):
        self.tray = None
        if not self.tray_available:
            return
        tray = QSystemTrayIcon(self.icon)
        tray.setToolTip("PoE MultiTool")
        menu = QMenu()
        open_a = QAction("Open MultiTool", menu)
        open_a.triggered.connect(lambda: (self.window.showNormal(), self.window.activateWindow()))
        menu.addAction(open_a)
        for t in self.tools:
            for action in t.hotkey_actions()[:1]:
                a = QAction(action.label, menu)
                a.triggered.connect(action.callback)
                menu.addAction(a)
        menu.addSeparator()
        q = QAction("Quit", menu)
        q.triggered.connect(self.quit)
        menu.addAction(q)
        tray.setContextMenu(menu)
        tray.activated.connect(lambda r: (self.window.showNormal(), self.window.activateWindow())
                               if r == QSystemTrayIcon.DoubleClick else None)
        tray.show()
        self.tray, self._tray_menu = tray, menu


def main() -> int:
    # Qt WebEngine (the Builds tool's browser window, loaded on demand) needs this set first.
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("PoE MultiTool")
    app.setQuitOnLastWindowClosed(False)

    from multitool.tools.builds.tool import BuildsTool
    from multitool.tools.campaign.tool import CampaignTool
    from multitool.tools.compare.tool import CompareTool
    from multitool.tools.economy.tool import EconomyTool
    from multitool.tools.regex.tool import RegexTool
    from multitool.ui.main_window import MainWindow

    ctx = AppContext(app)
    ctx.tools = [CampaignTool(ctx), RegexTool(ctx), EconomyTool(ctx), CompareTool(ctx),
                 BuildsTool(ctx)]   # future tools get appended here
    ctx.window = MainWindow(ctx)
    ctx.build_tray()
    ctx.settings.changed.connect(ctx.on_setting_changed)
    ctx.register_hotkeys()
    ctx.restart_log()
    if not ctx.tray_available:
        app.setQuitOnLastWindowClosed(True)
    app.aboutToQuit.connect(ctx.shutdown_tools)
    ctx.window.show()

    # Ctrl+C in the launching terminal: Qt's loop starves Python signal handlers, so tick it.
    signal.signal(signal.SIGINT, lambda *_: ctx.quit())
    tick = QTimer()
    tick.start(250)
    tick.timeout.connect(lambda: None)

    code = app.exec()
    ctx.tray and ctx.tray.hide()
    return code
