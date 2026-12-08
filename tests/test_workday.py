"""The one interface the window uses: people in, what everyone is doing (and today's totals) out."""

from __future__ import annotations

from datetime import datetime, timedelta

from camsense.core import Box, PersonState
from camsense.core.daylog import DayLog
from camsense.core.places import Place
from camsense.core.workday import WorkDay

NINE = datetime(2026, 12, 8, 9, 0)
LEFT, RIGHT = Box(0.05, 0.1, 0.35, 0.9), Box(0.6, 0.1, 0.9, 0.9)


class Clock:
    def __init__(self) -> None:
        self.now = NINE

    def __call__(self) -> datetime:
        return self.now


def run(day: WorkDay, clock: Clock, frames, step: float = 0.5):
    snap = None
    for i, people in enumerate(frames):
        clock.now = NINE + timedelta(seconds=i * step)
        snap = day.update(people, i * step)
    return snap


def test_solo_day_runs_end_to_end():
    clock = Clock()
    day = WorkDay("solo", [], DayLog(None, clock))
    working = PersonState(1, LEFT, alertness="awake", looking="camera")
    on_phone = PersonState(1, LEFT, alertness="awake", looking="down", phone="using")
    snap = run(day, clock, [[working]] * 120 + [[on_phone]] * 60)
    assert snap.mode == "solo"
    assert snap.activities == {"Worker": "phone"}
    assert snap.totals["Worker"]["working"] > 55
    assert snap.totals["Worker"]["phone"] > 25


def test_solo_picks_the_biggest_person():
    clock = Clock()
    day = WorkDay("solo", [], DayLog(None, clock))
    near = PersonState(1, Box(0.2, 0.0, 0.8, 1.0), alertness="awake", looking="camera")
    passer_by = PersonState(2, Box(0.0, 0.3, 0.1, 0.6), phone="using")
    assert run(day, clock, [[passer_by, near]] * 10).activities == {"Worker": "working"}


def test_team_with_two_places():
    clock = Clock()
    places = [Place("Desk 1", Box(0, 0, 0.5, 1), "worker"), Place("Desk 2", Box(0.5, 0, 1, 1), "worker")]
    day = WorkDay("team", places, DayLog(None, clock))
    snap = run(day, clock, [[PersonState(7, LEFT, motion=0.5)]] * 40)
    assert snap.activities == {"Desk 1": "busy", "Desk 2": "away"}
    assert snap.people_at == {7: "Desk 1"}


def test_team_without_places_numbers_people():
    clock = Clock()
    day = WorkDay("team", [], DayLog(None, clock))
    snap = run(day, clock, [[PersonState(3, LEFT), PersonState(4, RIGHT, phone="using")]] * 10)
    assert snap.activities == {"Person 3": "in_view", "Person 4": "phone"}


def test_new_places_take_effect():
    clock = Clock()
    day = WorkDay("team", [], DayLog(None, clock))
    run(day, clock, [[PersonState(3, LEFT)]] * 4)
    day.set_places([Place("Till", Box(0, 0, 0.5, 1), "worker")])
    snap = run(day, clock, [[PersonState(3, LEFT)]] * 10)
    assert set(snap.activities) == {"Till"}


def test_team_without_places_rides_over_missed_frames():
    clock = Clock()
    day = WorkDay("team", [], DayLog(None, clock))
    frames = [[] if i % 4 == 3 else [PersonState(3, LEFT, motion=0.5)] for i in range(600)]
    seen = []
    for i, people in enumerate(frames):
        clock.now = NINE + timedelta(seconds=i * 0.1)
        seen.append(set(day.update(people, i * 0.1).activities))
    assert all(s == {"Person 3"} for s in seen[1:])
    assert len(day.log.blocks()) == 1
