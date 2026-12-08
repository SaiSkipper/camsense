"""Follow people from frame to frame and turn flickering per-frame readings into steady states.

A reading has to hold for a moment before it's shown (no flashing between "sitting" and
"standing"), sleep needs the eyes shut for a few seconds, and a phone stays "in hand" through the
odd frame the detector misses it. Changes of state become events for the log.
"""

from __future__ import annotations

import math
from collections import Counter, deque
from dataclasses import dataclass, field

from . import signals
from .types import Box, Observation, Point

TIME_STEP_LIMIT = 0.5  # seconds: a longer gap between frames isn't counted towards totals
MOTION_POINTS = (11, 12, 13, 14, 15, 16)  # shoulders, elbows, wrists
MOTION_SMOOTHING = 2.0  # seconds


@dataclass
class Event:
    time: float  # seconds since tracking started
    person: int
    text: str
    kind: str  # "people", "phone", "sleep", "posture", "hand"


@dataclass
class PersonState:
    """What the app shows for one person right now."""

    id: int
    box: Box
    alertness: str | None = None  # "awake", "drowsy", "asleep"
    eyes_closed_for: float = 0.0
    phone: str = "none"  # "none", "holding", "using", "call"
    posture: str | None = None  # "standing", "sitting", "lying"
    looking: str | None = None  # "camera", "away", "down"
    hand_raised: bool = False
    motion: float = 0.0  # upper-body movement in body heights per second, smoothed over ~2 s
    seen_for: float = 0.0
    totals: dict[str, float] = field(default_factory=dict)  # seconds: "phone", "asleep"
    face_box: Box | None = None
    pose_points: list[Point] | None = None
    phone_box: Box | None = None


def _steady(history: deque, current, share: float = 0.6):
    """The value that fills most of the recent history, or the current one if none does."""
    if not history:
        return current
    value, count = Counter(history).most_common(1)[0]
    return value if count >= share * len(history) else current


class Track:
    def __init__(self, track_id: int, obs: Observation, now: float) -> None:
        self.id = track_id
        self.box = obs.box
        self.first_seen = self.last_seen = self.last_update = now
        self.look_down_rest: float | None = None
        self.postures: deque[str | None] = deque(maxlen=10)
        self.hands: deque[bool] = deque(maxlen=8)
        self.phone_times: deque[float] = deque(maxlen=12)
        self.call_until = 0.0
        self.last_pose: list[Point] | None = None
        self.eyes_closed_since: float | None = None
        self.jaw_open_since: float | None = None
        self.last_yawn = -1e9
        self.state = PersonState(track_id, obs.box)

    def update(self, obs: Observation, now: float, aspect: float, sleep_after: float) -> list[Event]:
        events: list[Event] = []
        dt = min(max(now - self.last_update, 0.0), TIME_STEP_LIMIT)
        self.last_update = self.last_seen = now
        self.box = obs.box
        old = self.state
        new = PersonState(self.id, obs.box, totals=dict(old.totals))
        new.seen_for = now - self.first_seen
        new.face_box = obs.face.box if obs.face else None
        new.pose_points = obs.pose.landmarks if obs.pose else None

        # posture and raised hand: from the body
        if obs.pose is not None:
            self.postures.append(signals.posture(obs.pose, aspect))
            self.hands.append(signals.hand_raised(obs.pose))
        new.posture = _steady(self.postures, old.posture)
        new.motion = self._motion(obs, old.motion, dt)
        new.hand_raised = bool(self.hands) and sum(self.hands) >= 0.6 * len(self.hands)

        # phone: on after two sightings within a second, off after 1.5 s without one
        if obs.phone is not None:
            self.phone_times.append(now)
            new.phone_box = obs.phone.box
            if obs.phone_at_ear:
                self.call_until = now + 1.5
        recent = [t for t in self.phone_times if now - t <= 1.0]
        last = self.phone_times[-1] if self.phone_times else -1e9
        holding = len(recent) >= 2 or (old.phone != "none" and now - last <= 1.5)

        # face: where they look, eyes, yawns
        if obs.face is not None:
            new.looking = self._looking(obs, holding)
            closure = signals.eye_closure(obs.face)
            limit = 0.75 if (new.looking == "down" or holding) else 0.55  # eyelids drop when reading a phone
            if closure >= limit:
                self.eyes_closed_since = self.eyes_closed_since if self.eyes_closed_since is not None else now
            else:
                self.eyes_closed_since = None
            if signals.yawning(obs.face):
                self.jaw_open_since = self.jaw_open_since if self.jaw_open_since is not None else now
                if now - self.jaw_open_since >= 1.0 and now - self.last_yawn > 5:
                    self.last_yawn = now
                    events.append(Event(now, self.id, "yawned", "sleep"))
            else:
                self.jaw_open_since = None
            new.eyes_closed_for = 0.0 if self.eyes_closed_since is None else now - self.eyes_closed_since
            if new.eyes_closed_for >= sleep_after and not holding:
                new.alertness = "asleep"
            elif new.eyes_closed_for >= 1.0 or now - self.last_yawn < 15:
                new.alertness = "drowsy"
            else:
                new.alertness = "awake"
        else:
            # Face hidden (turned away, or lying face down): keep sleep going a little while, otherwise unknown.
            new.looking = None
            asleep_before = old.alertness == "asleep" and now - (self.eyes_closed_since or now) < 60
            new.alertness = "asleep" if asleep_before and new.posture == "lying" else None
            new.eyes_closed_for = old.eyes_closed_for if new.alertness == "asleep" else 0.0

        if holding:
            if now < self.call_until:
                new.phone = "call"
            elif new.looking == "down":
                new.phone = "using"
            else:
                new.phone = "holding"

        # totals
        if new.phone != "none":
            new.totals["phone"] = new.totals.get("phone", 0.0) + dt
        if new.alertness == "asleep":
            new.totals["asleep"] = new.totals.get("asleep", 0.0) + dt

        events += self._changes(old, new, now)
        self.state = new
        return events

    def _motion(self, obs: Observation, before: float, dt: float) -> float:
        """Upper-body movement since the last frame, smoothed so one jumpy frame doesn't count."""
        if obs.pose is None:
            self.last_pose = None
            return before
        now_points, last, self.last_pose = obs.pose.landmarks, self.last_pose, obs.pose.landmarks
        if last is None or dt <= 0:
            return before
        moves = [math.hypot(now_points[i].x - last[i].x, now_points[i].y - last[i].y) for i in MOTION_POINTS
                 if now_points[i].visibility >= signals.VISIBLE and last[i].visibility >= signals.VISIBLE]
        height = obs.pose.box.height
        if not moves or height <= 0:
            return before
        speed = sum(moves) / len(moves) / height / dt
        alpha = min(1.0, dt / MOTION_SMOOTHING)
        return before + alpha * (speed - before)

    def _looking(self, obs: Observation, holding: bool) -> str | None:
        look = signals.look(obs.face) if obs.face else None
        if look is None:
            return None
        if abs(look.side) > 0.18:
            return "away"
        if self.look_down_rest is None:
            self.look_down_rest = look.down
        elif not holding and abs(look.side) < 0.12:
            self.look_down_rest += 0.02 * (look.down - self.look_down_rest)  # learn their usual head angle
        return "down" if look.down - self.look_down_rest > 0.07 else "camera"

    def _changes(self, old: PersonState, new: PersonState, now: float) -> list[Event]:
        events = []

        def add(text: str, kind: str) -> None:
            events.append(Event(now, self.id, text, kind))

        if old.phone == "none" and new.phone != "none":
            add("picked up a phone", "phone")
        elif old.phone != "none" and new.phone == "none":
            add("put the phone down", "phone")
        if new.phone == "call" and old.phone != "call":
            add("is on a call", "phone")
        if new.alertness == "asleep" and old.alertness != "asleep":
            add("fell asleep", "sleep")
        elif old.alertness == "asleep" and new.alertness == "awake":
            add("woke up", "sleep")
        if new.posture and old.posture and new.posture != old.posture:
            add({"standing": "stood up", "sitting": "sat down", "lying": "lay down"}[new.posture], "posture")
        if new.hand_raised and not old.hand_raised:
            add("raised a hand", "hand")
        return events


class Tracker:
    """Give each person a steady number and state. ``update`` once per analysed frame."""

    def __init__(self, sleep_after: float = 3.0, forget_after: float = 1.5) -> None:
        self.sleep_after = sleep_after
        self.forget_after = forget_after
        self.tracks: list[Track] = []
        self._next_id = 1

    def update(self, people: list[Observation], now: float, aspect: float) -> tuple[list[PersonState], list[Event]]:
        events: list[Event] = []
        pairs = []
        for t_index, track in enumerate(self.tracks):
            for o_index, obs in enumerate(people):
                overlap = track.box.iou(obs.box)
                c1, c2 = track.box.center, obs.box.center
                distance = ((c1.x - c2.x) * aspect) ** 2 + (c1.y - c2.y) ** 2
                if overlap >= 0.15 or distance < 0.2**2:
                    pairs.append((overlap, -distance, t_index, o_index))
        pairs.sort(reverse=True)
        matched_tracks: set[int] = set()
        matched_people: set[int] = set()
        for _overlap, _d, t_index, o_index in pairs:
            if t_index in matched_tracks or o_index in matched_people:
                continue
            matched_tracks.add(t_index)
            matched_people.add(o_index)
            events += self.tracks[t_index].update(people[o_index], now, aspect, self.sleep_after)

        for o_index, obs in enumerate(people):
            if o_index not in matched_people:
                track = Track(self._next_id, obs, now)
                self._next_id += 1
                track.update(obs, now, aspect, self.sleep_after)
                self.tracks.append(track)
                events.append(Event(now, track.id, "came into view", "people"))

        kept = []
        for track in self.tracks:
            if now - track.last_seen > self.forget_after:
                events.append(Event(now, track.id, "left", "people"))
            else:
                kept.append(track)
        self.tracks = kept
        states = [t.state for t in sorted(self.tracks, key=lambda t: t.id) if t.last_seen == now]
        return states, events

    def reset(self) -> None:
        self.tracks.clear()
        self._next_id = 1
