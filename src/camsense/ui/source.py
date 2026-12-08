"""Where frames come from: a camera, or a video file (for demos and testing). Both use Qt
Multimedia, so no extra camera library is needed."""

from __future__ import annotations

import os
import time
from pathlib import Path

# Decode videos on the CPU. With GPU decoding, copying frames out of video memory (toImage) can
# stall or freeze after a few seconds on some graphics drivers. Frames up to 1080p are cheap to
# decode in software, and analysis needs them in normal memory anyway. Must be set before Qt
# Multimedia starts its FFmpeg backend; an explicit value from the user is kept.
os.environ.setdefault("QT_FFMPEG_DECODING_HW_DEVICE_TYPES", ",")

from PySide6.QtCore import QObject, QUrl, Signal  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtMultimedia import QCamera, QCameraDevice, QMediaCaptureSession, QMediaDevices, QMediaPlayer, QVideoSink

VIDEO_TYPES = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv")


def cameras() -> list[QCameraDevice]:
    return list(QMediaDevices.videoInputs())


def _best_format(device: QCameraDevice):
    """Up to 1280 wide at a smooth frame rate: more pixels only slow the analysis down."""
    options = [f for f in device.videoFormats() if f.resolution().width() <= 1280 and f.maxFrameRate() >= 20]
    if not options:
        return None
    return max(options, key=lambda f: (f.resolution().width() * f.resolution().height(), f.maxFrameRate()))


class FrameSource(QObject):
    frame = Signal(QImage, float)  # the picture, and seconds since the source started
    failed = Signal(str)
    stopped = Signal()
    finished = Signal()  # a video file reached its end

    def __init__(self) -> None:
        super().__init__()
        self._session = QMediaCaptureSession()
        self._camera: QCamera | None = None
        self._player: QMediaPlayer | None = None
        self._sink: QVideoSink | None = None
        self._started = 0.0
        self._first_us: int | None = None  # a file's first frame time: many files don't start at 0

    @property
    def running(self) -> bool:
        return self._camera is not None or self._player is not None

    @property
    def is_file(self) -> bool:
        return self._player is not None

    def _new_sink(self) -> QVideoSink:
        sink = QVideoSink(self)
        sink.videoFrameChanged.connect(self._on_frame)
        self._sink = sink
        return sink

    def start_camera(self, device: QCameraDevice) -> None:
        self.stop()
        camera = QCamera(device, self)
        if (fmt := _best_format(device)) is not None:
            camera.setCameraFormat(fmt)
        camera.errorOccurred.connect(lambda _error, text: self.failed.emit(f"Camera problem: {text}"))
        self._session.setCamera(camera)
        self._session.setVideoSink(self._new_sink())
        self._camera = camera
        self._started = time.monotonic()
        camera.start()

    def start_file(self, path: Path) -> None:
        if path.suffix.lower() not in VIDEO_TYPES:
            self.failed.emit(f"CamSense can't play {path.suffix or 'that'} files. Use {', '.join(VIDEO_TYPES)}")
            return
        self.stop()
        player = QMediaPlayer(self)
        player.setVideoSink(self._new_sink())
        player.setLoops(1)  # once: a report on a clip should cover the clip, not repeats of it
        player.mediaStatusChanged.connect(self._on_status)
        player.errorOccurred.connect(lambda _error, text: self.failed.emit(f"Couldn't play the video: {text}"))
        self._first_us = None
        player.setSource(QUrl.fromLocalFile(str(path)))
        self._player = player
        player.play()

    def stop(self) -> None:
        if self._camera is not None:
            self._camera.stop()
            self._session.setCamera(None)
            self._camera.deleteLater()
            self._camera = None
        if self._player is not None:
            self._player.stop()
            self._player.deleteLater()
            self._player = None
        if self._sink is not None:
            self._sink.videoFrameChanged.disconnect(self._on_frame)
            self._sink.deleteLater()
            self._sink = None
        self.stopped.emit()

    def _on_status(self, status) -> None:  # noqa: ANN001 - QMediaPlayer.MediaStatus
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            self.finished.emit()

    def _on_frame(self, video_frame) -> None:  # noqa: ANN001 - QVideoFrame
        image = video_frame.toImage()
        if image.isNull():
            return
        if self._player is not None:  # the video's own clock, from its first frame
            start = max(video_frame.startTime(), 0)
            if self._first_us is None:
                self._first_us = start
            seconds = max(start - self._first_us, 0) / 1e6
        else:
            seconds = time.monotonic() - self._started
        self.frame.emit(image, seconds)
