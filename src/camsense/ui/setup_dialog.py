"""First run: fetch the three models (about 20 MB, once), showing progress."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from ..core import models
from .icons import app_icon


class _Downloader(QObject):
    """Runs on a plain daemon thread: a connection that hangs can't be interrupted, and Qt aborts the
    whole app when a QThread is destroyed while it still runs."""

    progress = Signal(int, int)
    finished = Signal(str)  # "" on success, otherwise the problem

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.cancel = False

    def run(self) -> None:
        problem = ""
        try:
            models.download(self.folder, self.progress.emit, lambda: self.cancel)
        except models.ModelError as e:
            problem = str(e)
        except Exception as e:  # the folder can't be made, an odd reply...: say so instead of waiting forever
            problem = f"Couldn't download the models: {e}"
        if not self.cancel:  # cancelled: the dialog is gone
            self.finished.emit(problem)


class SetupDialog(QDialog):
    def __init__(self, folder: Path, parent=None) -> None:  # noqa: ANN001
        super().__init__(parent)
        self.folder = folder
        self.setWindowTitle("CamSense setup")
        self.setWindowIcon(app_icon())
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(14)
        title = QLabel("One-time setup", objectName="brand")
        size_mb = models.TOTAL_SIZE / 1_000_000
        text = QLabel(
            f"CamSense needs three small AI models from Google's MediaPipe ({size_mb:.0f} MB, downloaded once):\n"
            + "\n".join(f"  •  {m.what}" for m in models.MODELS)
            + "\n\nEach file is checked against a fixed fingerprint before it's used. After this, CamSense runs "
            "fully offline: the camera picture never leaves this computer."
        )
        text.setWordWrap(True)
        text.setObjectName("muted")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.hide()
        self.status = QLabel("", objectName="subtle")
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.quit_button = QPushButton("Not now", objectName="ghostButton")
        self.quit_button.clicked.connect(self.reject)
        self.go_button = QPushButton("Download", objectName="primaryButton")
        self.go_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.go_button.clicked.connect(self._start)
        buttons.addWidget(self.quit_button)
        buttons.addWidget(self.go_button)
        for widget in (title, text, self.bar, self.status):
            layout.addWidget(widget)
        layout.addLayout(buttons)
        self._worker: _Downloader | None = None

    def _start(self) -> None:
        self.go_button.setEnabled(False)
        self.bar.show()
        self.status.setText("Downloading…")
        self._worker = _Downloader(self.folder)
        self._worker.progress.connect(self._on_progress, Qt.ConnectionType.QueuedConnection)
        self._worker.finished.connect(self._on_finished, Qt.ConnectionType.QueuedConnection)
        threading.Thread(target=self._worker.run, name="models", daemon=True).start()

    def _on_progress(self, done: int, total: int) -> None:
        self.bar.setValue(int(1000 * done / max(total, 1)))
        self.status.setText(f"Downloading… {done / 1_000_000:.1f} of {total / 1_000_000:.1f} MB")

    def _on_finished(self, problem: str) -> None:
        if problem:
            self.status.setText(problem)
            self.go_button.setText("Try again")
            self.go_button.setEnabled(True)
            return
        self.accept()

    def reject(self) -> None:
        """"Not now", Esc and the X all come here."""
        if self._worker is not None:
            self._worker.cancel = True
        super().reject()
