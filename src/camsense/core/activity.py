"""What a worker is doing right now, as one word, from the tracker's readings.

These are deliberately cautious. A far camera can't see typing or reading, so a worker sitting
still at their place is "at their place", never "idle": "idle" is only used for someone standing
still in a shared area for minutes, and never against a named worker.
"""

from __future__ import annotations

from .places import PlaceView
from .tracker import PersonState

SOLO = ("working", "phone", "asleep", "drowsy", "looking_away", "away")
TEAM = ("at_place", "busy", "phone", "with_others", "lying", "away")
SHARED = ("empty", "in_use", "idle")
NO_PLACES = ("in_view", "busy", "phone", "lying")

AWAY_AFTER_SOLO = 5.0  # seconds with nobody in front of the camera
LOOK_AWAY_AFTER = 5.0  # seconds with the face turned away from the screen
LOOK_BACK_AFTER = 1.0  # seconds looking back before the looking-away time starts over
AWAY_AFTER_TEAM = 10.0  # seconds with nobody in a worker's place
WITH_OTHERS_AFTER = 10.0  # seconds with someone else in or at the place
BUSY_MOTION = 0.15  # body heights per second (see PersonState.motion)
IDLE_MOTION = 0.05
IDLE_AFTER = 120.0  # seconds standing still in a shared area


def _since(start: float | None, now: float) -> float:
    return 0.0 if start is None else now - start


class SoloJudge:
    """One worker in front of a close camera."""

    def __init__(self) -> None:
        self._last_seen: float | None = None
        self._looking_away_since: float | None = None
        self._looking_back_since: float | None = None
        self._last = "away"

    def update(self, person: PersonState | None, now: float) -> str:
        if person is None:
            if self._last_seen is None or now - self._last_seen > AWAY_AFTER_SOLO:
                self._last = "away"
                self._looking_away_since = self._looking_back_since = None
            return self._last  # a moment out of view keeps the last reading
        self._last_seen = now
        if person.looking == "away":
            self._looking_back_since = None
            if self._looking_away_since is None:
                self._looking_away_since = now
        elif person.looking is not None:  # None: the face wasn't read this frame, so nothing changes
            if self._looking_back_since is None:
                self._looking_back_since = now
            if now - self._looking_back_since >= LOOK_BACK_AFTER:  # a glance back doesn't count
                self._looking_away_since = None
        self._last = self._judge(person, now)
        return self._last

    def _judge(self, person: PersonState, now: float) -> str:
        if person.alertness == "asleep":
            return "asleep"
        if person.phone != "none":
            return "phone"
        if person.alertness == "drowsy":
            return "drowsy"
        if _since(self._looking_away_since, now) > LOOK_AWAY_AFTER:
            return "looking_away"
        return "working"


def person_activity(person: PersonState) -> str:
    """Team mode with no places drawn: what a person in view is doing."""
    if person.phone != "none":
        return "phone"
    if person.posture == "lying":
        return "lying"
    if person.motion > BUSY_MOTION:
        return "busy"
    return "in_view"


class TeamJudge:
    """Each drawn place on a far camera. ``update`` once per frame with every place's view."""

    def __init__(self) -> None:
        self._empty_since: dict[str, float] = {}
        self._company_since: dict[str, float] = {}
        self._last: dict[str, str] = {}  # place name -> last activity, kept through short gaps
        self._still_since: dict[tuple[str, int], float] = {}

    def update(self, views: list[PlaceView], now: float) -> dict[str, str]:
        out = {}
        for view in views:
            name = view.place.name
            out[name] = self._shared(view, now) if view.place.kind == "shared" else self._worker(view, now)
        return out

    def _worker(self, view: PlaceView, now: float) -> str:
        name, person = view.place.name, view.worker
        if person is None:
            self._company_since.pop(name, None)
            start = self._empty_since.setdefault(name, now)
            if name not in self._last or now - start > AWAY_AFTER_TEAM:
                self._last[name] = "away"
            return self._last[name]
        self._empty_since.pop(name, None)
        self._last[name] = self._judge(view, person, now)
        return self._last[name]

    def _judge(self, view: PlaceView, person: PersonState, now: float) -> str:
        name = view.place.name
        if view.others:
            self._company_since.setdefault(name, now)
        else:
            self._company_since.pop(name, None)
        if person.phone != "none":
            return "phone"
        if person.posture == "lying":
            return "lying"
        if _since(self._company_since.get(name), now) > WITH_OTHERS_AFTER:
            return "with_others"
        if person.motion > BUSY_MOTION:
            return "busy"
        return "at_place"

    def _shared(self, view: PlaceView, now: float) -> str:
        name = view.place.name
        present = {p.id for p in view.others}
        for key in [k for k in self._still_since if k[0] == name and k[1] not in present]:
            del self._still_since[key]
        if not view.others:
            return "empty"
        idle = False
        for p in view.others:
            key = (name, p.id)
            if p.posture == "standing" and p.motion < IDLE_MOTION:
                idle |= now - self._still_since.setdefault(key, now) > IDLE_AFTER
            else:
                self._still_since.pop(key, None)
        return "idle" if idle else "in_use"
