"""A card per worker or place: what they're doing now, today's totals, and a timeline of the day."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..core.daylog import Block
from ..core.report import COLORS, duration, label
from . import theme


class Timeline(QWidget):
    """Today's blocks as one thin coloured bar, from the first block to now."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedHeight(8)
        self._blocks: list[Block] = []
        self._start: datetime | None = None
        self._end: datetime | None = None

    def sizeHint(self) -> QSize:
        return QSize(200, 8)

    def set_blocks(self, blocks: list[Block], start: datetime | None, end: datetime | None) -> None:
        self._blocks, self._start, self._end = blocks, start, end
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: ANN001 - Qt event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(area, 4, 4)
        painter.setClipPath(clip)
        painter.fillRect(area, QColor(theme.BORDER))
        if not self._blocks or self._start is None or self._end is None:
            return
        span = max((self._end - self._start).total_seconds(), 1.0)
        for b in self._blocks:
            x = (b.start - self._start).total_seconds() / span * area.width()
            w = max(b.seconds / span * area.width(), 1.0)
            painter.fillRect(QRectF(x, 0, w, area.height()), QColor(COLORS.get(b.activity, theme.MUTED)))


class WorkerCard(QFrame):
    def __init__(self, name: str, color: str) -> None:
        super().__init__(objectName="personCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(7)
        head = QHBoxLayout()
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {color}; font-size: 13pt;")
        head.addWidget(dot)
        title = QLabel(name, objectName="personName")
        title.setTextFormat(Qt.TextFormat.PlainText)  # a place name is never read as HTML
        head.addWidget(title)
        head.addStretch(1)
        self.activity = QLabel("", objectName="rowValue")
        head.addWidget(self.activity)
        layout.addLayout(head)
        self.timeline = Timeline()
        layout.addWidget(self.timeline)
        self.totals = QLabel("", objectName="subtle")
        self.totals.setWordWrap(True)
        layout.addWidget(self.totals)

    def show_state(self, activity: str, totals: dict[str, float], blocks: list[Block],
                   start: datetime | None, end: datetime | None) -> None:
        self.activity.setText(label(activity))
        self.activity.setStyleSheet(f"color: {COLORS.get(activity, theme.TEXT)};")
        parts = [f"{label(a)} {duration(s)}" for a, s in sorted(totals.items(), key=lambda kv: -kv[1]) if s >= 1]
        self.totals.setText(" · ".join(parts) if parts else "Just started")
        self.timeline.set_blocks(blocks, start, end)
