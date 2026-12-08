"""Shared look and small Qt helpers for the price-check overlay and the currency view."""
from __future__ import annotations

from PySide6.QtWidgets import QLayout, QWidget

GOLD = "#f2d27a"
GREEN = "#6bd48a"
RED = "#e08a8a"
AMBER = "#e0b04a"
MUTED = "#8a8f98"
TEXT = "#e6e9ee"
GRID = "#2c3139"

_STYLE = """
#Frame { background-color: rgba(18, 20, 24, 240); border: 1px solid #3a3f47; border-radius: 8px; }
QLabel, QCheckBox { color: #d9dde3; }
#Title { font-size: 15px; font-weight: 600; color: @GOLD; }
#Sub, #Footer { color: @MUTED; font-size: 11px; }
#Row { background: #1a1d22; border: 1px solid @GRID; border-radius: 5px; }
#Row[on="true"] { border: 1px solid #5a4f2a; background: #1f1d17; }
#RowText { color: @TEXT; }
#Row[on="false"] #RowText { color: @MUTED; }
#Badge { color: @MUTED; font-size: 9px; font-weight: 700; }
#Tier { color: #0f1114; background: @GOLD; border-radius: 3px; font-size: 9px; font-weight: 700; padding: 0 3px; }
#Pseudo { color: #7fb4ff; font-size: 9px; font-weight: 700; }
QLineEdit { background: #101215; color: @TEXT; border: 1px solid #343a43; border-radius: 3px; padding: 1px 3px; }
QLineEdit:focus { border: 1px solid @GOLD; }
QCheckBox::indicator { width: 14px; height: 14px; border: 1px solid #4a515c; border-radius: 3px; background: #101215; }
QCheckBox::indicator:checked { background: @GOLD; border: 1px solid @GOLD; }
QToolButton, QPushButton { color: #c9ced6; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }
QToolButton:hover, QPushButton:hover { background: @GRID; border-radius: 4px; }
#Tab { border-bottom: 2px solid transparent; font-weight: 600; }
#Tab:checked { color: @GOLD; border-bottom: 2px solid @GOLD; }
#Trade { background: #2a2f37; border: 1px solid #4a515c; border-radius: 4px; color: @GOLD; font-weight: 600; padding: 3px 10px; }
#Trade:hover { background: #343a43; }
#Trade:disabled { color: #5d626b; }
#CName { font-size: 15px; font-weight: 600; color: @GOLD; }
#CMain { font-size: 14px; font-weight: 600; color: @TEXT; }
#Th { color: @MUTED; font-size: 10px; font-weight: 700; }
#Cell { color: @TEXT; }
#Matched { color: #d9dde3; font-weight: 600; }
#Summary { color: @GOLD; }
#Err { color: @RED; }
QComboBox { background: #101215; color: @TEXT; border: 1px solid #343a43; border-radius: 3px; padding: 1px 4px; }
QComboBox QAbstractItemView { background: #1c1f24; color: #d9dde3; selection-background-color: @GRID; }
QScrollArea, #Body { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: #3a3f47; border-radius: 4px; min-height: 20px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QMenu { background: #1c1f24; color: #d9dde3; border: 1px solid #3a3f47; }
QMenu::item:selected { background: @GRID; }
"""

STYLE = (_STYLE.replace("@GOLD", GOLD).replace("@MUTED", MUTED).replace("@TEXT", TEXT)
         .replace("@GRID", GRID).replace("@RED", RED))


def fmt_value(v: float) -> str:
    """Rounded to a readable precision: 1,234 · 12.3 · 1.23 · 0.0123."""
    if v >= 100:
        return f"{v:,.0f}"
    if v >= 10:
        return f"{v:,.1f}"
    if v >= 1:
        return f"{v:,.2f}"
    return f"{v:.3g}"


def clear_layout(layout: QLayout) -> None:
    """Remove and delete every widget in a layout."""
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().deleteLater()


def repolish(w: QWidget) -> None:
    """Re-apply the style sheet after a dynamic property change."""
    w.style().unpolish(w)
    w.style().polish(w)
