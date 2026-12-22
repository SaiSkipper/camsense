"""Analysis on a background thread, so the window never freezes while the models run.

The window hands over one frame at a time and drops frames while the worker is busy, so what
you see is always the newest frame the computer had time to analyse.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, Signal, Slot
from PySide6.QtGui import QImage

from ..core import Tracker, combine
from ..core.daylog import DayLog
from ..core.places import Place
from ..core.workday import WorkDay

ANALYSIS_WIDTH = 960  # bigger frames are scaled down for the models; overlays use 0..1 coordinates anyway


def to_rgb_array(image: QImage) -> np.ndarray:
    """A QImage as an H x W x 3 uint8 array (copied, so the image can go away)."""
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    width, height, stride = image.width(), image.height(), image.bytesPerLine()
    data = np.frombuffer(image.constBits(), np.uint8, count=stride * height).reshape(height, stride)
    return data[:, : width * 3].reshape(height, width, 3).copy()


class AnalysisWorker(QObject):
    ready = Signal()
    failed = Signal(str)
    notice = Signal(str)  # something to tell the user that isn't a failure
    today_deleted = Signal(str)  # "" when it worked, otherwise what went wrong
    result = Signal(QImage, list, list, float, object)  # frame, people, new events, frames per second, WorkSnapshot

    def __init__(self, model_dir: Path, days_dir: Path | None = None, sleep_after: float = 3.0) -> None:
        """``days_dir``: where each day's activity is kept; None keeps it in memory only."""
        super().__init__()
        self.model_dir = model_dir
        self.days_dir = days_dir
        self.tracker = Tracker(sleep_after=sleep_after)
        self.mode = "solo"
        self.places: list[Place] = []
        self._analyzer = None
        self._last = None
        self._fps = 0.0
        self._offset_ms = 0  # each new source starts its clock at 0; the models need time to keep going forward
        self._last_ms = 0
        self._now = 0.0
        self._file_started = datetime.now()
        self._told: str | None = None  # the day-file problem already shown
        self.workday = self._new_day(is_file=False)

    def _new_day(self, is_file: bool) -> WorkDay:
        if is_file:  # a video file: its own clock, and nothing written to the real day
            self._file_started = datetime.now()
            log = DayLog(None, clock=lambda: self._file_started + timedelta(seconds=self._now))
        else:
            try:
                log = DayLog(self.days_dir)
            except OSError as e:  # the folder can't be made or read: keep the day in memory instead
                log = DayLog(None)
                log.problem = f"Today's activity can't be saved ({e.strerror or e}); it is kept until you close the app."
        if log.problem:
            self.notice.emit(log.problem)
        self._told = log.problem
        return WorkDay(self.mode, self.places, log)

    @Slot()
    def load(self) -> None:
        try:
            from ..core.analyzer import Analyzer

            if self._analyzer is not None:
                self._analyzer.close()
                self._analyzer = None
            self._analyzer = Analyzer(self.model_dir, team=self.mode == "team")
        except Exception as e:  # missing models, blocked library...: show it instead of crashing
            self.failed.emit(f"Couldn't start the models: {e}")
            return
        self.ready.emit()
        if self.workday.log.problem:
            self.notice.emit(self.workday.log.problem)

    @Slot(QImage, float)
    def process(self, image: QImage, now: float) -> None:
        """``now``: seconds since the source started (the camera's clock, or the video's own)."""
        if self._analyzer is None or image.isNull():
            self.result.emit(image, [], [], self._fps, None)
            return
        small = image if image.width() <= ANALYSIS_WIDTH else image.scaledToWidth(
            ANALYSIS_WIDTH, Qt.TransformationMode.SmoothTransformation)
        try:
            self._now = now
            self._last_ms = self._offset_ms + int(now * 1000)
            frame = self._analyzer.analyze(to_rgb_array(small), self._last_ms)
            people, events = self.tracker.update(combine(frame), now, frame.aspect)
            snapshot = self.workday.update(people, now)
            self._tell()
        except Exception as e:
            self.failed.emit(f"Analysis stopped: {e}")
            self._analyzer = None
            self.result.emit(image, [], [], 0.0, None)  # still answer, so the window keeps showing frames
            return
        if self._last is not None:
            instant = 1.0 / max(now - self._last, 1e-3)
            self._fps = instant if self._fps == 0 else 0.85 * self._fps + 0.15 * instant
        self._last = now
        self.result.emit(image, people, events, self._fps, snapshot)

    @Slot(bool)
    def begin_source(self, is_file: bool) -> None:
        """A camera or video is starting: new people, and a fresh day for a video file."""
        self.tracker.reset()
        self._last, self._fps = None, 0.0
        self._offset_ms = self._last_ms + 1000
        self._now = 0.0
        self.workday.close()
        self.workday = self._new_day(is_file)
        if self._analyzer is None:  # an error stopped the analysis: starting again is a fresh try
            self.load()

    @Slot()
    def end_source(self) -> None:
        """The camera or video stopped: running activities end at the last frame."""
        self.workday.close()
        self._tell()

    def _tell(self) -> None:
        """A new day-file problem (it couldn't be written) is shown once; analysis carries on."""
        problem = self.workday.log.problem
        if problem and problem != self._told:
            self._told = problem
            self.notice.emit(problem)

    @Slot(str)
    def set_mode(self, mode: str) -> None:
        if mode == self.mode:
            return
        self.mode = mode
        self.workday.close()
        self.workday = WorkDay(mode, self.places, self.workday.log)
        self.tracker.reset()
        if self._analyzer is not None:
            self.load()

    @Slot(list)
    def set_places(self, places: list) -> None:
        self.places = list(places)
        self.workday.set_places(self.places)

    @Slot()
    def delete_today(self) -> None:
        """Today's file goes whatever is playing (a video keeps its own day in memory only)."""
        try:
            self.workday.log.delete_today()
            if self.days_dir is not None:
                (self.days_dir / f"{date.today().isoformat()}.jsonl").unlink(missing_ok=True)
        except OSError as e:
            self.today_deleted.emit(f"Couldn't delete today's file: {e.strerror or e}")
            return
        self.today_deleted.emit("")

    @Slot(float)
    def set_sleep_after(self, seconds: float) -> None:
        self.tracker.sleep_after = seconds

    @Slot()
    def close(self) -> None:
        self.workday.close()
        if self._analyzer is not None:
            self._analyzer.close()
            self._analyzer = None


def make_worker(model_dir: Path, days_dir: Path | None) -> tuple[AnalysisWorker, QThread]:
    """The worker on its own thread, not started yet: connect its signals first, then ``thread.start()``.

    Starting the thread loads the models. Without models that fails at once, so a thread started
    before ``ready`` and ``failed`` are connected could report to no one.
    """
    thread = QThread()
    thread.setObjectName("analysis")
    worker = AnalysisWorker(model_dir, days_dir)
    worker.moveToThread(thread)
    thread.started.connect(worker.load)
    return worker, thread
