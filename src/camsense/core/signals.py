"""Rules that turn one frame's points and face scores into readings: posture, eyes, where
someone is looking and whether a hand is up.

These are estimates from body and face geometry, not facts about a person. Each rule is a small
pure function so it can be tested with made-up points.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .types import FaceObs, Point, PoseObs

VISIBLE = 0.5

# MediaPipe pose landmark numbers
NOSE, L_SHOULDER, R_SHOULDER, L_ELBOW, R_ELBOW, L_WRIST, R_WRIST = 0, 11, 12, 13, 14, 15, 16
HANDS = (15, 16, 17, 18, 19, 20, 21, 22)  # wrists, pinkies, index fingers, thumbs
L_HIP, R_HIP, L_KNEE, R_KNEE, L_ANKLE, R_ANKLE = 23, 24, 25, 26, 27, 28

# MediaPipe face landmark numbers
FOREHEAD, CHIN, NOSE_TIP, FACE_RIGHT, FACE_LEFT = 10, 152, 1, 234, 454

POSTURES = ("standing", "sitting", "lying")


def _mid(points: list[Point], a: int, b: int, min_visibility: float = VISIBLE) -> Point | None:
    """The midpoint of two landmarks, or just one of them if only one is visible."""
    seen = [points[i] for i in (a, b) if points[i].visibility >= min_visibility]
    if not seen:
        return None
    return Point(sum(p.x for p in seen) / len(seen), sum(p.y for p in seen) / len(seen),
                 min(p.visibility for p in seen))


def _angle_from_vertical(top: Point, bottom: Point, aspect: float) -> float:
    """0 degrees when ``bottom`` is straight below ``top``, 90 when level with it."""
    dx = (bottom.x - top.x) * aspect
    dy = bottom.y - top.y
    return math.degrees(math.atan2(abs(dx), dy))  # dy < 0 (upside down) gives more than 90


def _joint_angle(a: Point, b: Point, c: Point, aspect: float) -> float:
    """The angle at ``b`` between a-b-c, in degrees (180 = straight)."""
    v1 = ((a.x - b.x) * aspect, a.y - b.y)
    v2 = ((c.x - b.x) * aspect, c.y - b.y)
    n1, n2 = math.hypot(*v1), math.hypot(*v2)
    if n1 == 0 or n2 == 0:
        return 180.0
    cos = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos))))


# ------------------------------------------------------------------ body
def posture(pose: PoseObs, aspect: float) -> str | None:
    """ "standing", "sitting", "lying", or None when the hips or legs aren't in view to tell."""
    p = pose.landmarks
    shoulders, hips = _mid(p, L_SHOULDER, R_SHOULDER), _mid(p, L_HIP, R_HIP)
    if shoulders is None or hips is None:
        return None
    torso = _angle_from_vertical(shoulders, hips, aspect)
    if torso > 55:
        return "lying"
    knees = _mid(p, L_KNEE, R_KNEE)
    if knees is None:
        return None
    torso_length = math.hypot((hips.x - shoulders.x) * aspect, hips.y - shoulders.y)
    thigh = _angle_from_vertical(hips, knees, aspect)
    if thigh > 50 or (knees.y - hips.y) < 0.35 * torso_length:
        return "sitting"  # thighs run forward, not down
    thigh_length = math.hypot((knees.x - hips.x) * aspect, knees.y - hips.y)
    if thigh_length < 0.55 * torso_length:
        # A standing thigh shows at about 0.6-0.9 of the torso. Much shorter means it
        # points at the camera: someone sitting and facing us.
        return "sitting"
    ankles = _mid(p, L_ANKLE, R_ANKLE)
    if ankles is not None and _joint_angle(hips, knees, ankles, aspect) < 120:
        return "sitting"  # knees bent sharply
    return "standing"


def hand_raised(pose: PoseObs) -> bool:
    """A wrist clearly above its shoulder."""
    p = pose.landmarks
    for wrist, shoulder in ((L_WRIST, L_SHOULDER), (R_WRIST, R_SHOULDER)):
        if p[wrist].visibility >= VISIBLE and p[shoulder].visibility >= VISIBLE:
            shoulder_width = abs(p[L_SHOULDER].x - p[R_SHOULDER].x) or 0.1
            if p[shoulder].y - p[wrist].y > 0.6 * shoulder_width:
                return True
    return False


def hand_points(pose: PoseObs, min_visibility: float = 0.3) -> list[Point]:
    return [pose.landmarks[i] for i in HANDS if pose.landmarks[i].visibility >= min_visibility]


# ------------------------------------------------------------------ face
def _avg(shapes: dict[str, float], *names: str) -> float:
    return sum(shapes.get(n, 0.0) for n in names) / len(names)


def eye_closure(face: FaceObs) -> float:
    """0 wide open .. 1 shut, from both eyes' blink scores."""
    return _avg(face.blendshapes, "eyeBlinkLeft", "eyeBlinkRight")


def yawning(face: FaceObs) -> bool:
    return face.blendshapes.get("jawOpen", 0.0) > 0.6


@dataclass(frozen=True)
class Look:
    down: float  # how far the nose sits towards the chin (rises when looking down)
    side: float  # -0.5 .. 0.5: where the nose sits between the cheeks (0 = straight at the camera)


def look(face: FaceObs) -> Look | None:
    """Head direction from where the nose tip sits inside the face."""
    lm = face.landmarks
    if len(lm) <= max(FOREHEAD, CHIN, NOSE_TIP, FACE_RIGHT, FACE_LEFT):
        return None
    height = lm[CHIN].y - lm[FOREHEAD].y
    width = lm[FACE_LEFT].x - lm[FACE_RIGHT].x
    if abs(height) < 1e-6 or abs(width) < 1e-6:
        return None
    down = (lm[NOSE_TIP].y - lm[FOREHEAD].y) / height
    side = (lm[NOSE_TIP].x - lm[FACE_RIGHT].x) / width - 0.5
    return Look(down, side)
