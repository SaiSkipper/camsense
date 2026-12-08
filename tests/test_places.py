"""Places drawn on the camera picture, their file, and who occupies them."""

from __future__ import annotations

from pathlib import Path

from camsense.core import Box, PersonState
from camsense.core.places import Occupancy, Place, load_places, save_places

DESK = Place("Desk 1", Box(0.0, 0.0, 0.5, 1.0), "worker")
LOUNGE = Place("Break area", Box(0.5, 0.0, 1.0, 1.0), "shared")
INSIDE = Box(0.1, 0.2, 0.3, 0.9)  # centre (0.2, 0.55): in Desk 1
OUTSIDE = Box(0.6, 0.2, 0.8, 0.9)  # centre in the break area


def at(person_id: int, box: Box) -> PersonState:
    return PersonState(person_id, box)


def run(occupancy: Occupancy, frames, start: float = 0.0, step: float = 0.1):
    views = []
    for i, people in enumerate(frames):
        views = occupancy.update(people, start + i * step)
    return {v.place.name: v for v in views}


def test_places_round_trip_per_camera(tmp_path: Path):
    path = tmp_path / "places.json"
    save_places(path, "cam-a", [DESK, LOUNGE])
    assert load_places(path, "cam-a") == ([DESK, LOUNGE], None)
    assert load_places(path, "cam-b") == ([], None)
    save_places(path, "cam-b", [LOUNGE])
    assert load_places(path, "cam-a")[0] == [DESK, LOUNGE]  # saving one camera keeps the others


def test_bad_places_file_is_skipped(tmp_path: Path):
    path = tmp_path / "places.json"
    path.write_bytes(b"\x00\xff not json")
    places, problem = load_places(path, "cam-a")
    assert places == [] and problem
    path.write_bytes(b" " * (2 * 1024 * 1024))
    places, problem = load_places(path, "cam-a")
    assert places == [] and problem


def test_bad_entries_are_dropped_good_ones_kept(tmp_path: Path):
    path = tmp_path / "places.json"
    path.write_text('{"cam-a": [{"name": "Desk 1", "kind": "worker", "box": [0, 0, 0.5, 1]},'
                    ' {"name": "", "kind": "worker", "box": [0, 0, 1, 1]},'
                    ' {"name": "Tiny", "kind": "worker", "box": [0.1, 0.1, 0.105, 0.2]},'
                    ' {"name": "Odd", "kind": "boss", "box": [0, 0, 1, 1]},'
                    ' {"name": "Desk 1", "kind": "shared", "box": [0, 0, 1, 1]}]}', encoding="utf-8")
    places, problem = load_places(path, "cam-a")
    assert places == [DESK] and problem


def test_worker_needs_two_seconds_inside():
    occupancy = Occupancy([DESK])
    views = run(occupancy, [[at(1, INSIDE)]] * 16)  # 0 .. 1.5 s
    assert views["Desk 1"].worker is None
    views = run(occupancy, [[at(1, INSIDE)]] * 11, start=1.6)  # .. 2.6 s
    assert views["Desk 1"].worker.id == 1


def test_edge_flicker_keeps_the_worker():
    occupancy = Occupancy([DESK])
    run(occupancy, [[at(1, INSIDE)]] * 30)
    frames = [[at(1, INSIDE if (i // 5) % 2 else OUTSIDE)] for i in range(200)]  # in/out every 0.5 s for 20 s
    views = run(occupancy, frames, start=3.0)
    assert views["Desk 1"].worker is not None and views["Desk 1"].worker.id == 1


def test_worker_leaves_after_five_seconds_outside():
    occupancy = Occupancy([DESK])
    run(occupancy, [[at(1, INSIDE)]] * 30)
    views = run(occupancy, [[at(1, OUTSIDE)]] * 60, start=3.0)
    assert views["Desk 1"].worker is None


def test_first_in_is_the_worker():
    occupancy = Occupancy([DESK])
    frames = [[at(1, INSIDE)] + ([at(2, Box(0.15, 0.2, 0.35, 0.9))] if i >= 10 else []) for i in range(50)]
    views = run(occupancy, frames)
    assert views["Desk 1"].worker.id == 1
    assert [p.id for p in views["Desk 1"].others] == [2]


def test_shared_area_has_no_worker():
    occupancy = Occupancy([LOUNGE])
    views = run(occupancy, [[at(1, OUTSIDE), at(2, OUTSIDE)]] * 30)
    assert views["Break area"].worker is None
    assert sorted(p.id for p in views["Break area"].others) == [1, 2]


def test_deeply_nested_places_file_is_ignored(tmp_path: Path):
    path = tmp_path / "places.json"
    path.write_text("[" * 200_000, encoding="utf-8")
    places, problem = load_places(path, "camera:aa")
    assert places == [] and problem


def test_non_finite_numbers_are_skipped(tmp_path: Path):
    path = tmp_path / "places.json"
    path.write_text('{"camera:aa": [{"name": "Desk", "kind": "worker", "box": [0.1, NaN, 0.5, Infinity]}]}',
                    encoding="utf-8")
    places, problem = load_places(path, "camera:aa")
    assert places == [] and problem


def test_too_many_places_are_cut(tmp_path: Path):
    import json

    from camsense.core.places import MAX_PLACES

    entries = [{"name": f"Desk {i}", "kind": "worker", "box": [0.1, 0.1, 0.5, 0.5]} for i in range(MAX_PLACES + 10)]
    path = tmp_path / "places.json"
    path.write_text(json.dumps({"camera:aa": entries}), encoding="utf-8")
    places, problem = load_places(path, "camera:aa")
    assert len(places) == MAX_PLACES and problem


def test_unreadable_file_is_kept_aside_before_saving(tmp_path: Path):
    path = tmp_path / "places.json"
    path.write_text("{not json", encoding="utf-8")
    save_places(path, "camera:aa", [Place("Till", Box(0.1, 0.1, 0.4, 0.9), "worker")])
    assert (tmp_path / "places.json.bad").read_text(encoding="utf-8") == "{not json"
    assert load_places(path, "camera:aa")[0][0].name == "Till"
