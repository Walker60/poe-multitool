"""Application bootstrap: settings, log watcher, hotkeys, tools, tray."""
from __future__ import annotations

import os
import signal
import sys

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from multitool.core.characters import CharacterStore
from multitool.core.hotkeys import HotkeyManager
from multitool.core.log_watcher import LogWatcher
from multitool.core.settings import Settings

LOG_REDETECT_MS = 10_000        # while no Client.txt is found, look for one this often
_INSTANCE_NAME = "PoEMultiTool-" + "".join(
    c if c.isalnum() else "_" for c in os.environ.get("USERNAME", "user"))


def _make_icon(size: int = 64) -> QIcon:
    """The app's "M" icon, drawn at `size` pixels (the exe build asks for 256)."""
    s = size / 64
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#1c1f24"))
    p.setPen(QColor("#f2d27a"))
    p.drawRoundedRect(round(2 * s), round(2 * s), round(60 * s), round(60 * s), 12 * s, 12 * s)
    f = QFont("Segoe UI")
    f.setPixelSize(round(35 * s))
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "M")
    p.end()
    return QIcon(pm)


class AppContext:
    def __init__(self, app: QApplication):
        self.app = app
        self.settings = Settings()
        self.characters = CharacterStore(self.settings)
        self.log = LogWatcher()
        self.hotkeys = HotkeyManager()
        self.tools = []
        self.window = None
        self.tray: QSystemTrayIcon | None = None
        self.quitting = False
        self.instance_server: QLocalServer | None = None
        self._log_redetect = QTimer(interval=LOG_REDETECT_MS)
        self._log_redetect.timeout.connect(self._redetect_log)
        self.log.own_character_found.connect(self.remember_character)
        self.log.character_changed.connect(self.characters.on_character_changed)
        self.log.level_up.connect(self.characters.on_level_up)
        self._tools_shut_down = False
        self.tray_available = QSystemTrayIcon.isSystemTrayAvailable()
        self._tray_notified = False
        self.icon = _make_icon()
        app.setWindowIcon(self.icon)

    # Called by tools
    def show_settings(self):
        self.window.show_settings()

    def show_window(self):
        if self.window:
            self.window.showNormal()
            self.window.raise_()
            self.window.activateWindow()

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
        path = self.settings.log_path()
        names = self.settings.get(f"log_characters.{self.settings.get('game')}")
        known = set(names if isinstance(names, list) else []) | set(self.characters.names())
        self.log.set_known_characters(sorted(known))
        self.log.start(path)
        # Auto-detect found nothing (game not installed yet, drive not mounted): keep looking.
        if path:
            self._log_redetect.stop()
        else:
            self._log_redetect.start()

    def remember_character(self, name: str):
        key = f"log_characters.{self.settings.get('game')}"
        names = self.settings.get(key)
        names = names if isinstance(names, list) else []
        if name not in names:
            self.settings.set(key, names + [name])

    def _redetect_log(self):
        if self.settings.log_path():
            self.restart_log()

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
        self.settings.flush()           # saves are batched: write the last changes now

    def quit(self):
        self.quitting = True
        if self.instance_server is not None:
            self.instance_server.close()     # a relaunched copy must not find this one
        self.shutdown_tools()
        self.hotkeys.unregister_all()
        if self.tray:
            self.tray.hide()
        for w in self.app.topLevelWidgets():
            w.close()
        self.app.quit()

    def build_tray(self):
        if not self.tray_available:
            return
        tray = QSystemTrayIcon(self.icon)
        tray.setToolTip("PoE MultiTool")
        menu = QMenu()
        open_a = QAction("Open MultiTool", menu)
        open_a.triggered.connect(self.show_window)
        menu.addAction(open_a)
        settings_a = QAction("Settings…", menu)
        settings_a.triggered.connect(self.show_settings)
        menu.addAction(settings_a)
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
        tray.activated.connect(lambda r: self.show_window() if r == QSystemTrayIcon.DoubleClick else None)
        tray.show()
        self.tray, self._tray_menu = tray, menu


def _signal_running_instance() -> bool:
    """True if MultiTool is already running (it is asked to show its window)."""
    sock = QLocalSocket()
    sock.connectToServer(_INSTANCE_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(b"show")
    sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def _listen_for_instances(ctx: AppContext) -> None:
    server = QLocalServer()
    QLocalServer.removeServer(_INSTANCE_NAME)     # a stale pipe from a crashed run
    if not server.listen(_INSTANCE_NAME):
        return                                    # not fatal: just no single-instance guard

    def on_connection():
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
            ctx.show_window()
    server.newConnection.connect(on_connection)
    ctx.instance_server = server


def _wait_for_previous_instance() -> None:
    """After an update the old process starts us with `--relaunch-after <pid>`: let it finish
    exiting (and release the single-instance pipe) before we start."""
    from multitool.core.relaunch import wait_for_exit
    from multitool.core.updater import RELAUNCH_ARG
    if RELAUNCH_ARG in sys.argv:
        i = sys.argv.index(RELAUNCH_ARG)
        pid = sys.argv[i + 1] if i + 1 < len(sys.argv) else ""
        del sys.argv[i:i + 2]
        if pid.isdigit():
            wait_for_exit(int(pid))


def main() -> int:
    _wait_for_previous_instance()
    # Qt WebEngine (the Builds tool's browser window, loaded on demand) needs this set first.
    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    app = QApplication(sys.argv)
    app.setApplicationName("PoE MultiTool")
    app.setQuitOnLastWindowClosed(False)
    if _signal_running_instance():
        return 0      # a second launch just brings the running copy to the front

    from multitool.tools.builds.tool import BuildsTool
    from multitool.tools.campaign.tool import CampaignTool
    from multitool.tools.characters.tool import CharactersTool
    from multitool.tools.compare.tool import CompareTool
    from multitool.tools.economy.tool import EconomyTool
    from multitool.tools.maps.tool import MapTimerTool
    from multitool.tools.notes.tool import NotesTool
    from multitool.tools.regex.tool import RegexTool
    from multitool.tools.rewards.tool import RewardsTool
    from multitool.ui.main_window import MainWindow

    ctx = AppContext(app)
    ctx.tools = [CampaignTool(ctx), RegexTool(ctx), EconomyTool(ctx), RewardsTool(ctx), CompareTool(ctx),
                 BuildsTool(ctx), NotesTool(ctx), MapTimerTool(ctx), CharactersTool(ctx)]   # future tools get appended here
    ctx.window = MainWindow(ctx)
    _listen_for_instances(ctx)
    ctx.build_tray()
    ctx.settings.changed.connect(ctx.on_setting_changed)
    ctx.register_hotkeys()
    ctx.restart_log()
    if not ctx.tray_available:
        app.setQuitOnLastWindowClosed(True)
    app.aboutToQuit.connect(ctx.shutdown_tools)
    ctx.window.show()
    if ctx.settings.save_error:     # settings.json is locked: running on defaults, not saving
        from PySide6.QtWidgets import QMessageBox
        QTimer.singleShot(0, lambda: QMessageBox.warning(
            ctx.window, "PoE MultiTool", f"{ctx.settings.save_error}\n\nClose whatever has "
            f"{ctx.settings.path} open (a sync tool or antivirus), then restart MultiTool."))

    # Ctrl+C in the launching terminal: Qt's loop starves Python signal handlers, so tick it.
    signal.signal(signal.SIGINT, lambda *_: ctx.quit())
    tick = QTimer()
    tick.start(250)
    tick.timeout.connect(lambda: None)

    return app.exec()
