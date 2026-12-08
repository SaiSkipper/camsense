"""The rules that name what a worker is doing."""

from __future__ import annotations

from camsense.core import Box, PersonState
from camsense.core.activity import SoloJudge, TeamJudge, person_activity
from camsense.core.places import Place, PlaceView

BOX = Box(0.1, 0.1, 0.4, 0.9)
DESK = Place("Desk 1", Box(0.0, 0.0, 0.5, 1.0), "worker")
LOUNGE = Place("Break area", Box(0.5, 0.0, 1.0, 1.0), "shared")


def worker(**kw) -> PersonState:
    kw.setdefault("alertness", "awake")
    kw.setdefault("looking", "camera")
    return PersonState(1, BOX, **kw)


def solo(states, start=0.0, step=0.5) -> str:
    judge = SoloJudge()
    label = ""
    for i, s in enumerate(states):
        label = judge.update(s, start + i * step)
    return label


def team(views_per_frame, step=0.5) -> dict[str, str]:
    judge = TeamJudge()
    out: dict[str, str] = {}
    for i, views in enumerate(views_per_frame):
        out = judge.update(views, i * step)
    return out


# ------------------------------------------------------------------ one worker
def test_awake_at_the_screen_is_working():
    assert solo([worker()] * 4) == "working"


def test_looking_down_at_the_desk_is_working():
    assert solo([worker(looking="down")] * 4) == "working"


def test_phone_beats_working():
    assert solo([worker(phone="using")] * 4) == "phone"


def test_asleep_beats_phone():
    assert solo([worker(alertness="asleep", phone="holding")] * 4) == "asleep"


def test_drowsy():
    assert solo([worker(alertness="drowsy")] * 4) == "drowsy"


def test_looking_away_needs_five_seconds():
    assert solo([worker(looking="away")] * 8) == "working"  # 3.5 s
    assert solo([worker(looking="away")] * 12) == "looking_away"  # 5.5 s


def test_away_after_five_seconds_without_anyone():
    assert solo([worker()] * 2 + [None] * 8) == "working"  # gone 4 s
    assert solo([worker()] * 2 + [None] * 12) == "away"  # gone 6 s


def test_nobody_from_the_start_is_away():
    assert solo([None] * 12) == "away"


# ------------------------------------------------------------------ team
def test_still_worker_is_at_place_not_idle():
    frames = [[PlaceView(DESK, PersonState(1, BOX, motion=0.0))]] * 3600  # 30 minutes, not moving
    assert team(frames)["Desk 1"] == "at_place"


def test_moving_worker_is_busy():
    assert team([[PlaceView(DESK, PersonState(1, BOX, motion=0.3))]] * 4)["Desk 1"] == "busy"


def test_phone_beats_busy():
    assert team([[PlaceView(DESK, PersonState(1, BOX, motion=0.3, phone="using"))]] * 4)["Desk 1"] == "phone"


def test_lying_beats_with_others():
    view = PlaceView(DESK, PersonState(1, BOX, posture="lying"), [PersonState(2, BOX)])
    assert team([[view]] * 40)["Desk 1"] == "lying"


def test_with_others_needs_ten_seconds():
    view = PlaceView(DESK, PersonState(1, BOX), [PersonState(2, BOX)])
    assert team([[view]] * 15)["Desk 1"] == "at_place"  # 7 s
    assert team([[view]] * 25)["Desk 1"] == "with_others"  # 12 s


def test_away_after_ten_seconds():
    here, gone = [PlaceView(DESK, PersonState(1, BOX))], [PlaceView(DESK)]
    assert team([here] * 2 + [gone] * 16)["Desk 1"] == "at_place"  # gone 8 s
    assert team([here] * 2 + [gone] * 24)["Desk 1"] == "away"  # gone 12 s


def test_empty_place_from_the_start_is_away():
    assert team([[PlaceView(DESK)]] * 30)["Desk 1"] == "away"


def test_shared_area_states():
    assert team([[PlaceView(LOUNGE)]] * 4)["Break area"] == "empty"
    busy = PlaceView(LOUNGE, None, [PersonState(1, BOX, motion=0.3, posture="standing")])
    assert team([[busy]] * 4)["Break area"] == "in_use"


def test_idle_only_in_shared_areas():
    still = PersonState(1, BOX, motion=0.0, posture="standing")
    assert team([[PlaceView(LOUNGE, None, [still])]] * 250)["Break area"] == "idle"  # 125 s
    assert team([[PlaceView(LOUNGE, None, [still])]] * 200)["Break area"] == "in_use"  # 100 s
    assert team([[PlaceView(DESK, still)]] * 250)["Desk 1"] == "at_place"


def test_sitting_still_in_a_shared_area_is_not_idle():
    resting = PersonState(1, BOX, motion=0.0, posture="sitting")
    assert team([[PlaceView(LOUNGE, None, [resting])]] * 300)["Break area"] == "in_use"


def test_person_without_places():
    assert person_activity(PersonState(1, BOX, phone="call", motion=0.5)) == "phone"
    assert person_activity(PersonState(1, BOX, posture="lying", motion=0.5)) == "lying"
    assert person_activity(PersonState(1, BOX, motion=0.5)) == "busy"
    assert person_activity(PersonState(1, BOX)) == "in_view"


def test_looking_away_carries_over_a_lost_face():
    assert solo([worker(looking="away")] * 6 + [worker(looking=None)] * 8) == "looking_away"


def test_looking_away_carries_over_a_missed_frame():
    assert solo([worker(looking="away")] * 6 + [None] * 2 + [worker(looking="away")] * 5) == "looking_away"


def test_a_glance_back_does_not_reset_looking_away():
    assert solo([worker(looking="away")] * 8 + [worker()] + [worker(looking="away")] * 4) == "looking_away"


def test_looking_back_for_a_while_resets_looking_away():
    assert solo([worker(looking="away")] * 8 + [worker()] * 4 + [worker(looking="away")] * 4) == "working"
