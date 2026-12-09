"""A small notice that fades away on its own and never takes mouse or keyboard input."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget


class Toast(QWidget):
    def __init__(self, duration_ms: int = 1800):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setStyleSheet("QLabel { color: #e6e9ee; background-color: rgba(18, 20, 24, 235);"
                           " border: 1px solid #3a3f47; border-radius: 8px; padding: 8px 16px;"
                           " font-size: 13px; font-weight: 600; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        lay.addWidget(self.label)
        self._timer = QTimer(self, singleShot=True, interval=duration_ms)
        self._timer.timeout.connect(self.hide)

    def show_message(self, text: str):
        """Show `text` (replacing any current one) and restart the countdown."""
        self.label.setText(text)
        self.adjustSize()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.center().x() - self.width() // 2, screen.top() + 80)
        self.show()
        self.raise_()
        self._timer.start()
