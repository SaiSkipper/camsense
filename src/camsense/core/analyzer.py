"""Runs the MediaPipe models on a frame and returns plain ``FrameObs`` data.

Phones are small in a wide shot, so besides looking at the whole frame (every other frame, to
save time) the detector also gets a zoomed-in crop around each person's hands.

In team mode (a far camera over a room) the body model alone misses small people, so the object
detector also finds people, and the body model runs again on each person it missed, cropped.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Iterator
from pathlib import Path

import numpy as np

from .models import MODELS
from .signals import hand_points
from .types import Box, FaceObs, FrameObs, PhoneObs, Point, PoseObs

PHONE = "cell phone"
PERSON = "person"
PERSON_SCORE = 0.40  # the detector runs at 0.30 for phones; people need a little more


@contextlib.contextmanager
def _ascii_working_dir() -> Iterator[None]:
    """MediaPipe aborts the whole process while building its graphs if the working folder has
    non-ASCII letters (e.g. an Arabic "Documents" folder). Step into a plain folder meanwhile."""
    here = os.getcwd()
    if here.isascii():
        yield
        return
    os.chdir(os.environ.get("SystemRoot", "C:\\Windows") if os.name == "nt" else "/")
    try:
        yield
    finally:
        os.chdir(here)


class Analyzer:
    def __init__(self, model_dir: Path, max_people: int | None = None, phone_every: int = 2, team: bool = False) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        self.team = team
        max_people = max_people or (8 if team else 4)
        self.max_people = max_people
        # Hand MediaPipe the bytes, not a path: it can't open paths with non-ASCII letters.
        data = {m.file: (model_dir / m.file).read_bytes() for m in MODELS}
        video = vision.RunningMode.VIDEO
        with _ascii_working_dir():
            self._face = vision.FaceLandmarker.create_from_options(vision.FaceLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=data["face_landmarker.task"]), running_mode=video,
                num_faces=max_people, output_face_blendshapes=True,
                min_face_detection_confidence=0.5, min_face_presence_confidence=0.5, min_tracking_confidence=0.5,
            ))
            self._pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=data["pose_landmarker_full.task"]), running_mode=video,
                num_poses=max_people, min_pose_detection_confidence=0.5, min_tracking_confidence=0.5,
            ))
            # IMAGE mode: it sees both whole frames and crops, which don't form one video stream.
            # Threshold 0.30: on 192 COCO photos it found 2% more held phones than 0.35 with no extra false alarms.
            self._objects = vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=BaseOptions(model_asset_buffer=data["efficientdet_lite0.tflite"]),
                running_mode=vision.RunningMode.IMAGE, score_threshold=0.30, max_results=25 if team else 5,
                category_allowlist=[PHONE, PERSON] if team else [PHONE],
            ))
            # One body per crop, in IMAGE mode: crops of different people aren't one video stream.
            self._crop_pose = vision.PoseLandmarker.create_from_options(vision.PoseLandmarkerOptions(
                base_options=BaseOptions(model_asset_buffer=data["pose_landmarker_full.task"]),
                running_mode=vision.RunningMode.IMAGE, num_poses=1, min_pose_detection_confidence=0.5,
            )) if team else None
        self._crop_poses: list[PoseObs] = []
        self.phone_every = max(1, phone_every)
        self._count = 0
        self._last_ts = -1

    def analyze(self, rgb: np.ndarray, timestamp_ms: int) -> FrameObs:
        """``rgb``: an H x W x 3 uint8 array. Timestamps must keep increasing."""
        timestamp_ms = max(timestamp_ms, self._last_ts + 1)
        self._last_ts = timestamp_ms
        height, width = rgb.shape[:2]
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb))
        frame = FrameObs(aspect=width / height)

        pose_result = self._pose.detect_for_video(image, timestamp_ms)
        for landmarks in pose_result.pose_landmarks:
            points = [Point(p.x, p.y, p.visibility or 0.0) for p in landmarks]
            box = Box.around(points, 0.5) or Box.around(points)
            frame.poses.append(PoseObs(points, box.expanded(0.08).clipped()))

        face_result = self._face.detect_for_video(image, timestamp_ms)
        for i, landmarks in enumerate(face_result.face_landmarks):
            points = [Point(p.x, p.y) for p in landmarks]
            shapes = {c.category_name: c.score for c in face_result.face_blendshapes[i]} if face_result.face_blendshapes else {}
            frame.faces.append(FaceObs(Box.around(points), points, shapes))

        phones: list[PhoneObs] = []
        if self.team or self._count % self.phone_every == 0:  # team mode needs the people every frame
            for label, box, score in self._detect(image, Box(0, 0, 1, 1), width, height):
                if label == PHONE:
                    phones.append(PhoneObs(box, score))
                elif score >= PERSON_SCORE:
                    frame.person_boxes.append(box)
        if self.team:
            # Crops are the slow part: redo them every other frame and reuse them in between.
            if self._count % 2 == 0:
                full = len(frame.poses)
                self._bodies_in_boxes(rgb, frame)
                self._crop_poses = frame.poses[full:]
            else:
                frame.poses += [c for c in self._crop_poses if all(c.box.iou(p.box) <= 0.5 for p in frame.poses)]
        hands_of = frame.poses[:2]
        if self.team and len(frame.poses) > 2:  # two people's hands per frame, taking turns
            start = (self._count * 2) % len(frame.poses)
            hands_of = (frame.poses + frame.poses)[start:start + 2]
        for region in (r for pose in hands_of if (r := _hands_region(pose, frame.aspect)) is not None):
            if (crop := self._crop(rgb, region)) is not None:
                phones += [PhoneObs(box, score) for label, box, score in self._detect(crop, region, *crop_size(rgb, region))
                           if label == PHONE]
        frame.phones = _dedupe(phones)
        self._count += 1
        return frame

    def _crop(self, rgb: np.ndarray, region: Box):
        height, width = rgb.shape[:2]
        x1, y1, x2, y2 = int(region.x1 * width), int(region.y1 * height), int(region.x2 * width), int(region.y2 * height)
        if x2 - x1 < 32 or y2 - y1 < 32:
            return None
        return self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb[y1:y2, x1:x2]))

    def _bodies_in_boxes(self, rgb: np.ndarray, frame: FrameObs) -> None:
        """Run the body model on each detected person the full-frame pass missed (far, small people)."""
        tries = 0
        for person in sorted(frame.person_boxes, key=lambda b: b.area, reverse=True):
            if len(frame.poses) >= self.max_people or tries >= self.max_people:
                return
            if any(pose.box.iou(person) > 0.5 for pose in frame.poses):
                continue
            region = person.expanded(0.15).clipped()
            crop = self._crop(rgb, region)
            if crop is None:
                continue
            tries += 1
            for landmarks in self._crop_pose.detect(crop).pose_landmarks:
                points = _from_crop([Point(p.x, p.y, p.visibility or 0.0) for p in landmarks], region)
                box = Box.around(points, 0.5) or Box.around(points)
                frame.poses.append(PoseObs(points, box.expanded(0.08).clipped()))

    def _detect(self, image, region: Box, width: int, height: int) -> list[tuple[str, Box, float]]:
        """Detections as (label, box in frame coordinates, score)."""
        found = []
        for detection in self._objects.detect(image).detections:
            b = detection.bounding_box
            box = Box(
                region.x1 + b.origin_x / width * region.width,
                region.y1 + b.origin_y / height * region.height,
                region.x1 + (b.origin_x + b.width) / width * region.width,
                region.y1 + (b.origin_y + b.height) / height * region.height,
            )
            best = detection.categories[0]
            found.append((best.category_name, box.clipped(), best.score))
        return found

    def close(self) -> None:
        for task in (self._face, self._pose, self._objects, self._crop_pose):
            if task is not None:
                task.close()


def crop_size(rgb: np.ndarray, region: Box) -> tuple[int, int]:
    height, width = rgb.shape[:2]
    return int(region.x2 * width) - int(region.x1 * width), int(region.y2 * height) - int(region.y1 * height)


def _from_crop(points: list[Point], region: Box) -> list[Point]:
    """Points found in a crop (0..1 of the crop) as points of the whole frame."""
    return [Point(region.x1 + p.x * region.width, region.y1 + p.y * region.height, p.visibility) for p in points]


def _hands_region(pose: PoseObs, aspect: float) -> Box | None:
    """A square-ish area around both hands, big enough to hold a phone."""
    hands = hand_points(pose, 0.3)
    if not hands:
        return None
    box = Box.around(hands)
    if box is None:
        return None
    side = max(0.28, box.height * 2.2, box.width * aspect * 2.2)  # in frame heights
    c = box.center
    half_h, half_w = side / 2, side / 2 / aspect
    return Box(c.x - half_w, c.y - half_h, c.x + half_w, c.y + half_h).clipped()


def _dedupe(phones: list[PhoneObs]) -> list[PhoneObs]:
    kept: list[PhoneObs] = []
    for phone in sorted(phones, key=lambda p: p.score, reverse=True):
        if all(phone.box.iou(k.box) < 0.4 for k in kept):
            kept.append(phone)
    return kept
