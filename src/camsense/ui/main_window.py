"""The main window: the camera picture on the left; each worker's activity and the event log on the right."""

from __future__ import annotations

import os
import sys
from collections import deque
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve,
    QMetaObject,
    QPropertyAnimation,
    QStandardPaths,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QColor, QDesktopServices, QImage, QKeySequence, QShortcut
from PySide6.QtMultimedia import QMediaDevices
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..core import Box, Event, PersonState, models, save_events
from ..core.daylog import read_day
from ..core.log import clock
from ..core.places import MAX_PLACES, MIN_SIDE, Place, load_places, save_places
from ..core.report import NOTICE, write_csv, write_html
from ..core.workday import WorkSnapshot
from . import theme
from .cards import WorkerCard
from .icons import app_icon, icon
from .place_dialog import PlaceDialog
from .source import VIDEO_TYPES, FrameSource, cameras
from .video import VideoView
from .worker import make_worker

MAX_LOG = 1000
MAX_EVENTS = 5000  # kept in memory for Save log; a busy room makes many come/go events a day


def model_dir() -> Path:
    return Path(os.environ.get("CAMSENSE_MODELS") or models.default_dir())


def data_dir() -> Path:
    """Where the app keeps its own files (day activity, places): next to the models folder."""
    return models.default_dir().parent


Location = QStandardPaths.StandardLocation


def user_folder(kind: Location) -> Path:
    """The user's Pictures, Documents or Videos folder, wherever it is: OneDrive moves them, and
    the plain ~/Documents left behind is one nobody looks in."""
    return Path(QStandardPaths.writableLocation(kind) or Path.home())


def dark_title_bar(window: QWidget) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:  # nosec B110 (older Windows has no dark title bar: keep the default)
        pass


class Toast(QFrame):
    """A short message at the bottom of the window, with an optional button."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 10, 10)
        self.label = QLabel()
        self.label.setTextFormat(Qt.TextFormat.PlainText)  # messages carry file names and errors
        self.button = QPushButton(objectName="ghostButton")
        layout.addWidget(self.label)
        layout.addWidget(self.button)
        self._action = None
        self.button.clicked.connect(lambda: self._action and self._action())
        effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(effect)
        self._fade = QPropertyAnimation(effect, b"opacity", self)
        self._fade.setDuration(250)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._timer = QTimer(self, singleShot=True, interval=4500)
        self._timer.timeout.connect(self.hide)
        self.hide()

    def show_message(self, text: str, button: str = "", action=None) -> None:  # noqa: ANN001
        self.label.setText(text)
        self.button.setText(button)
        self.button.setVisible(bool(button))
        self._action = action
        self.adjustSize()
        parent = self.parentWidget()
        self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 26)
        self.raise_()
        self.show()
        self._fade.stop()
        self._fade.setStartValue(0.0)
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start()


class MainWindow(QMainWindow):
    send_frame = Signal(QImage, float)
    sleep_after_changed = Signal(float)

    source_started = Signal(bool)  # True for a video file
    mode_changed = Signal(str)  # "solo" or "team"
    places_changed = Signal(list)
    delete_today_requested = Signal()
    source_stopped = Signal()

    def __init__(self, folder: Path | None = None, data: Path | None = None) -> None:
        super().__init__()
        self.setWindowTitle("CamSense")
        self.setWindowIcon(app_icon())
        self.resize(1440, 880)
        self.setMinimumSize(1100, 680)
        self.folder = folder or model_dir()
        self.data = data or data_dir()  # tests pass a temp folder
        self.events: deque[tuple[datetime, Event]] = deque(maxlen=MAX_EVENTS)  # with the clock time of each
        self._source_name = ""  # the video file's name, or "" for the camera
        self._source_started = datetime.now()  # events count their seconds from here
        self.cards: dict[str, WorkerCard] = {}
        self.mode = "solo"
        self.places: list[Place] = []
        self.camera_key = ""
        self._last_snapshot: WorkSnapshot | None = None
        self._busy = False
        self._latest: tuple[QImage, float] | None = None
        self._models_ready = False
        self._camera_mode = True

        self.source = FrameSource()
        self.source.frame.connect(self._on_frame)
        self.source.failed.connect(self._on_source_failed)
        self.source.finished.connect(self._on_video_finished)

        root = QWidget(objectName="root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(24, 18, 24, 20)
        outer.setSpacing(16)
        outer.addLayout(self._header())
        body = QHBoxLayout()
        body.setSpacing(16)
        body.addLayout(self._video_column(), 1)
        body.addWidget(self._side_panel())
        outer.addLayout(body, 1)
        self.toast = Toast(root)

        self.worker, self.thread = make_worker(self.folder, self.data / "days")
        self.worker.notice.connect(self.toast.show_message)
        self.source_started.connect(self.worker.begin_source)
        self.mode_changed.connect(self.worker.set_mode)
        self.places_changed.connect(self.worker.set_places)
        self.delete_today_requested.connect(self.worker.delete_today)
        self.source_stopped.connect(self.worker.end_source)
        self.worker.today_deleted.connect(self._on_today_deleted)
        self.video.place_drawn.connect(self._on_place_drawn)
        self.worker.ready.connect(self._on_models_ready)
        self.worker.failed.connect(self._on_worker_failed)
        self.worker.result.connect(self._on_result)
        self.send_frame.connect(self.worker.process)
        self.sleep_after_changed.connect(self.worker.set_sleep_after)
        QShortcut(QKeySequence("Space"), self, activated=self._toggle)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self._snapshot)
        self.thread.start()  # only now, so the models' ready/failed signals have somewhere to go

    # ------------------------------------------------------------------ layout
    def _header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(40, 40))
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(QLabel("CamSense", objectName="brand"))
        titles.addWidget(QLabel("What each worker is doing, and how their day went. All on this computer.",
                                objectName="brandSub"))
        row.addWidget(logo)
        row.addLayout(titles)
        row.addStretch(1)
        modes = QHBoxLayout()
        modes.setSpacing(0)
        self.mode_buttons: dict[str, QPushButton] = {}
        for mode, text, tip, place in (
            ("solo", "One worker", "A camera close to one person's desk", "first"),
            ("team", "Team", "One camera far away, over a room, shop or workshop", "last"),
        ):
            button = QPushButton(text, objectName="segment", checkable=True)
            button.setProperty(place, True)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setChecked(mode == self.mode)
            button.clicked.connect(lambda _checked, m=mode: self._set_mode(m))
            self.mode_buttons[mode] = button
            modes.addWidget(button)
        row.addLayout(modes)
        row.addSpacing(8)
        self.camera_box = QComboBox()
        self._fill_cameras()
        self._devices = QMediaDevices(self)
        self._devices.videoInputsChanged.connect(self._fill_cameras)  # plugged in or out while the app is open
        row.addWidget(self.camera_box)
        video_button = QPushButton(" Video file", icon=icon("video", theme.TEXT))
        video_button.setToolTip("Analyse a recorded video instead of the camera")
        video_button.clicked.connect(self._open_video)
        row.addWidget(video_button)
        self.start_button = QPushButton(objectName="primaryButton")
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.clicked.connect(self._toggle)
        self._set_running(False)
        row.addWidget(self.start_button)
        return row

    def _video_column(self) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setSpacing(12)
        self.video = VideoView()
        self.video.message = "Loading the models…"
        column.addWidget(self.video, 1)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.toggles: dict[str, QPushButton] = {}
        for text, attr, tip, on in (
            ("Mirror", "mirror", "Show the camera like a mirror (videos always play as recorded)", True),
            ("Skeleton", "skeleton", "Draw the body points the model sees", False),
            ("Blur faces", "blur_faces", "Pixelate faces: handy when sharing your screen", False),
        ):
            button = QPushButton(text, objectName="toggle", checkable=True)
            button.setChecked(on)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.toggled.connect(lambda checked, a=attr: self._set_view(a, checked))
            self.toggles[attr] = button
            bar.addWidget(button)
        bar.addSpacing(12)
        bar.addWidget(QLabel("Asleep after", objectName="muted"))
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(2, 10)
        slider.setValue(3)
        slider.setFixedWidth(110)
        slider.setToolTip("How long eyes must stay shut before someone counts as asleep")
        self.sleep_label = QLabel("3 s", objectName="muted")
        slider.valueChanged.connect(lambda v: (self.sleep_label.setText(f"{v} s"), self.sleep_after_changed.emit(float(v))))
        bar.addWidget(slider)
        bar.addWidget(self.sleep_label)
        bar.addStretch(1)
        self.fps_label = QLabel("", objectName="subtle")
        bar.addWidget(self.fps_label)
        snap = QPushButton(" Snapshot", icon=icon("snapshot", theme.TEXT))
        snap.setToolTip("Save the picture with its labels to Pictures\\CamSense (Ctrl+S)")
        snap.clicked.connect(self._snapshot)
        bar.addWidget(snap)
        column.addLayout(bar)
        self.notice = QLabel(f"⚠  {NOTICE}", objectName="muted")
        self.notice.setWordWrap(True)
        column.addWidget(self.notice)
        privacy = QLabel("🔒  Runs on this computer only. No video is recorded or sent anywhere; only today's activity "
                         "times are kept here. Readings are estimates from body and face shape, not facts about anyone.",
                         objectName="subtle")
        privacy.setWordWrap(True)
        column.addWidget(privacy)
        return column

    def _side_panel(self) -> QFrame:
        panel = QFrame(objectName="panel")
        panel.setFixedWidth(380)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        self.panel_title = QLabel("Worker", objectName="panelTitle")
        top.addWidget(self.panel_title)
        self.count_chip = QLabel("0 in view", objectName="chip")
        self.count_chip.setProperty("kind", "good")
        top.addWidget(self.count_chip)
        top.addStretch(1)
        layout.addLayout(top)
        cards_host = QWidget()
        self.cards_layout = QVBoxLayout(cards_host)
        self.cards_layout.setContentsMargins(0, 0, 4, 0)
        self.cards_layout.setSpacing(10)
        self.nobody = QLabel("Nothing to show yet.", objectName="muted")
        self.cards_layout.addWidget(self.nobody)
        self.cards_layout.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(cards_host)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        layout.addWidget(scroll, 5)

        self.places_box = QWidget()
        places = QVBoxLayout(self.places_box)
        places.setContentsMargins(0, 0, 0, 0)
        places.setSpacing(6)
        places_top = QHBoxLayout()
        places_top.addWidget(QLabel("Drawn places", objectName="panelTitle"))
        places_top.addStretch(1)
        add = QPushButton(" Add place", objectName="ghostButton")
        add.setToolTip("Drag a box over a desk, till or area on the picture and give it a name")
        add.clicked.connect(self._start_place)
        remove = QPushButton("", objectName="ghostButton", icon=icon("clear", theme.MUTED))
        remove.setToolTip("Delete the selected place")
        remove.clicked.connect(lambda: self.place_list.currentItem() and self._delete_place(self.place_list.currentItem().text()))
        places_top.addWidget(add)
        places_top.addWidget(remove)
        places.addLayout(places_top)
        self.place_list = QListWidget()
        self.place_list.setMaximumHeight(96)
        places.addWidget(self.place_list)
        self.places_box.setVisible(False)
        layout.addWidget(self.places_box)

        log_top = QHBoxLayout()
        log_top.addWidget(QLabel("Events", objectName="panelTitle"))
        log_top.addStretch(1)
        save = QPushButton(" Save", objectName="ghostButton", icon=icon("save", theme.MUTED))
        save.setToolTip("Save the event log as a CSV file (opens in Excel)")
        save.clicked.connect(self._save_log)
        clear = QPushButton("", objectName="ghostButton", icon=icon("clear", theme.MUTED))
        clear.setToolTip("Clear the event log")
        clear.clicked.connect(self._clear_log)
        log_top.addWidget(save)
        log_top.addWidget(clear)
        layout.addLayout(log_top)
        self.log = QListWidget()
        layout.addWidget(self.log, 2)

        day = QHBoxLayout()
        report = QPushButton(" Save report", objectName="primaryButton", icon=icon("save", "#0b1030"))
        report.setToolTip("Save today's report as a web page and a CSV file (opens in Excel)")
        report.setCursor(Qt.CursorShape.PointingHandCursor)
        report.clicked.connect(self._save_report)
        day.addWidget(report)
        day.addStretch(1)
        forget = QPushButton("Delete today", objectName="ghostButton")
        forget.setToolTip("Delete today's activity times from this computer")
        forget.clicked.connect(self._delete_today)
        day.addWidget(forget)
        layout.addLayout(day)
        self.kept_label = QLabel(f"Today's activity times stay on this computer for 30 days, in "
                                 f"{self.data / 'days'}", objectName="subtle")
        self.kept_label.setTextFormat(Qt.TextFormat.PlainText)
        self.kept_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.kept_label.setWordWrap(True)
        layout.addWidget(self.kept_label)
        return panel

    # ------------------------------------------------------------------ camera
    def _fill_cameras(self) -> None:
        chosen = self.camera_box.currentData()
        self.camera_box.clear()
        devices = cameras()
        for device in devices:
            self.camera_box.addItem(device.description(), device)
            if chosen is not None and device.id() == chosen.id():
                self.camera_box.setCurrentIndex(self.camera_box.count() - 1)
        if not devices:
            self.camera_box.addItem("No camera found")
        self.camera_box.setEnabled(bool(devices))

    def _set_running(self, running: bool) -> None:
        if running:
            self.start_button.setText(" Stop")
            self.start_button.setIcon(icon("stop", "#0b1030"))
        else:
            self.start_button.setText(" Start")
            self.start_button.setIcon(icon("camera", "#0b1030"))

    def _toggle(self) -> None:
        if self.source.running:
            self._stop()
            return
        device = self.camera_box.currentData()
        if device is None:
            self.toast.show_message("No camera found. Connect one, or open a video file.")
            return
        self._use_camera_key("camera:" + bytes(device.id()).hex())
        self._begin(camera=True)
        self.source.start_camera(device)

    def _open_video(self) -> None:
        patterns = " ".join(f"*{t}" for t in VIDEO_TYPES)
        folder = str(user_folder(Location.MoviesLocation))
        path, _ = QFileDialog.getOpenFileName(self, "Open a video", folder, f"Videos ({patterns})")
        if path:
            self._use_camera_key("file:" + Path(path).name)
            self._begin(camera=False, name=Path(path).name)
            self.source.start_file(Path(path))

    def _set_view(self, attr: str, on: bool) -> None:
        if attr == "mirror":
            on = on and self._camera_mode
        setattr(self.video, attr, on)
        self.video.update()

    def _begin(self, camera: bool, name: str = "") -> None:
        self._camera_mode = camera
        self._source_started = datetime.now()
        self._source_name = "" if camera else name
        self._last_snapshot = None  # the report follows the source that's playing now
        self._latest = None  # a frame of the last source must not reach the new one's day
        self._set_view("mirror", self.toggles["mirror"].isChecked())
        self.source_started.emit(not camera)
        self._clear_cards()
        self.video.clear("Starting…")
        self._set_running(True)

    def _stop(self) -> None:
        self.source.stop()
        self._latest = None
        self.source_stopped.emit()
        self._set_running(False)
        self.video.clear("Stopped. Press Start (or Space) to turn the camera back on.")
        self.fps_label.setText("")

    def _on_source_failed(self, message: str) -> None:
        self._stop()
        self.toast.show_message(message)

    # ------------------------------------------------------------------ frames and results
    def _on_video_finished(self) -> None:
        self._stop()
        self.video.clear("Video finished.")

    def _on_frame(self, image: QImage, seconds: float) -> None:
        self._latest = (image, seconds)
        if not self._busy:
            self._send()

    def _send(self) -> None:
        if self._latest is None:
            return
        (image, seconds), self._latest = self._latest, None
        self._busy = True
        self.send_frame.emit(image, seconds)

    def _on_result(self, image: QImage, people: list[PersonState], events: list[Event], fps: float,
                   snapshot: WorkSnapshot | None = None) -> None:
        self._busy = False
        if self.source.running:
            names = snapshot.people_at if snapshot is not None else None
            self.video.show_frame(image, people, names)
            if snapshot is not None and snapshot.mode == self.mode:
                self._last_snapshot = snapshot
                self._show_snapshot(snapshot, len(people))
            for event in events:
                self._add_event(event)
            if self._models_ready:
                self.fps_label.setText(f"{fps:.0f} frames/s analysed")
        self._send()

    def _set_mode(self, mode: str) -> None:
        for m, button in self.mode_buttons.items():
            button.setChecked(m == mode)
        if mode == self.mode:
            return
        self.mode = mode
        self.panel_title.setText("Worker" if mode == "solo" else "Places")
        self.places_box.setVisible(mode == "team")
        self.video.set_places(self.places if mode == "team" else [])
        if mode == "team":
            self.toggles["blur_faces"].setChecked(True)  # faces of a whole room: hidden unless asked for
        self._clear_cards()
        self.mode_changed.emit(mode)

    # ------------------------------------------------------------------ places
    @property
    def places_file(self) -> Path:
        return self.data / "places.json"

    def _use_camera_key(self, key: str) -> None:
        """Places belong to the camera (or video file) they were drawn on."""
        self.camera_key = key
        places, problem = load_places(self.places_file, key)
        if problem:
            self.toast.show_message(problem)
        self._set_places(places, save=False)

    def _set_places(self, places: list[Place], save: bool = True) -> None:
        self.places = list(places)
        if save and self.camera_key:
            try:
                save_places(self.places_file, self.camera_key, self.places)
            except OSError as e:
                self.toast.show_message(f"Couldn't save the places: {e.strerror or e}")
        self.place_list.clear()
        for place in self.places:
            self.place_list.addItem(place.name)
        self.video.set_places(self.places if self.mode == "team" else [])
        self.places_changed.emit(self.places)

    def _start_place(self) -> None:
        if len(self.places) >= MAX_PLACES:
            self.toast.show_message(f"A camera can have up to {MAX_PLACES} places. Delete one to draw another.")
            return
        if not self.video.start_drawing():
            self.toast.show_message("Start the camera or a video first, then draw on the picture.")

    def _on_place_drawn(self, box: Box) -> None:
        if box.width < MIN_SIDE or box.height < MIN_SIDE:
            self.toast.show_message("That box is too small. Drag over the whole desk or area.")
            return
        place = PlaceDialog.ask(self, box, {p.name for p in self.places})
        if place is not None:
            self._add_place(place)

    def _add_place(self, place: Place) -> None:
        self._set_places([*self.places, place])

    def _delete_place(self, name: str) -> None:
        self._set_places([p for p in self.places if p.name != name])

    def _clear_cards(self) -> None:
        for card in self.cards.values():
            card.deleteLater()
        self.cards.clear()
        self.nobody.setVisible(True)

    def _show_snapshot(self, snapshot: WorkSnapshot, people: int) -> None:
        names = list(snapshot.activities)
        for name in [n for n in self.cards if n not in snapshot.activities]:
            self.cards.pop(name).deleteLater()
        start = min((b.start for b in snapshot.blocks), default=None)
        end = max((b.end for b in snapshot.blocks), default=None)
        for index, name in enumerate(names):
            card = self.cards.get(name)
            if card is None:
                color = theme.PERSON_COLORS[index % len(theme.PERSON_COLORS)]
                card = WorkerCard(name, color)
                self.cards[name] = card
                self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
            mine = [b for b in snapshot.blocks if b.subject == name]
            card.show_state(snapshot.activities[name], snapshot.totals.get(name, {}), mine, start, end)
        self.nobody.setVisible(not names)
        self.count_chip.setText(f"{people} in view")

    def _add_event(self, event: Event) -> None:
        self.events.append((self._source_started + timedelta(seconds=event.time), event))
        item = QListWidgetItem(f"{clock(event.time)}   Person {event.person} {event.text}")
        color = {"phone": "#4FD1E8", "sleep": theme.WARNING, "people": theme.MUTED}.get(event.kind)
        if color:
            item.setForeground(QColor(color))
        self.log.insertItem(0, item)
        while self.log.count() > MAX_LOG:
            self.log.takeItem(self.log.count() - 1)

    def _on_models_ready(self) -> None:
        self._models_ready = True
        if not self.source.running:
            self.video.clear("Press Start (or Space) to turn on the camera")

    def _on_worker_failed(self, message: str) -> None:
        self._models_ready = False
        self.video.message = message
        self.video.update()
        self.toast.show_message(message)

    # ------------------------------------------------------------------ saving
    def _snapshot(self) -> None:
        image = self.video.rendered()
        if image.isNull():
            self.toast.show_message("Nothing to save yet. Start the camera first.")
            return
        folder = user_folder(Location.PicturesLocation) / "CamSense"
        path = folder / f"snapshot-{datetime.now():%Y%m%d-%H%M%S}.png"
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            self.toast.show_message(f"Couldn't save the picture: {e.strerror or e}")
            return
        if not image.save(str(path)):  # Qt only says that it failed: disk full, folder not writable
            self.toast.show_message(f"Couldn't save the picture in {folder}")
            return
        self.toast.show_message(f"Saved {path.name}", "Show in folder", lambda: _reveal(path))

    def _save_log(self) -> None:
        if not self.events:
            self.toast.show_message("The event log is empty.")
            return
        suggested = str(user_folder(Location.DocumentsLocation) / f"camsense-log-{datetime.now():%Y%m%d-%H%M}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Save event log", suggested, "CSV (*.csv)")
        if path:
            try:
                saved = save_events(self.events, Path(path))
            except OSError as e:
                self.toast.show_message(f"Couldn't save: {e.strerror or e}")
                return
            self.toast.show_message(f"Saved {saved.name}", "Show in folder", lambda: _reveal(saved))

    def _save_report(self) -> None:
        if self._last_snapshot is not None:
            blocks, video = self._last_snapshot.blocks, self._source_name
        else:  # nothing analysed since this source started: today's file
            blocks, problem = read_day(self.data / "days", date.today())
            video = ""
            if problem:
                self.toast.show_message(problem)
        if not blocks:
            self.toast.show_message("Nothing recorded yet today.")
            return
        suggested = str(user_folder(Location.DocumentsLocation) / f"camsense-report-{datetime.now():%Y-%m-%d}.html")
        path, _ = QFileDialog.getSaveFileName(self, "Save report", suggested, "Web page (*.html)")
        if not path:
            return
        html = Path(path).with_suffix(".html")
        csv = html.with_suffix(".csv")
        if csv.exists():  # the dialog only asked about the web page
            answer = QMessageBox.question(self, "Replace file", f"{csv.name} already exists. Replace it?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        title = f"CamSense report, video: {video}" if video else f"CamSense report, {blocks[0].start:%A %d %B %Y}"
        try:
            write_html(blocks, html, title)
            write_csv(blocks, csv)
        except OSError as e:
            self.toast.show_message(f"Couldn't save: {e.strerror or e}")
            return
        self.toast.show_message(f"Saved {html.name} and {html.with_suffix('.csv').name}", "Show in folder",
                                lambda: _reveal(html))

    def _delete_today(self) -> None:
        answer = QMessageBox.question(self, "Delete today", "Delete today's activity times from this computer? "
                                      "This can't be undone.")
        if answer == QMessageBox.StandardButton.Yes:
            self.delete_today_requested.emit()

    def _on_today_deleted(self, problem: str) -> None:
        if problem:
            self.toast.show_message(problem)
            return
        self._last_snapshot = None
        self._clear_cards()
        self.toast.show_message("Today's activity was deleted.")

    def _clear_log(self) -> None:
        self.events.clear()
        self.log.clear()

    # ------------------------------------------------------------------ window
    def showEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        super().showEvent(event)
        dark_title_bar(self)

    def closeEvent(self, event) -> None:  # noqa: ANN001 - Qt event
        self.source.stop()
        QMetaObject.invokeMethod(self.worker, "close", Qt.ConnectionType.BlockingQueuedConnection)
        self.thread.quit()
        self.thread.wait(3000)
        super().closeEvent(event)


def _reveal(path: Path) -> None:
    if sys.platform == "win32" and path.exists():
        import subprocess  # nosec B404

        # Full path to Explorer, and a list of arguments with no shell: nothing in the file name can run.
        explorer = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "explorer.exe"
        subprocess.Popen([str(explorer), "/select,", str(path.resolve())])  # nosec B603
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


def _show_errors(app: QApplication) -> None:
    """Show an unexpected error in the window: the Windows download has no console to print one to."""
    showing = False

    def show(kind, error, trace) -> None:
        nonlocal showing
        if sys.stderr:
            sys.__excepthook__(kind, error, trace)
        if not showing and QThread.currentThread() is app.thread():  # one at a time, and only from the window's thread
            showing = True
            QMessageBox.critical(None, "Something went wrong",
                                 f"That did not work because of an unexpected error:\n\n{kind.__name__}: {error}")
            showing = False

    sys.excepthook = show


def run() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("CamSense")
    _show_errors(app)
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE_SHEET)
    app.setWindowIcon(app_icon())
    folder = model_dir()
    if models.missing(folder):
        from .setup_dialog import SetupDialog

        dialog = SetupDialog(folder)
        dark_title_bar(dialog)
        if dialog.exec() != SetupDialog.DialogCode.Accepted:
            return 0
    window = MainWindow(folder)
    window.show()
    return app.exec()
