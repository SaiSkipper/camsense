"""Put one frame's faces, bodies and phones together into people.

A body and a face belong together when the body's nose sits on the face. A phone belongs to the
person whose hand is on it, or, with no body in view, to the face it's held up to.
"""

from __future__ import annotations

import math

from .signals import NOSE, hand_points
from .types import Box, FaceObs, FrameObs, Observation, PhoneObs


def _upper_body_from_face(face: FaceObs) -> Box:
    """Where a person's head and shoulders are when only their face was found."""
    b = face.box
    return Box(b.x1 - b.width, b.y1 - 0.3 * b.height, b.x2 + b.width, b.y2 + 2.2 * b.height).clipped()


def _face_for(pose_nose, faces: list[FaceObs], used: set[int], aspect: float) -> int | None:
    best, best_distance = None, math.inf
    for i, face in enumerate(faces):
        if i in used:
            continue
        distance = face.box.distance_to(pose_nose, aspect)
        if distance < 0.5 * max(face.box.width * aspect, face.box.height) and distance < best_distance:
            best, best_distance = i, distance
    return best


def at_ear(phone: Box, face: Box) -> bool:
    """A phone beside the face, level with it: someone on a call."""
    level = face.y1 - 0.2 * face.height <= phone.center.y <= face.y2 + 0.4 * face.height
    beside = abs(phone.center.x - face.center.x) > 0.3 * face.width
    touching = phone.iou(face.expanded(0.45)) > 0
    return level and beside and touching


def combine(frame: FrameObs) -> list[Observation]:
    aspect = frame.aspect
    people: list[Observation] = []
    used: set[int] = set()
    for pose in frame.poses:
        nose = pose.landmarks[NOSE]
        face = None
        if nose.visibility >= 0.3 and (i := _face_for(nose, frame.faces, used, aspect)) is not None:
            used.add(i)
            face = frame.faces[i]
        box = pose.box if face is None else pose.box.union(face.box)
        people.append(Observation(box, face=face, pose=pose))
    for i, face in enumerate(frame.faces):
        if i not in used:
            people.append(Observation(_upper_body_from_face(face), face=face))

    for phone in sorted(frame.phones, key=lambda p: p.score, reverse=True):
        owner = _owner(phone, people, aspect)
        if owner is not None:
            owner.phone = phone
            owner.phone_at_ear = owner.face is not None and at_ear(phone.box, owner.face.box)
    return people


def _owner(phone: PhoneObs, people: list[Observation], aspect: float) -> Observation | None:
    diagonal = math.hypot(phone.box.width * aspect, phone.box.height)
    reach = max(0.06, 0.6 * diagonal)
    best, best_distance = None, math.inf
    for person in people:
        if person.phone is not None:
            continue
        if person.pose is not None:
            hands = hand_points(person.pose)
            distance = min((phone.box.distance_to(p, aspect) for p in hands), default=math.inf)
            limit = reach
        else:
            distance = phone.box.distance_to(person.face.box.center, aspect) if person.face else math.inf
            limit = 1.6 * person.face.box.width * aspect if person.face else 0
        if distance <= limit and distance < best_distance:
            best, best_distance = person, distance
    if best is None:  # a phone held up near a face, with the hands out of view
        for person in people:
            if person.phone is None and person.face is not None and at_ear(phone.box, person.face.box):
                return person
    return best
