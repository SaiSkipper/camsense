"""Places the user draws on the camera picture, and who is in each one.

In team mode a worker is known only by their place ("Desk 1", "Till"): nobody is recognised by
their face or followed around the room. A person counts as being in a place once their body centre
has stayed inside it for a couple of seconds, and stops counting only after a few seconds outside,
so someone leaning over the edge of their desk doesn't flicker in and out.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .tracker import PersonState
from .types import Box, Point

KINDS = ("worker", "shared")  # one named worker's place, or an area anyone may use
MAX_NAME = 40
MIN_SIDE = 0.02  # of the frame
MAX_FILE = 1024 * 1024
MAX_PLACES = 50  # per camera; far more than a camera can show, and keeps a damaged file from freezing the app
FORGET_CANDIDATE = 1.0  # seconds outside before a half-finished arrival starts over


@dataclass(frozen=True)
class Place:
    name: str
    box: Box
    kind: str  # "worker" or "shared"


def clean_name(name: str) -> str | None:
    """The name as it will be stored, or None if it can't be used."""
    name = " ".join(str(name).split())
    if not 1 <= len(name) <= MAX_NAME or not name.isprintable():
        return None
    return name


def _contains(box: Box, p: Point) -> bool:
    return box.x1 <= p.x <= box.x2 and box.y1 <= p.y <= box.y2


def _place_from(entry: object) -> Place | None:
    if not isinstance(entry, dict):
        return None
    name, kind, box = clean_name(entry.get("name", "")), entry.get("kind"), entry.get("box")
    if name is None or kind not in KINDS or not isinstance(box, list) or len(box) != 4:
        return None
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in box):
        return None
    b = Box(*box).clipped()
    if b.width < MIN_SIDE or b.height < MIN_SIDE:
        return None
    return Place(name, b, kind)


def _read_all(path: Path) -> tuple[dict, str | None]:
    if not path.exists():
        return {}, None
    try:
        if path.stat().st_size > MAX_FILE:
            return {}, "The places file is too big and was ignored."
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):  # RecursionError: absurdly nested JSON
        return {}, "The places file couldn't be read and was ignored."
    if not isinstance(data, dict):
        return {}, "The places file couldn't be read and was ignored."
    return data, None


def load_places(path: Path, camera: str) -> tuple[list[Place], str | None]:
    """The places drawn for one camera, and a message if anything had to be skipped."""
    data, problem = _read_all(path)
    entries = data.get(camera, [])
    if not isinstance(entries, list):
        return [], "The places for this camera couldn't be read and were ignored."
    places: list[Place] = []
    skipped = 0
    for entry in entries:
        if len(places) == MAX_PLACES:
            return places, problem or f"Only the first {MAX_PLACES} places for this camera were loaded."
        place = _place_from(entry)
        if place is None or any(p.name == place.name for p in places):
            skipped += 1
            continue
        places.append(place)
    if skipped and problem is None:
        problem = f"{skipped} place(s) in the places file were not valid and were skipped."
    return places, problem


def save_places(path: Path, camera: str, places: list[Place]) -> None:
    """Store one camera's places, keeping the other cameras' ones. Written to a temp file first."""
    data, problem = _read_all(path)
    if problem and path.exists():  # unreadable: keep it aside, so the other cameras' places can be rescued
        os.replace(path, path.with_name(path.name + ".bad"))
    data[camera] = [{"name": p.name, "kind": p.kind, "box": [p.box.x1, p.box.y1, p.box.x2, p.box.y2]} for p in places]
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".places-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise


@dataclass
class PlaceView:
    """One place right now: its worker (worker places only) and everyone else settled in it."""

    place: Place
    worker: PersonState | None = None
    others: list[PersonState] = field(default_factory=list)


@dataclass
class _Stay:
    state: PersonState
    last_inside: float
    arrived: float | None  # when they last came in; None while they're outside
    settled: bool = False


class Occupancy:
    """Who is in each place, steadied over a few seconds. ``update`` once per analysed frame."""

    def __init__(self, places: list[Place], enter_after: float = 2.0, leave_after: float = 5.0) -> None:
        self.places = list(places)
        self.enter_after = enter_after
        self.leave_after = leave_after
        self._stays: dict[str, dict[int, _Stay]] = {p.name: {} for p in self.places}

    def update(self, people: list[PersonState], now: float) -> list[PlaceView]:
        views = []
        for place in self.places:
            stays = self._stays.setdefault(place.name, {})
            for person in people:
                stay = stays.get(person.id)
                if _contains(place.box, person.box.center):
                    if stay is None:
                        stay = stays[person.id] = _Stay(person, now, now)
                    stay.state, stay.last_inside = person, now
                    if stay.arrived is None:
                        stay.arrived = now
                    if not stay.settled and now - stay.arrived >= self.enter_after:
                        stay.settled = True
                elif stay is not None and not stay.settled and now - stay.last_inside > FORGET_CANDIDATE:
                    stay.arrived = None
            for person_id in [i for i, s in stays.items() if now - s.last_inside > self.leave_after]:
                del stays[person_id]
            settled = sorted((s for s in stays.values() if s.settled), key=lambda s: s.arrived or 0.0)
            if place.kind == "worker" and settled:
                views.append(PlaceView(place, settled[0].state, [s.state for s in settled[1:]]))
            else:
                views.append(PlaceView(place, None, [s.state for s in settled]))
        return views

    def set_places(self, places: list[Place]) -> None:
        self.places = list(places)
        names = {p.name for p in self.places}
        self._stays = {name: stays for name, stays in self._stays.items() if name in names}
