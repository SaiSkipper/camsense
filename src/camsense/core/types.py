"""Plain data that flows from the models to the rules: points, boxes and what was seen in a frame.

Coordinates are normalised to the frame: x and y run from 0 (left/top) to 1 (right/bottom).
Keeping MediaPipe's own types out of here means every rule can be tested without a camera.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Point:
    x: float
    y: float
    visibility: float = 1.0  # how sure the model is that this point is visible (0..1)


@dataclass(frozen=True)
class Box:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def center(self) -> Point:
        return Point((self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2)

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)

    def iou(self, other: Box) -> float:
        """Overlap between two boxes: 0 apart, 1 identical."""
        w = min(self.x2, other.x2) - max(self.x1, other.x1)
        h = min(self.y2, other.y2) - max(self.y1, other.y1)
        if w <= 0 or h <= 0:
            return 0.0
        inter = w * h
        return inter / (self.area + other.area - inter)

    def distance_to(self, p: Point, aspect: float = 1.0) -> float:
        """Distance from a point to the box edge (0 inside), with x stretched by the frame's aspect ratio."""
        dx = max(self.x1 - p.x, 0.0, p.x - self.x2) * aspect
        dy = max(self.y1 - p.y, 0.0, p.y - self.y2)
        return math.hypot(dx, dy)

    def expanded(self, by: float) -> Box:
        dx, dy = self.width * by, self.height * by
        return Box(self.x1 - dx, self.y1 - dy, self.x2 + dx, self.y2 + dy)

    def clipped(self) -> Box:
        return Box(max(0.0, self.x1), max(0.0, self.y1), min(1.0, self.x2), min(1.0, self.y2))

    def union(self, other: Box) -> Box:
        return Box(min(self.x1, other.x1), min(self.y1, other.y1), max(self.x2, other.x2), max(self.y2, other.y2))

    @staticmethod
    def around(points: list[Point], min_visibility: float = 0.0) -> Box | None:
        seen = [p for p in points if p.visibility >= min_visibility]
        if not seen:
            return None
        return Box(min(p.x for p in seen), min(p.y for p in seen), max(p.x for p in seen), max(p.y for p in seen))


@dataclass
class FaceObs:
    box: Box
    landmarks: list[Point]  # MediaPipe's 478 face points
    blendshapes: dict[str, float]  # 52 expression scores such as "mouthSmileLeft" (0..1)


@dataclass
class PoseObs:
    landmarks: list[Point]  # MediaPipe's 33 body points
    box: Box


@dataclass
class PhoneObs:
    box: Box
    score: float


@dataclass
class Observation:
    """One person in one frame: a body, a face, or both, and the phone in their hand if any."""

    box: Box
    face: FaceObs | None = None
    pose: PoseObs | None = None
    phone: PhoneObs | None = None
    phone_at_ear: bool = False


@dataclass
class FrameObs:
    """Everything the models found in one frame, before it's matched to people."""

    faces: list[FaceObs] = field(default_factory=list)
    poses: list[PoseObs] = field(default_factory=list)
    phones: list[PhoneObs] = field(default_factory=list)
    person_boxes: list[Box] = field(default_factory=list)  # team mode: people the object detector found
    aspect: float = 16 / 9  # frame width / height, to measure angles and distances correctly
