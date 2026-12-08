"""Small line icons drawn from SVG, tinted to any colour, plus the app's own icon."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

_PATHS = {
    "camera": '<path d="M3 8a2 2 0 0 1 2-2h2l1.5-2h7L17 6h2a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>'
              '<circle cx="12" cy="12.5" r="3.5"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    "video": '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3"/>',
    "snapshot": '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 15l5-5 4 4 3-3 6 6"/>',
    "save": '<path d="M12 3v12M7 10l5 5 5-5M4 19h16"/>',
    "clear": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "shield": '<path d="M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    "people": '<circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.4 3-5.5 6-5.5s5.4 2.1 6 5.5"/>'
              '<circle cx="17" cy="9" r="2.5"/><path d="M15.5 14.3c2.6-.4 4.8 1.4 5.5 4.7"/>',
}


def icon(name: str, color: str, size: int = 18) -> QIcon:
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
        f'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{_PATHS[name]}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def app_icon() -> QIcon:
    """A rounded tile with an eye and a focus frame: CamSense's logo, drawn in code."""
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        p = QPainter(pixmap)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        gradient = QLinearGradient(0, 0, size, size)
        gradient.setColorAt(0, QColor("#6C8CFF"))
        gradient.setColorAt(1, QColor("#B36BFF"))
        tile = QPainterPath()
        tile.addRoundedRect(QRectF(0, 0, size, size), size * 0.24, size * 0.24)
        p.fillPath(tile, gradient)
        ink = QColor("#0b1030")
        pen = QPen(ink, max(1.0, size * 0.07), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        m, c = size * 0.2, size * 0.13  # focus-frame corners
        for x, y, dx, dy in ((m, m, 1, 1), (size - m, m, -1, 1), (m, size - m, 1, -1), (size - m, size - m, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * c, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * c))
        eye = QPainterPath()
        cx, cy, w, h = size / 2, size / 2, size * 0.34, size * 0.19
        eye.moveTo(cx - w, cy)
        eye.quadTo(cx, cy - 2 * h, cx + w, cy)
        eye.quadTo(cx, cy + 2 * h, cx - w, cy)
        p.drawPath(eye)
        p.setBrush(ink)
        p.drawEllipse(QPointF(cx, cy), size * 0.08, size * 0.08)
        p.end()
        result.addPixmap(pixmap)
    return result
