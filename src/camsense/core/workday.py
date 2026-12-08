"""The working day, frame by frame: the one thing the window talks to.

Give it the tracker's people each frame; it works out who belongs where, names what each worker
or place is doing, keeps the day's blocks, and hands back a ``WorkSnapshot`` to draw.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .activity import SoloJudge, TeamJudge, person_activity
from .daylog import Block, DayLog
from .places import Occupancy, Place
from .tracker import PersonState

MODES = ("solo", "team")
SOLO_SUBJECT = "Worker"
KEEP_MISSING = 1.5  # seconds a person missed by the detector stays listed (as the tracker keeps them)


@dataclass
class WorkSnapshot:
    mode: str  # "solo" or "team"
    activities: dict[str, str]  # subject (place name, "Worker", "Person 3") -> activity
    totals: dict[str, dict[str, float]]  # subject -> activity -> seconds today
    blocks: list[Block]  # today's, for the timelines
    people_at: dict[int, str] = field(default_factory=dict)  # tracker id -> place name, for the overlay


class WorkDay:
    def __init__(self, mode: str, places: list[Place], log: DayLog) -> None:
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode
        self.log = log
        self._solo = SoloJudge()
        self._team = TeamJudge()
        self._occupancy = Occupancy(places)
        self._recent: dict[str, tuple[str, float]] = {}  # no places: subject -> (activity, last seen)

    @property
    def places(self) -> list[Place]:
        return self._occupancy.places

    def set_places(self, places: list[Place]) -> None:
        self._occupancy.set_places(places)

    def update(self, people: list[PersonState], now: float) -> WorkSnapshot:
        people_at: dict[int, str] = {}
        if self.mode == "solo":
            worker = max(people, key=lambda p: p.box.area, default=None)
            activities = {SOLO_SUBJECT: self._solo.update(worker, now)}
        elif self.places:
            views = self._occupancy.update(people, now)
            activities = self._team.update(views, now)
            for view in views:
                for person in ([view.worker] if view.worker else []) + view.others:
                    people_at.setdefault(person.id, view.place.name)
        else:
            for p in people:
                self._recent[f"Person {p.id}"] = (person_activity(p), now)
            self._recent = {s: v for s, v in self._recent.items() if now - v[1] <= KEEP_MISSING}
            activities = {s: activity for s, (activity, _seen) in self._recent.items()}
        self.log.update(activities)
        return WorkSnapshot(self.mode, activities, self.log.totals(), self.log.blocks(), people_at)

    def close(self) -> None:
        self.log.close()
