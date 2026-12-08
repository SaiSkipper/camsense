"""The video area: the frame, the places drawn on it, and a box and labels for each person.

In drawing mode a drag on the picture marks out a new place.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..core import Box, PersonState, Point
from ..core.places import Place
from . import labels, theme

# Body lines to draw for the skeleton (MediaPipe pose landmark numbers).
_BONES = ((11, 12), (11, 13), (13, 15), (12, 14), (14, 16), (11, 23), (12, 24), (23, 24),
          (23, 25), (25, 27), (24, 26), (26, 28))
_KIND_COLORS = {"warn": theme.WARNING, "phone": "#4FD1E8", "hand": "#3DDC97"}
_HEAD_POINTS = range(11)  # nose, eyes, ears, mouth


def head_box(points: list[Point], aspect: float) -> Box | None:
    """Where the head is, from the body points, for blurring when the face itself wasn't found.

    ``aspect`` is the frame's width / height: a head is taller than wide on screen, not in 0..1 units.
    """
    seen = [p for i, p in enumerate(points) if i in _HEAD_POINTS and p.visibility >= 0.5]
    if len(seen) < 2:
        return None
    xs, ys = [p.x for p in seen], [p.y for p in seen]
    width = max(max(xs) - min(xs), 0.02) * 1.4  # ear to ear, plus hair
    height = width * aspect * 1.3
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2 + height * 0.05
    return Box(cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2).clipped()


class VideoView(QWidget):
    place_drawn = Signal(object)  # a Box in 0..1 frame coordinates

    def __init__(self) -> None:
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(480, 300)
        self.image: QImage | None = None
        self.people: list[PersonState] = []
        self.mirror = True
        self.skeleton = False
        self.blur_faces = False
        self.message = "Press Start to turn on the camera"
        self.places: list[Place] = []
        self.names: dict[int, str] = {}  # tracker id -> place name, shown on the person's tag
        self._drawing = False
        self._drag: tuple[QPointF, QPointF] | None = None
        self._font = QFont("Segoe UI", 10)
        self._font.setBold(True)
        self._small = QFont("Segoe UI Emoji, Segoe UI", 9)
        self._small.setBold(True)

    def sizeHint(self) -> QSize:
        return QSize(960, 540)

    def show_frame(self, image: QImage, people: list[PersonState], names: dict[int, str] | None = None) -> None:
        self.image, self.people, self.message = image, people, ""
        self.names = names or {}
        self.update()

    def set_places(self, places: list[Place]) -> None:
        self.places = list(places)
        self.update()

    # ------------------------------------------------------------------ drawing places
    def start_drawing(self) -> bool:
        """Let the next drag mark out a place. False if there's no picture to draw on yet."""
        if self.image is None:
            return False
        self._drawing = True
        self.setCursor(Qt.CursorShape.CrossCursor)
        return True

    def cancel_drawing(self) -> None:
        self._drawing, self._drag = False, None
        self.unsetCursor()
        self.update()

    def _target(self) -> QRectF:
        size = self.image.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2, size.width(), size.height())

    def frame_box(self, a: QPointF, b: QPointF) -> Box:
        """Two points on the widget as a box in frame coordinates (0..1), mirror and black bars removed."""
        target = self._target()

        def to_frame(p: QPointF) -> tuple[float, float]:
            x = min(max((p.x() - target.x()) / target.width(), 0.0), 1.0)
            y = min(max((p.y() - target.y()) / target.height(), 0.0), 1.0)
            return (1 - x if self.mirror else x), y

        (x1, y1), (x2, y2) = to_frame(a), to_frame(b)
        return Box(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))

    def mousePressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self._drawing and event.button() == Qt.MouseButton.LeftButton:
            self._drag = (event.position(), event.position())
        elif self._drawing:
            self.cancel_drawing()

    def mouseMoveEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self._drag is not None:
            self._drag = (self._drag[0], event.position())
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self._drag is None or self.image is None:
            return
        box = self.frame_box(self._drag[0], event.position())
        self.cancel_drawing()
        self.place_drawn.emit(box)

    def keyPressEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        if self._drawing and event.key() == Qt.Key.Key_Escape:
            self.cancel_drawing()
        else:
            super().keyPressEvent(event)

    def clear(self, message: str) -> None:
        self.image, self.people, self.message = None, [], message
        self.update()

    def rendered(self) -> QImage:
        """The current frame with its overlays, at the camera's resolution (for snapshots)."""
        if self.image is None:
            return QImage()
        out = QImage(self.image.size(), QImage.Format.Format_RGB32)
        painter = QPainter(out)
        self._paint(painter, QRectF(0, 0, out.width(), out.height()))
        painter.end()
        return out

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:  # noqa: ANN001 - Qt event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QPainterPath()
        frame.addRoundedRect(QRectF(self.rect()), 16, 16)
        painter.setClipPath(frame)
        painter.fillRect(self.rect(), QColor("#07090B"))
        if self.image is None or self.image.isNull():
            painter.setPen(QColor(theme.MUTED))
            painter.setFont(QFont("Segoe UI", 12))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self.message)
            return
        self._paint(painter, self._target())
        if self._drawing:
            painter.setPen(QColor(theme.TEXT))
            painter.setFont(QFont("Segoe UI", 10))
            painter.drawText(QRectF(self.rect()).adjusted(0, 12, 0, 0), Qt.AlignmentFlag.AlignHCenter,
                             "Drag over the picture to mark the place. Esc to cancel.")
        if self._drag is not None:
            painter.setPen(QPen(QColor(theme.ACCENT), 2, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(108, 140, 255, 40))
            painter.drawRect(QRectF(self._drag[0], self._drag[1]).normalized())

    def _paint(self, painter: QPainter, target: QRectF) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        image = self.image.mirrored(True, False) if self.mirror else self.image
        painter.drawImage(target, image)
        scale = target.width() / 960  # labels keep the same look at any size

        def rect(box: Box) -> QRectF:
            x1, x2 = (1 - box.x2, 1 - box.x1) if self.mirror else (box.x1, box.x2)
            return QRectF(target.x() + x1 * target.width(), target.y() + box.y1 * target.height(),
                          (x2 - x1) * target.width(), box.height * target.height())

        def point(x: float, y: float) -> QPointF:
            x = 1 - x if self.mirror else x
            return QPointF(target.x() + x * target.width(), target.y() + y * target.height())

        self._paint_places(painter, rect, scale)

        if self.blur_faces:
            for person in self.people:
                if person.face_box:
                    self._pixelate(painter, rect(person.face_box.expanded(0.15).clipped()), image, target)
                elif person.pose_points:  # the face is turned away or too small: blur the head instead
                    head = head_box(person.pose_points, image.width() / max(image.height(), 1))
                    if head is not None:
                        self._pixelate(painter, rect(head), image, target)

        for person in self.people:
            color = QColor(theme.PERSON_COLORS[(person.id - 1) % len(theme.PERSON_COLORS)])
            if self.skeleton and person.pose_points:
                pen = QPen(color, max(2.0, 3 * scale))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                painter.setPen(pen)
                pts = person.pose_points
                for a, b in _BONES:
                    if pts[a].visibility > 0.5 and pts[b].visibility > 0.5:
                        painter.drawLine(point(pts[a].x, pts[a].y), point(pts[b].x, pts[b].y))
            if person.phone_box:
                painter.setPen(QPen(QColor("#4FD1E8"), max(1.5, 2 * scale), Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect(person.phone_box), 6, 6)
            box = rect(person.box)
            painter.setPen(QPen(color, max(2.0, 2.5 * scale)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(box, 12 * scale, 12 * scale)
            self._labels(painter, person, box, color, scale)

    def _labels(self, painter: QPainter, person: PersonState, box: QRectF, color: QColor, scale: float) -> None:
        font = QFont(self._font)
        font.setPointSizeF(max(8.0, 10 * scale))
        small = QFont(self._small)
        small.setPointSizeF(max(7.5, 9 * scale))
        pad = 7 * scale
        # name tag above the box
        name = self.names.get(person.id, f"Person {person.id}")
        metrics = QFontMetricsF(font)
        tag = QRectF(box.left(), box.top() - metrics.height() - 2 * pad, metrics.horizontalAdvance(name) + 2.4 * pad,
                     metrics.height() + 1.4 * pad)
        if tag.top() < 0:
            tag.moveTop(box.top() + pad)
            tag.moveLeft(box.left() + pad)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(tag, tag.height() / 2, tag.height() / 2)
        painter.setPen(QColor("#0b1030"))
        painter.setFont(font)
        painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, name)
        # state chips stacked inside the box, top left
        metrics = QFontMetricsF(small)
        y = max(box.top(), tag.bottom()) + pad
        for text, kind in labels.chips(person):
            width = metrics.horizontalAdvance(text) + 2.2 * pad
            chip = QRectF(box.left() + pad, y, width, metrics.height() + 1.1 * pad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 12, 16, 205))
            painter.drawRoundedRect(chip, chip.height() / 2, chip.height() / 2)
            painter.setPen(QColor(_KIND_COLORS.get(kind, theme.TEXT)))
            painter.setFont(small)
            painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, text)
            y = chip.bottom() + 0.6 * pad

    def _paint_places(self, painter: QPainter, rect, scale: float) -> None:  # noqa: ANN001 - the rect helper
        font = QFont(self._small)
        font.setPointSizeF(max(7.5, 9 * scale))
        metrics = QFontMetricsF(font)
        for place in self.places:
            area = rect(place.box)
            shared = place.kind == "shared"
            color = QColor(theme.MUTED if shared else theme.ACCENT)
            painter.setPen(QPen(color, max(1.5, 2 * scale), Qt.PenStyle.DashLine if shared else Qt.PenStyle.SolidLine))
            fill = QColor(color)
            fill.setAlpha(22)
            painter.setBrush(fill)
            painter.drawRoundedRect(area, 6 * scale, 6 * scale)
            pad = 5 * scale
            tag = QRectF(area.left() + pad, area.top() + pad, metrics.horizontalAdvance(place.name) + 2 * pad,
                         metrics.height() + pad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(10, 12, 16, 190))
            painter.drawRoundedRect(tag, 4 * scale, 4 * scale)
            painter.setPen(color)
            painter.setFont(font)
            painter.drawText(tag, Qt.AlignmentFlag.AlignCenter, place.name)

    @staticmethod
    def _pixelate(painter: QPainter, area: QRectF, image: QImage, target: QRectF) -> None:
        """Cover a face with big blocks: privacy mode for screenshots and screen sharing."""
        sx = image.width() / target.width()
        sy = image.height() / target.height()
        source = QRectF((area.x() - target.x()) * sx, (area.y() - target.y()) * sy, area.width() * sx, area.height() * sy)
        piece = image.copy(source.toRect())
        if piece.isNull():
            return
        tiny = piece.scaled(max(1, piece.width() // 14), max(1, piece.height() // 14))
        blocks = tiny.scaled(piece.size())
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(area, blocks)
        painter.restore()
