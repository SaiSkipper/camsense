"""The rules, with made-up body and face points, so they run without a camera or models."""

import hashlib
import io
from datetime import datetime

import pytest

from camsense.core import Box, FaceObs, FrameObs, Observation, PhoneObs, Point, PoseObs, Tracker, combine, save_events, signals
from camsense.core import models as model_files
from camsense.core.people import at_ear

ASPECT = 16 / 9


# ------------------------------------------------------------------ builders
def pose(**points) -> PoseObs:
    """A body with only the named landmarks visible, e.g. pose(l_shoulder=(0.45, 0.3))."""
    names = {
        "nose": 0, "l_shoulder": 11, "r_shoulder": 12, "l_wrist": 15, "r_wrist": 16, "l_index": 19,
        "l_hip": 23, "r_hip": 24, "l_knee": 25, "r_knee": 26, "l_ankle": 27, "r_ankle": 28,
    }
    landmarks = [Point(0.5, 0.5, 0.0) for _ in range(33)]
    for name, (x, y) in points.items():
        landmarks[names[name]] = Point(x, y, 0.95)
    return PoseObs(landmarks, Box.around(landmarks, 0.5) or Box(0, 0, 1, 1))


UPPER = {"nose": (0.5, 0.2), "l_shoulder": (0.45, 0.3), "r_shoulder": (0.55, 0.3)}
STANDING = pose(**UPPER, l_hip=(0.47, 0.55), r_hip=(0.53, 0.55), l_knee=(0.47, 0.75), r_knee=(0.53, 0.75),
                l_ankle=(0.47, 0.95), r_ankle=(0.53, 0.95))
SITTING = pose(**UPPER, l_hip=(0.47, 0.55), r_hip=(0.53, 0.55), l_knee=(0.62, 0.57), r_knee=(0.66, 0.57),
               l_ankle=(0.62, 0.8), r_ankle=(0.66, 0.8))
LYING = pose(l_shoulder=(0.2, 0.7), r_shoulder=(0.22, 0.75), l_hip=(0.5, 0.72), r_hip=(0.52, 0.76))
DESK = pose(**UPPER)  # a webcam view: head and shoulders only


FACE_BOX = Box(0.44, 0.12, 0.56, 0.3)
BODY_BOX = Box(0.4, 0.1, 0.6, 0.6)


def face(box=FACE_BOX, nose_down=0.55, nose_side=0.5, **shapes) -> FaceObs:
    landmarks = [Point(box.center.x, box.center.y) for _ in range(478)]
    landmarks[signals.FOREHEAD] = Point(box.center.x, box.y1)
    landmarks[signals.CHIN] = Point(box.center.x, box.y2)
    landmarks[signals.FACE_RIGHT] = Point(box.x1, box.center.y)
    landmarks[signals.FACE_LEFT] = Point(box.x2, box.center.y)
    landmarks[signals.NOSE_TIP] = Point(box.x1 + nose_side * box.width, box.y1 + nose_down * box.height)
    return FaceObs(box, landmarks, dict(shapes))


# ------------------------------------------------------------------ body
def test_posture():
    assert signals.posture(STANDING, ASPECT) == "standing"
    assert signals.posture(SITTING, ASPECT) == "sitting"
    assert signals.posture(LYING, ASPECT) == "lying"
    assert signals.posture(DESK, ASPECT) is None  # can't tell without hips and knees


def test_sitting_facing_the_camera():
    # Thighs point at the lens, so they look short and the legs look straight.
    facing = pose(**UPPER, l_hip=(0.47, 0.55), r_hip=(0.53, 0.55), l_knee=(0.47, 0.67), r_knee=(0.53, 0.67),
                  l_ankle=(0.47, 0.9), r_ankle=(0.53, 0.9))
    assert signals.posture(facing, ASPECT) == "sitting"


def test_hand_raised():
    assert not signals.hand_raised(STANDING)
    assert signals.hand_raised(pose(**UPPER, l_wrist=(0.42, 0.1)))


# ------------------------------------------------------------------ face
def test_eyes_and_looking():
    assert signals.eye_closure(face(eyeBlinkLeft=0.9, eyeBlinkRight=0.7)) == pytest.approx(0.8)
    assert signals.look(face(nose_side=0.9)).side > 0.3
    assert signals.yawning(face(jawOpen=0.8))


# ------------------------------------------------------------------ people
def test_body_and_face_are_one_person_and_the_phone_is_in_hand():
    body = pose(**UPPER, l_wrist=(0.42, 0.6), l_index=(0.41, 0.62))
    phone_in_hand = PhoneObs(Box(0.38, 0.55, 0.43, 0.65), 0.8)
    phone_on_table = PhoneObs(Box(0.9, 0.9, 0.95, 0.95), 0.9)
    people = combine(FrameObs([face()], [body], [phone_on_table, phone_in_hand], ASPECT))
    assert len(people) == 1
    assert people[0].face is not None and people[0].pose is not None
    assert people[0].phone is phone_in_hand


def test_face_without_a_body_and_a_phone_at_the_ear():
    f = face(Box(0.4, 0.3, 0.5, 0.5))
    phone = PhoneObs(Box(0.5, 0.32, 0.54, 0.45), 0.7)
    assert at_ear(phone.box, f.box)
    people = combine(FrameObs([f], [], [phone], ASPECT))
    assert people[0].phone is phone and people[0].phone_at_ear


# ------------------------------------------------------------------ tracking over time
def run(tracker, frames, start=0.0, fps=10):
    """Feed one observation list per frame; returns the last states and all events."""
    events = []
    states = []
    for i, people in enumerate(frames):
        states, new = tracker.update(people, start + i / fps, ASPECT)
        events += new
    return states, events


def person(f=None, p=None, phone=None, at_ear_=False, box=BODY_BOX) -> Observation:
    return Observation(box, face=f, pose=p, phone=phone, phone_at_ear=at_ear_)


def test_people_keep_their_numbers_and_leaving_is_logged():
    tracker = Tracker(forget_after=1.0)
    a, b = Box(0.05, 0.1, 0.3, 0.8), Box(0.65, 0.1, 0.9, 0.8)
    states, events = run(tracker, [[person(box=a), person(box=b)]] * 5)
    assert [s.id for s in states] == [1, 2]
    states, more = run(tracker, [[person(box=a)]] * 15, start=0.5)
    assert [s.id for s in states] == [1]
    assert any(e.person == 2 and e.text == "left" for e in more)


def test_falling_asleep_and_waking_up():
    tracker = Tracker(sleep_after=3.0)
    shut = [[person(face(eyeBlinkLeft=0.9, eyeBlinkRight=0.9))]] * 40  # 4 seconds
    states, events = run(tracker, shut)
    assert states[0].alertness == "asleep"
    assert [e.text for e in events if e.kind == "sleep"] == ["fell asleep"]
    states, events = run(tracker, [[person(face())]] * 3, start=4.0)
    assert states[0].alertness == "awake"
    assert "woke up" in [e.text for e in events]


def test_a_blink_is_not_sleep():
    frames = [[person(face(eyeBlinkLeft=0.9, eyeBlinkRight=0.9))]] * 2 + [[person(face())]] * 10
    states, events = run(Tracker(), frames)
    assert states[0].alertness == "awake"
    assert not [e for e in events if e.kind == "sleep"]


def test_phone_states():
    hand = PhoneObs(Box(0.45, 0.5, 0.5, 0.6), 0.8)
    tracker = Tracker()
    states, events = run(tracker, [[person(face(), phone=hand)]] * 4)
    assert states[0].phone == "holding"
    assert "picked up a phone" in [e.text for e in events]
    # A missed frame or two doesn't drop it...
    states, _ = run(tracker, [[person(face())]] * 5, start=0.4)
    assert states[0].phone == "holding"
    # ...but two seconds without it does.
    states, events = run(tracker, [[person(face())]] * 20, start=0.9)
    assert states[0].phone == "none"
    assert "put the phone down" in [e.text for e in events]


def test_on_a_call_and_using_the_phone():
    phone = PhoneObs(Box(0.56, 0.15, 0.6, 0.28), 0.8)
    states, _ = run(Tracker(), [[person(face(), phone=phone, at_ear_=True)]] * 4)
    assert states[0].phone == "call"
    tracker = Tracker()
    run(tracker, [[person(face())]] * 10)  # learns how they hold their head
    states, _ = run(tracker, [[person(face(nose_down=0.75), phone=PhoneObs(Box(0.45, 0.4, 0.5, 0.5), 0.8))]] * 4,
                    start=1.0)
    assert states[0].phone == "using"


def test_reading_a_phone_with_lowered_eyelids_is_not_sleep():
    phone = PhoneObs(Box(0.45, 0.4, 0.5, 0.5), 0.8)
    frames = [[person(face(nose_down=0.75, eyeBlinkLeft=0.65, eyeBlinkRight=0.65), phone=phone)]] * 50
    tracker = Tracker()
    run(tracker, [[person(face())]] * 10)
    states, _ = run(tracker, frames, start=1.0)
    assert states[0].alertness != "asleep"


def test_posture_changes_are_logged():
    tracker = Tracker()
    run(tracker, [[person(p=STANDING)]] * 10)
    states, events = run(tracker, [[person(p=SITTING)]] * 10, start=1.0)
    assert states[0].posture == "sitting"
    assert "sat down" in [e.text for e in events]


# ------------------------------------------------------------------ model files and the log
def test_model_download_checks_the_fingerprint(tmp_path, monkeypatch):
    data = b"model bytes"
    good = model_files.Model("m.task", "https://example.invalid/m.task", hashlib.sha256(data).hexdigest(), len(data), "x")
    monkeypatch.setattr(model_files, "MODELS", (good,))
    model_files.download(tmp_path, opener=lambda url, timeout: io.BytesIO(data))
    assert model_files.missing(tmp_path) == []

    bad = model_files.Model("n.task", "https://example.invalid/n.task", "0" * 64, len(data), "x")
    monkeypatch.setattr(model_files, "MODELS", (bad,))
    with pytest.raises(model_files.ModelError, match="fingerprint"):
        model_files.download(tmp_path, opener=lambda url, timeout: io.BytesIO(data))
    assert not (tmp_path / "n.task").exists() and not (tmp_path / "n.task.part").exists()

    too_big = model_files.Model("o.task", "https://example.invalid/o.task", "0" * 64, 3, "x")
    monkeypatch.setattr(model_files, "MODELS", (too_big,))
    with pytest.raises(model_files.ModelError, match="bigger"):
        model_files.download(tmp_path, opener=lambda url, timeout: io.BytesIO(data))

    insecure = model_files.Model("p.task", "http://example.invalid/p.task", "0" * 64, 3, "x")
    monkeypatch.setattr(model_files, "MODELS", (insecure,))
    with pytest.raises(model_files.ModelError, match="insecure"):
        model_files.download(tmp_path, opener=lambda url, timeout: io.BytesIO(data))


def test_event_log_csv(tmp_path):
    from camsense.core import Event

    path = save_events([(datetime(2026, 1, 2, 3, 5, 10), Event(65.0, 1, "picked up a phone", "phone"))], tmp_path / "log.csv")
    text = path.read_text(encoding="utf-8-sig")
    assert "2026-01-02 03:05:10,1:05,Person 1,picked up a phone,phone" in text


def test_no_mood_anywhere():
    # Reading workers' emotions is banned at work in the EU (AI Act, Art. 5(1)(f)): none of it may remain.
    import dataclasses
    import re
    from pathlib import Path

    from camsense.core import PersonState

    assert "emotion" not in {f.name for f in dataclasses.fields(PersonState)}
    src = Path(__file__).resolve().parents[1] / "src" / "camsense"
    hits = [f"{p.name}:{i}" for p in src.rglob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"emotion|mood|happy", line, re.IGNORECASE)]
    assert hits == []


def test_still_body_has_no_motion():
    states, _ = run(Tracker(), [[person(p=STANDING)]] * 30)
    assert states[0].motion < 0.02


def test_moving_arms_show_motion():
    legs = {"l_hip": (0.47, 0.55), "r_hip": (0.53, 0.55), "l_ankle": (0.47, 0.95), "r_ankle": (0.53, 0.95)}
    frames = []
    for i in range(30):
        y = 0.45 + (0.03 if i % 2 else 0.0)  # both wrists going up and down 3% of the frame every 0.1 s
        frames.append([person(p=pose(**UPPER, **legs, l_wrist=(0.4, y), r_wrist=(0.6, y)))])
    states, _ = run(Tracker(), frames)
    assert states[0].motion > 0.15
