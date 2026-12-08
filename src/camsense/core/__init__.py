"""CamSense's engine. Only ``analyzer`` needs MediaPipe; everything else is plain Python."""

from .log import save_events
from .people import combine
from .tracker import Event, PersonState, Tracker
from .types import Box, FaceObs, FrameObs, Observation, PhoneObs, Point, PoseObs

__all__ = [
    "Box", "Event", "FaceObs", "FrameObs", "Observation", "PersonState", "PhoneObs", "Point", "PoseObs", "Tracker",
    "combine", "save_events",
]
