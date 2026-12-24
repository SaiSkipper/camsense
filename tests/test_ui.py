"""The window and the background worker, run without a screen (offscreen Qt)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from camsense.core import Box, Event
from camsense.ui import theme
from camsense.ui.main_window import MainWindow
from camsense.ui.worker import AnalysisWorker, make_worker, to_rgb_array


@pytest.fixture(scope="module")
def app():
    # The first import of MediaPipe can take longer than a test's wait on a cold CI machine.
    # Do it here, untimed, so the worker thread's import later is instant.
    import mediapipe  # noqa: F401
    from mediapipe.tasks.python import vision  # noqa: F401

    instance = QApplication.instance() or QApplication([])
    instance.setStyleSheet(theme.STYLE_SHEET)
    return instance


def wait_for(condition, timeout_ms: int = 20000) -> bool:
    loop = QEventLoop()
    timer = QTimer()
    timer.timeout.connect(lambda: condition() and loop.quit())
    timer.start(50)
    QTimer.singleShot(timeout_ms, loop.quit)
    loop.exec()
    timer.stop()
    return bool(condition())


def test_software_decoding_is_forced():
    import camsense.ui.source  # noqa: F401 - importing sets the variable

    assert os.environ.get("QT_FFMPEG_DECODING_HW_DEVICE_TYPES") is not None


def test_to_rgb_array_handles_padded_rows(app):
    image = QImage(33, 7, QImage.Format.Format_RGB32)  # odd width: rows are padded in memory
    image.fill(QColor(10, 20, 30))
    array = to_rgb_array(image)
    assert array.shape == (7, 33, 3)
    assert tuple(array[3, 32]) == (10, 20, 30)


def test_worker_waits_to_load_until_its_signals_are_connected(app, tmp_path: Path):
    # Without models the load fails at once. If the thread started on its own, that failure could
    # come before the window connects to it, and the window would say "Loading the models…" forever.
    worker, thread = make_worker(tmp_path, None)
    assert not thread.isRunning()
    messages = []
    worker.failed.connect(messages.append)
    thread.start()
    try:
        assert wait_for(lambda: bool(messages))
        assert "models" in messages[0]
    finally:
        thread.quit()
        thread.wait()


def test_worker_without_models_reports_and_keeps_answering(app, tmp_path: Path):
    worker = AnalysisWorker(tmp_path)  # empty folder: no models
    messages, results = [], []
    worker.failed.connect(messages.append)
    worker.result.connect(lambda *args: results.append(args))
    worker.load()
    assert messages and "models" in messages[0]
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("gray"))
    worker.process(image, 0.0)
    assert len(results) == 1 and results[0][1] == []


def snapshot(mode: str, activities: dict[str, str]):
    from datetime import datetime, timedelta

    from camsense.core.daylog import Block
    from camsense.core.workday import WorkSnapshot

    nine = datetime(2026, 12, 8, 9, 0)
    blocks = [Block(s, a, nine, nine + timedelta(minutes=5)) for s, a in activities.items()]
    totals = {s: {a: 300.0} for s, a in activities.items()}
    return WorkSnapshot(mode, activities, totals, blocks)


def test_window_shows_workers_and_events(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert wait_for(lambda: "Couldn't start" in window.video.message)
    window._show_snapshot(snapshot("solo", {"Worker": "phone"}), people=2)
    assert list(window.cards) == ["Worker"] and window.count_chip.text() == "2 in view"
    assert "On the phone" in window.cards["Worker"].activity.text()
    window._add_event(Event(12.0, 1, "picked up a phone", "phone"))
    assert window.log.count() == 1 and "picked up a phone" in window.log.item(0).text()
    window.close()


def test_mode_switch_changes_cards(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._show_snapshot(snapshot("solo", {"Worker": "working"}), people=1)
    window._set_mode("team")
    assert window.cards == {}
    window._show_snapshot(snapshot("team", {"Desk 1": "busy", "Desk 2": "away"}), people=1)
    assert list(window.cards) == ["Desk 1", "Desk 2"]
    window._show_snapshot(snapshot("team", {"Desk 2": "away"}), people=0)
    assert list(window.cards) == ["Desk 2"]
    window.close()


def test_team_mode_blurs_faces_by_default(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert not window.toggles["blur_faces"].isChecked()
    window._set_mode("team")
    assert window.toggles["blur_faces"].isChecked()
    window.close()


def test_the_monitoring_notice_is_shown(app, tmp_path: Path):
    from camsense.core.report import NOTICE

    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert NOTICE in window.notice.text()
    window.close()


def test_mirror_applies_to_the_camera_only(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert window.toggles["mirror"].isChecked()
    window._begin(camera=False)
    assert window.video.mirror is False
    window._begin(camera=True)
    assert window.video.mirror is True
    window.toggles["mirror"].setChecked(False)
    assert window.video.mirror is False
    window._stop()
    window.close()


class FakeAnalyzer:
    def __init__(self):
        self.seen = []

    def analyze(self, rgb, timestamp_ms):
        from camsense.core import FrameObs

        self.seen.append(timestamp_ms)
        return FrameObs()

    def close(self):
        pass


def gray():
    image = QImage(64, 48, QImage.Format.Format_RGB32)
    image.fill(QColor("gray"))
    return image


def test_worker_uses_the_time_it_is_given(app, tmp_path: Path):
    worker = AnalysisWorker(tmp_path)
    worker._analyzer = FakeAnalyzer()
    worker.process(gray(), 12.5)
    assert worker._analyzer.seen == [12500]


def test_stopping_a_source_ends_its_blocks(app, tmp_path: Path):
    worker = AnalysisWorker(tmp_path, tmp_path / "days")
    worker._analyzer = FakeAnalyzer()
    for t in (0.0, 0.5, 1.0):
        worker.process(gray(), t)
    assert worker.workday.log._open  # "Worker" is away, and that block is running
    worker.end_source()
    assert not worker.workday.log._open


def test_window_tells_the_worker_when_it_stops(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    stops = []
    window.source_stopped.connect(lambda: stops.append(1))
    window._begin(camera=False)
    window._stop()
    assert stops == [1]
    window.close()


def test_window_keeps_its_data_apart_from_the_models(app, tmp_path: Path, monkeypatch):
    import camsense.ui.main_window as main_window

    monkeypatch.setattr(main_window, "data_dir", lambda: tmp_path / "appdata")
    window = MainWindow(folder=tmp_path / "models")
    assert window.data == tmp_path / "appdata"
    window.close()


def test_worker_survives_a_days_folder_it_cannot_make(app, tmp_path: Path):
    blocked = tmp_path / "days"
    blocked.write_text("a file where the folder should be", encoding="utf-8")
    worker = AnalysisWorker(tmp_path, blocked)
    assert worker.workday.log.folder is None and worker.workday.log.problem


def test_delete_today_deletes_the_file_after_a_video(app, tmp_path: Path):
    from datetime import date

    days = tmp_path / "days"
    worker = AnalysisWorker(tmp_path, days)
    day_file = days / f"{date.today().isoformat()}.jsonl"
    day_file.write_text("", encoding="utf-8")
    worker.begin_source(True)  # a video: its day is kept in memory only
    answers = []
    worker.today_deleted.connect(answers.append)
    worker.delete_today()
    assert not day_file.exists()
    assert answers == [""]


def test_a_new_source_drops_the_last_frame_of_the_old_one(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._latest = (gray(), 4.0)
    window._begin(camera=False)
    assert window._latest is None
    window._stop()
    window.close()


def test_drawn_box_is_in_frame_coordinates(app):
    from PySide6.QtCore import QPointF

    from camsense.ui.video import VideoView

    view = VideoView()
    view.resize(1000, 500)
    view.mirror = False
    view.show_frame(QImage(1600, 900, QImage.Format.Format_RGB32), [])  # 16:9 in 2:1: bars left and right
    left = (1000 - 500 * 16 / 9) / 2
    box = view.frame_box(QPointF(left, 0), QPointF(1000 - left, 500))
    assert (box.x1, box.y1, box.x2, box.y2) == pytest.approx((0, 0, 1, 1), abs=0.01)
    box = view.frame_box(QPointF(500, 375), QPointF(0, 125))  # dragged backwards, past the edge
    assert (box.x1, box.y1, box.x2, box.y2) == pytest.approx((0, 0.25, 0.5, 0.75), abs=0.01)
    view.mirror = True
    box = view.frame_box(QPointF(left, 0), QPointF(500, 500))  # the left half on screen is the right half of the frame
    assert (box.x1, box.x2) == pytest.approx((0.5, 1.0), abs=0.01)


def test_places_saved_per_camera(app, tmp_path: Path):
    from camsense.core.places import Place, load_places

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._use_camera_key("camera:aa")
    window._add_place(Place("Till", Box(0.1, 0.1, 0.4, 0.9), "worker"))
    assert load_places(tmp_path / "places.json", "camera:aa")[0][0].name == "Till"
    assert [p.name for p in window.places] == ["Till"]
    window._use_camera_key("file:clip.mp4")
    assert window.places == []
    window._use_camera_key("camera:aa")
    assert [p.name for p in window.places] == ["Till"]
    window._delete_place("Till")
    assert load_places(tmp_path / "places.json", "camera:aa")[0] == []
    window.close()


def test_place_dialog_refuses_bad_and_taken_names(app):
    from camsense.ui.place_dialog import PlaceDialog

    dialog = PlaceDialog(None, Box(0, 0, 0.5, 0.5), {"Till"})
    for name, ok in (("", False), ("   ", False), ("Till", False), ("Desk 2", True), ("x" * 41, False)):
        dialog.name.setText(name)
        assert dialog.ok_button.isEnabled() is ok, name
    dialog.name.setText("  Desk   2 ")
    dialog.shared.setChecked(True)
    place = dialog.place()
    assert (place.name, place.kind) == ("Desk 2", "shared")


def test_save_report_writes_both_files(app, tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._last_snapshot = snapshot("team", {"Desk 1": "busy"})
    target = tmp_path / "out" / "today.html"
    target.parent.mkdir()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    window._save_report()
    assert target.exists() and target.with_suffix(".csv").exists()
    assert "Desk 1" in target.read_text(encoding="utf-8")
    window.close()


def test_delete_today_asks_first(app, tmp_path: Path, monkeypatch):
    from datetime import date

    from PySide6.QtWidgets import QMessageBox

    window = MainWindow(folder=tmp_path, data=tmp_path)
    day_file = tmp_path / "days" / f"{date.today().isoformat()}.jsonl"
    day_file.parent.mkdir(exist_ok=True)
    day_file.write_text("", encoding="utf-8")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    window._delete_today()
    assert not wait_for(lambda: not day_file.exists(), 500)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window._delete_today()
    assert wait_for(lambda: not day_file.exists())
    window.close()


def test_head_box_covers_the_head_without_a_face(app):
    from camsense.core import Point
    from camsense.ui.video import head_box

    hidden = Point(0.0, 0.0, 0.1)
    points = [hidden] * 33
    points[0] = Point(0.50, 0.30)  # nose
    points[7], points[8] = Point(0.46, 0.29), Point(0.54, 0.29)  # ears
    box = head_box(points, aspect=16 / 9)
    assert box.x1 <= 0.45 and box.x2 >= 0.55
    assert box.y1 <= 0.22 and box.y2 >= 0.36  # the top of the head and the chin, not only the ears
    assert head_box([hidden] * 33, aspect=16 / 9) is None
    assert head_box(points[:1] + [hidden] * 32, aspect=16 / 9) is None  # one point is not a head


def test_names_and_messages_are_shown_as_plain_text(app, tmp_path: Path):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLabel

    from camsense.ui.cards import WorkerCard

    card = WorkerCard('<img src="x.png">', "#ffffff")
    names = [label for label in card.findChildren(QLabel) if label.text() == '<img src="x.png">']
    assert names and all(label.textFormat() == Qt.TextFormat.PlainText for label in names)
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert window.toast.label.textFormat() == Qt.TextFormat.PlainText
    window.close()


def test_day_file_problems_are_told_without_stopping(app, tmp_path: Path):
    from datetime import date, timedelta

    days = tmp_path / "days"
    worker = AnalysisWorker(tmp_path, days)
    (days / f"{date.today().isoformat()}.jsonl").mkdir()
    worker._analyzer = FakeAnalyzer()
    notices, failures = [], []
    worker.notice.connect(notices.append)
    worker.failed.connect(failures.append)
    worker.process(gray(), 0.0)
    log = worker.workday.log
    log._open = {s: (a, t - timedelta(seconds=5)) for s, (a, t) in log._open.items()}
    worker.end_source()
    worker.process(gray(), 1.0)
    assert failures == [] and worker._analyzer is not None
    assert any("saved" in n for n in notices)


def test_report_does_not_replace_a_csv_without_asking(app, tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._last_snapshot = snapshot("team", {"Desk 1": "busy"})
    target = tmp_path / "today.html"
    target.with_suffix(".csv").write_text("mine", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    window._save_report()
    assert target.with_suffix(".csv").read_text(encoding="utf-8") == "mine" and not target.exists()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window._save_report()
    assert target.exists() and "Desk 1" in target.with_suffix(".csv").read_text(encoding="utf-8-sig")
    window.close()


def test_a_video_report_says_it_is_from_a_video(app, tmp_path: Path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._begin(camera=False, name="clip.mp4")
    window._last_snapshot = snapshot("team", {"Desk 1": "busy"})
    target = tmp_path / "video.html"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    window._save_report()
    assert "video: clip.mp4" in target.read_text(encoding="utf-8")
    window._stop()
    window.close()


def test_events_kept_in_memory_are_capped(app, tmp_path: Path, monkeypatch):
    import camsense.ui.main_window as main_window

    monkeypatch.setattr(main_window, "MAX_EVENTS", 5)
    window = MainWindow(folder=tmp_path, data=tmp_path)
    for i in range(12):
        window._add_event(Event(float(i), 1, "came into view", "people"))
    assert len(window.events) == 5 and window.events[-1][1].time == 11.0
    window.close()


def test_the_day_folder_is_shown(app, tmp_path: Path):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert str(tmp_path / "days") in window.kept_label.text()
    window.close()


def test_no_more_places_than_the_limit(app, tmp_path: Path):
    from camsense.core.places import MAX_PLACES, Place

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window.places = [Place(f"Desk {i}", Box(0.1, 0.1, 0.4, 0.9), "worker") for i in range(MAX_PLACES)]
    window._start_place()
    assert str(MAX_PLACES) in window.toast.label.text()
    window.close()


def test_the_log_gives_the_time_each_event_happened(app, tmp_path: Path):
    # Event times count from when their camera or video started, not from when the app was opened.
    from datetime import datetime, timedelta

    window = MainWindow(folder=tmp_path, data=tmp_path)
    window._source_started = datetime(2026, 12, 8, 9, 0)
    window._add_event(Event(10.0, 1, "came into view", "people"))
    window._begin(camera=True)
    window._add_event(Event(10.0, 1, "came into view", "people"))
    first, second = (when for when, _event in window.events)
    assert first == datetime(2026, 12, 8, 9, 0, 10)
    assert abs(second - datetime.now() - timedelta(seconds=10)) < timedelta(seconds=5)
    window.close()


def test_a_camera_plugged_in_later_is_offered(app, tmp_path: Path, monkeypatch):
    class Device:
        def __init__(self, name):
            self.name = name

        def description(self):
            return self.name

        def id(self):
            return self.name

    found = []
    monkeypatch.setattr("camsense.ui.main_window.cameras", lambda: list(found))
    window = MainWindow(folder=tmp_path, data=tmp_path)
    assert not window.camera_box.isEnabled() and window.camera_box.currentData() is None
    found.append(Device("USB camera"))
    window._devices.videoInputsChanged.emit()
    assert window.camera_box.isEnabled() and window.camera_box.currentText() == "USB camera"
    found.insert(0, Device("Another camera"))
    window._devices.videoInputsChanged.emit()
    assert window.camera_box.currentText() == "USB camera"  # the choice stays
    window.close()


def test_a_snapshot_that_cannot_be_saved_says_so(app, tmp_path: Path, monkeypatch):
    window = MainWindow(folder=tmp_path, data=tmp_path)
    picture = QImage(8, 8, QImage.Format.Format_RGB32)
    monkeypatch.setattr(window.video, "rendered", lambda: picture)
    monkeypatch.setattr("camsense.ui.main_window.user_folder", lambda _kind: tmp_path)
    window._snapshot()
    assert window.toast.label.text().startswith("Saved") and len(list((tmp_path / "CamSense").iterdir())) == 1
    blocked = tmp_path / "file"
    blocked.write_text("not a folder")
    monkeypatch.setattr("camsense.ui.main_window.user_folder", lambda _kind: blocked)
    window._snapshot()
    assert window.toast.label.text().startswith("Couldn't save")
    window.close()


def test_starting_again_retries_after_an_error(app, tmp_path: Path):
    worker = AnalysisWorker(tmp_path)
    tries = []
    worker.load = lambda: tries.append(1)
    worker.begin_source(False)
    assert tries == [1]
    worker._analyzer = object()
    worker.begin_source(False)
    assert tries == [1]


def test_setup_can_be_closed_during_a_stuck_download(app, tmp_path: Path, monkeypatch):
    import threading

    from camsense.ui import setup_dialog

    stuck, seen = threading.Event(), []

    def download(folder, progress, cancelled):
        stuck.wait(20)
        seen.append(cancelled())

    monkeypatch.setattr(setup_dialog.models, "download", download)
    dialog = setup_dialog.SetupDialog(tmp_path)
    finished = []
    dialog._start()
    dialog._worker.finished.connect(finished.append)
    dialog.reject()  # returns at once, with the download still hanging
    assert not stuck.is_set()
    stuck.set()
    assert wait_for(lambda: bool(seen), 5000)
    assert seen == [True] and finished == []


def test_setup_shows_an_unexpected_problem(app, tmp_path: Path):
    from camsense.ui.setup_dialog import SetupDialog

    blocked = tmp_path / "file"
    blocked.write_text("not a folder")
    dialog = SetupDialog(blocked / "models")
    dialog._start()
    assert wait_for(lambda: dialog.go_button.text() == "Try again", 5000)
    assert "Couldn't download" in dialog.status.text()


def test_an_unexpected_error_is_shown_once(monkeypatch):
    import sys

    from PySide6.QtWidgets import QApplication, QMessageBox

    from camsense.ui.main_window import _show_errors

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # put back afterwards
    _show_errors(app)
    shown = []

    def critical(parent, title, text):
        shown.append(text)
        sys.excepthook(ValueError, ValueError("odd file"), None)  # it repeats while the message is open

    monkeypatch.setattr(QMessageBox, "critical", critical)
    sys.excepthook(ValueError, ValueError("odd file"), None)
    assert len(shown) == 1 and "ValueError: odd file" in shown[0]
