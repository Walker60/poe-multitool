"""Shared window plumbing for the in-game overlays.

Every overlay is a frameless, always-on-top tool window that can be dragged by its header,
resized with a size grip, locked in place, faded, and remembers its geometry in the settings
under "<prefix>.geometry" / "<prefix>.locked". Subclasses build their own contents, assign
`self.header` (a DragHeader), `self.lock_btn`, `self.grip` and `self.footer` as they have them,
and call finish_setup() at the end of __init__.
"""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QSizeGrip, QSlider,
                               QToolButton, QWidget, QWidgetAction)

SAVE_GEOMETRY_MS = 400


def clear_menu(menu: QMenu) -> None:
    """QMenu.clear() for a menu rebuilt each time it opens: clear() deletes the actions but not
    the submenus made with addMenu() (or what is parented to them), which would pile up."""
    for child in menu.findChildren(QMenu, options=Qt.FindDirectChildrenOnly):
        child.deleteLater()
    menu.clear()


def ask_text(parent: QWidget | None, title: str, label: str, text: str = "") -> tuple[str, bool]:
    """QInputDialog.getText that stays above the always-on-top overlays.

    A plain dialog opened from an overlay lands behind it, where it can't be clicked."""
    dlg = QInputDialog(parent)
    dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setTextEchoMode(QLineEdit.Normal)
    dlg.setTextValue(text)
    dlg.show()
    dlg.raise_()
    dlg.activateWindow()
    ok = dlg.exec() == QInputDialog.Accepted
    value = dlg.textValue()
    dlg.deleteLater()
    return value, ok


class DragHeader(QWidget):
    """Dragging this moves the overlay (unless it is locked)."""

    def __init__(self, overlay: "OverlayWindow"):
        super().__init__(overlay)
        self.overlay = overlay
        self._drag: QPoint | None = None
        self.setCursor(Qt.SizeAllCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and not self.overlay.locked:
            self._drag = e.globalPosition().toPoint() - self.overlay.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None:
            self.overlay.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.overlay.geometry_changed()


class OverlayWindow(QWidget):
    visibility_changed = Signal(bool)
    FOOTER_MS = 4000            # how long flash() messages stay before footer_idle()

    def __init__(self, settings, prefix: str, title: str, *, min_size: tuple[int, int],
                 default_geometry: tuple[str, int, int, int, int], default_opacity: float,
                 style: str, accept_focus: bool = False, opacity_key: str = ""):
        """default_geometry: (anchor, dx, dy, width, height). With anchor "right" the window
        sits `dx` px left of the screen's right edge, with "left" `dx` px from its left edge;
        `dy` is from the top. accept_focus lets the overlay take keyboard focus (text fields).
        opacity_key: the opacity setting, if not "<prefix>.opacity" (windows sharing one slider)."""
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        if not accept_focus:
            flags |= Qt.WindowDoesNotAcceptFocus   # the game keeps keyboard focus on clicks
        super().__init__(None, flags)
        self.settings = settings
        self.prefix = prefix
        self._default_geometry = default_geometry
        self._default_opacity = default_opacity
        self._opacity_key = opacity_key or f"{prefix}.opacity"
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle(title)
        self.setStyleSheet(style)
        self.setMinimumSize(*min_size)
        self.locked = bool(settings.get(f"{prefix}.locked"))
        self.header: DragHeader | None = None
        self.lock_btn: QToolButton | None = None
        self.grip: QSizeGrip | None = None
        self.footer: QLabel | None = None
        self._save_timer = QTimer(self, singleShot=True, interval=SAVE_GEOMETRY_MS)
        self._save_timer.timeout.connect(self._save_geometry)
        self._footer_timer = QTimer(self, singleShot=True, interval=self.FOOTER_MS)
        self._footer_timer.timeout.connect(self.footer_idle)

    def finish_setup(self):
        """Call once the widgets exist: restores geometry, opacity and the lock state."""
        self._restore_geometry()
        self.setWindowOpacity(float(self.settings.get(self._opacity_key, self._default_opacity)))
        self._apply_lock()

    # ----- building blocks -----
    @staticmethod
    def _btn(text: str, tip: str, slot=None) -> QToolButton:
        b = QToolButton()
        b.setText(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.setCursor(Qt.ArrowCursor)
        if slot:
            b.clicked.connect(slot)
        return b

    # ----- geometry -----
    def _restore_geometry(self):
        geo = self.settings.get(f"{self.prefix}.geometry")
        if (isinstance(geo, list) and len(geo) == 4
                and all(isinstance(v, int) and not isinstance(v, bool) for v in geo)):
            rect = QRect(*geo)              # a hand-edited value of another type is ignored
            if any(s.availableGeometry().intersects(rect) for s in QGuiApplication.screens()):
                self.setGeometry(rect)
                return
        screen = QGuiApplication.primaryScreen().availableGeometry()
        anchor, dx, dy, w, h = self._default_geometry
        x = screen.right() - dx if anchor == "right" else screen.left() + dx
        self.setGeometry(x, screen.top() + dy, w, h)

    def geometry_changed(self):
        self._save_timer.start()

    def _save_geometry(self):
        g = self.geometry()
        self.settings.set(f"{self.prefix}.geometry", [g.x(), g.y(), g.width(), g.height()])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.isVisible():
            self.geometry_changed()

    def showEvent(self, e):
        super().showEvent(e)
        self.visibility_changed.emit(True)

    def hideEvent(self, e):
        super().hideEvent(e)
        self.visibility_changed.emit(False)

    # ----- lock, visibility, opacity -----
    def toggle_lock(self):
        self.locked = not self.locked
        self.settings.set(f"{self.prefix}.locked", self.locked)
        self._apply_lock()

    def _apply_lock(self):
        if self.lock_btn is not None:
            if self.lock_btn.isCheckable():
                self.lock_btn.setChecked(self.locked)
            self.lock_btn.setText("🔒" if self.locked else "🔓")
        if self.grip is not None:
            self.grip.setVisible(not self.locked)
        if self.header is not None:
            self.header.setCursor(Qt.ArrowCursor if self.locked else Qt.SizeAllCursor)

    def toggle_visible(self):
        if self.isVisible():
            self.hide()
        else:
            self.present()

    def present(self):
        self.show()
        self.raise_()

    def set_opacity(self, value: float):
        self.setWindowOpacity(value)

    def add_opacity_slider(self, menu):
        """Append a separator and a 30-100% "Opacity" slider (bound to this overlay's opacity setting)."""
        menu.addSeparator()
        box = QWidget(menu)
        row = QHBoxLayout(box)
        row.setContentsMargins(12, 4, 12, 4)
        slider = QSlider(Qt.Horizontal)
        slider.setRange(30, 100)
        slider.setFixedWidth(110)
        slider.setValue(round(float(self.settings.get(self._opacity_key, self._default_opacity)) * 100))
        slider.valueChanged.connect(lambda v: self.settings.set(self._opacity_key, v / 100))
        row.addWidget(QLabel("Opacity"))
        row.addWidget(slider)
        action = QWidgetAction(menu)
        action.setDefaultWidget(box)
        menu.addAction(action)

    # ----- footer messages -----
    def flash(self, message: str):
        """Show a message in the footer for FOOTER_MS, then footer_idle()."""
        if self.footer is not None:
            self.footer.setText(message)
        self._footer_timer.start()

    def footer_idle(self):
        """What the footer shows when no message is up (default: nothing)."""
        if self.footer is not None:
            self.footer.setText("")
