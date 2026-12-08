"""Overlay panel for currency-exchange items: current value in each unit plus a 7-day price graph."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap)
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QToolTip, QVBoxLayout,
                               QWidget)

from . import ninja, ui
from .ui import clear_layout, fmt_value

GREEN, RED, MUTED = QColor(ui.GREEN), QColor(ui.RED), QColor(ui.MUTED)
ICON_SIZE = 44
AXIS_WIDTH = 44           # left margin of the chart for the value labels
FLAT_SPAN = 0.02          # a flat series is drawn as if it moved by 2%


class SparkChart(QWidget):
    """Line chart of a short price series. Hover shows the value at each day."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(120)
        self.setMouseTracking(True)
        self.values: list[float] = []
        self.unit = ""

    def set_data(self, values: list[float], unit: str):
        self.values, self.unit = values, unit
        self.update()

    def _plot_rect(self) -> QRectF:
        return QRectF(AXIS_WIDTH, 8, max(10, self.width() - AXIS_WIDTH - 10), max(10, self.height() - 26))

    def _points(self) -> list[QPointF]:
        r = self._plot_rect()
        lo, hi = min(self.values), max(self.values)
        span = (hi - lo) or max(abs(hi), 1) * FLAT_SPAN
        n = len(self.values)
        return [QPointF(r.left() + (r.width() * i / (n - 1) if n > 1 else r.width() / 2),
                        r.bottom() - r.height() * (v - lo) / span) for i, v in enumerate(self.values)]

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self._plot_rect()
        small = QFont(self.font())
        small.setPixelSize(10)
        p.setFont(small)
        if len(self.values) < 2:
            p.setPen(MUTED)
            p.drawText(self.rect(), Qt.AlignCenter, "No price history yet")
            return
        lo, hi = min(self.values), max(self.values)
        grid = QPen(QColor(ui.GRID))
        p.setPen(grid)
        for frac in (0, 0.5, 1):
            y = r.bottom() - r.height() * frac
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(MUTED)
            p.drawText(QRectF(0, y - 7, 40, 14), Qt.AlignRight | Qt.AlignVCenter,
                       fmt_value(lo + (hi - lo) * frac))
            p.setPen(grid)
        pts = self._points()
        up = self.values[-1] >= self.values[0]
        color = GREEN if up else RED
        path = QPainterPath(pts[0])
        for pt in pts[1:]:
            path.lineTo(pt)
        fill = QPainterPath(path)
        fill.lineTo(QPointF(pts[-1].x(), r.bottom()))
        fill.lineTo(QPointF(pts[0].x(), r.bottom()))
        fill.closeSubpath()
        grad = QLinearGradient(0, r.top(), 0, r.bottom())
        top = QColor(color)
        top.setAlpha(80)
        bottom = QColor(color)
        bottom.setAlpha(0)
        grad.setColorAt(0, top)
        grad.setColorAt(1, bottom)
        p.fillPath(fill, grad)
        p.setPen(QPen(color, 2))
        p.drawPath(path)
        p.setBrush(color)
        for pt in pts:
            p.drawEllipse(pt, 2.5, 2.5)
        p.setPen(MUTED)
        n = len(pts)
        for i, pt in enumerate(pts):
            label = "now" if i == n - 1 else f"{n - 1 - i}d"
            if n <= 8 or i % 2 == (n - 1) % 2:
                p.drawText(QRectF(pt.x() - 20, r.bottom() + 4, 40, 14), Qt.AlignCenter, label)

    def mouseMoveEvent(self, e):
        if len(self.values) < 2:
            return
        pts = self._points()
        i = min(range(len(pts)), key=lambda k: abs(pts[k].x() - e.position().x()))
        d = len(pts) - 1 - i
        when = "now" if d == 0 else f"{d} day{'s' if d != 1 else ''} ago"
        QToolTip.showText(e.globalPosition().toPoint(), f"{fmt_value(self.values[i])} {self.unit} · {when}", self)


class CurrencyView(QWidget):
    def __init__(self):
        super().__init__()
        self.quote: ninja.Quote | None = None
        self.league = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        head = QHBoxLayout()
        self.icon = QLabel()
        self.icon.setFixedSize(ICON_SIZE, ICON_SIZE)
        self.icon.setAlignment(Qt.AlignCenter)
        head.addWidget(self.icon)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.name = QLabel(objectName="CName")
        self.name.setWordWrap(True)
        self.cat = QLabel(objectName="Sub")
        col.addWidget(self.name)
        col.addWidget(self.cat)
        head.addLayout(col, 1)
        lay.addLayout(head)

        card = QFrame(objectName="Row")
        card.setProperty("on", True)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 8, 10, 8)
        self.main = QLabel(objectName="CMain")
        self.stack = QLabel(objectName="Summary")
        self.stack.setWordWrap(True)
        cl.addWidget(self.main)
        cl.addWidget(self.stack)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(1)
        cl.addLayout(self.grid)
        lay.addWidget(card)

        self.facts = QLabel(objectName="Sub")
        self.facts.setWordWrap(True)
        self.facts.setTextFormat(Qt.RichText)
        lay.addWidget(self.facts)

        self.chart_title = QLabel(objectName="Th")
        lay.addWidget(self.chart_title)
        self.chart = SparkChart()
        lay.addWidget(self.chart)

        row = QHBoxLayout()
        self.source = QLabel("Prices from poe.ninja", objectName="Sub")
        self.open_btn = QPushButton("poe.ninja ↗", objectName="Trade")
        self.open_btn.setFocusPolicy(Qt.NoFocus)
        self.open_btn.clicked.connect(self._open)
        row.addWidget(self.source, 1)
        row.addWidget(self.open_btn)
        lay.addLayout(row)
        lay.addStretch(1)

    def show_quote(self, q: ninja.Quote, league: str, stack: int, icon: bytes | None):
        self.quote, self.league = q, league
        self.name.setText(q.name)
        self.cat.setText(f"Currency exchange · {q.category} · {league}")
        pm = QPixmap()
        if icon and pm.loadFromData(icon):
            self.icon.setPixmap(pm.scaled(ICON_SIZE, ICON_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.icon.clear()
        unit = ninja.best_unit(q)
        if unit:
            self.main.setText(f"1 {q.name} ≈ {fmt_value(q.values[unit])} {unit}")
            self.stack.setText(f"Stack of {stack}: ≈ {fmt_value(q.values[unit] * stack)} {unit}"
                               if stack > 1 else "")
        else:
            self.main.setText("No price on poe.ninja yet")
            self.stack.setText("")
        clear_layout(self.grid)
        row = -1
        for name, v in sorted(q.values.items(), key=lambda kv: kv[1]):
            if name == unit:
                continue
            row += 1
            self.grid.addWidget(QLabel(name, objectName="Sub"), row, 0)
            total = v * stack
            self.grid.addWidget(QLabel(fmt_value(total) + (f"  ({fmt_value(v)} each)" if stack > 1 else ""),
                                       objectName="Cell"), row, 1)
        color = ui.GREEN if q.change >= 0 else ui.RED
        facts = [f'7-day change: <span style="color:{color}">{q.change:+.1f}%</span>']
        if q.volume:
            facts.append(f"traded volume ≈ {fmt_value(q.volume)} {q.unit_names.get(q.primary, q.primary)}")
        if q.pair_rate and q.pair_name:
            facts.append(f"most traded against {q.pair_name}: 1 {q.pair_name} = {fmt_value(q.pair_rate)} {q.name}")
        self.facts.setText(" · ".join(facts))
        self.chart_title.setText(f"PRICE, LAST 7 DAYS (IN {unit.upper()})" if unit else "")
        self.chart.set_data(ninja.history_prices(q, unit), unit)

    def _open(self):
        if self.quote:
            QDesktopServices.openUrl(QUrl(ninja.page_url(self.league, self.quote.slug)))
