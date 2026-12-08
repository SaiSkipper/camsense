"""Render the README screenshots without a camera: the empty window, and both modes with sample
readings drawn over a plain background (an illustration of the layout, not a real analysis).

    python scripts/screenshots.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if sys.platform == "win32":
    os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from datetime import datetime, timedelta  # noqa: E402

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from camsense.core import Box, Event, PersonState  # noqa: E402
from camsense.core.daylog import Block  # noqa: E402
from camsense.core.places import Place  # noqa: E402
from camsense.core.workday import WorkSnapshot  # noqa: E402
from camsense.ui import theme  # noqa: E402
from camsense.ui.main_window import MainWindow  # noqa: E402


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def backdrop() -> QImage:
    image = QImage(1280, 720, QImage.Format.Format_RGB32)
    painter = QPainter(image)
    gradient = QLinearGradient(0, 0, 1280, 720)
    gradient.setColorAt(0, QColor("#3a4152"))
    gradient.setColorAt(1, QColor("#1b1f27"))
    painter.fillRect(image.rect(), gradient)
    painter.end()
    return image


def main() -> None:
    app = QApplication([])
    app.setStyle("Fusion")
    app.setStyleSheet(theme.STYLE_SHEET)
    docs = ROOT / "docs"
    docs.mkdir(exist_ok=True)

    window = MainWindow()
    window.resize(1440, 880)
    # The real path holds the Windows user name: show the generic one in published pictures.
    window.kept_label.setText("Today's activity times stay on this computer for 30 days, in "
                              r"%LOCALAPPDATA%\CamSense\days")
    window.show()
    wait(4000)  # let the models load so the idle message is the real one
    window.grab().save(str(docs / "idle.png"))

    nine = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0)

    def day(subject: str, plan: list[tuple[str, int]]) -> list[Block]:
        blocks, start = [], nine
        for activity, minutes in plan:
            blocks.append(Block(subject, activity, start, start + timedelta(minutes=minutes)))
            start += timedelta(minutes=minutes)
        return blocks

    def snap(mode: str, plans: dict[str, list[tuple[str, int]]], people_at=None) -> WorkSnapshot:
        blocks = [b for s, plan in plans.items() for b in day(s, plan)]
        totals: dict[str, dict[str, float]] = {}
        for b in blocks:
            totals.setdefault(b.subject, {})
            totals[b.subject][b.activity] = totals[b.subject].get(b.activity, 0) + b.seconds
        return WorkSnapshot(mode, {s: plan[-1][0] for s, plan in plans.items()}, totals, blocks, people_at or {})

    # one worker
    me = [PersonState(1, Box(0.3, 0.12, 0.72, 0.98), alertness="awake", phone="using", posture="sitting",
                      looking="down", face_box=Box(0.44, 0.16, 0.58, 0.42), phone_box=Box(0.5, 0.62, 0.57, 0.74))]
    window.video.show_frame(backdrop(), me)
    window._show_snapshot(snap("solo", {"Worker": [("working", 95), ("away", 12), ("working", 70), ("drowsy", 6),
                                                   ("working", 40), ("phone", 9)]}), 1)
    for event in (Event(5, 1, "came into view", "people"), Event(42, 1, "picked up a phone", "phone")):
        window._add_event(event)
    window.fps_label.setText("17 frames/s analysed")
    wait(300)
    window.grab().save(str(docs / "one-worker.png"))

    # team, far camera
    window._set_mode("team")
    wait(4000)  # the models reload for team mode
    window.camera_key = ""
    places = [Place("Desk 1", Box(0.04, 0.3, 0.3, 0.95), "worker"), Place("Till", Box(0.36, 0.3, 0.62, 0.95), "worker"),
              Place("Break area", Box(0.7, 0.25, 0.97, 0.95), "shared")]
    window._set_places(places, save=False)
    crew = [PersonState(1, Box(0.08, 0.4, 0.22, 0.9), posture="sitting", face_box=Box(0.12, 0.42, 0.17, 0.5)),
            PersonState(2, Box(0.42, 0.35, 0.55, 0.92), phone="using", posture="standing",
                        face_box=Box(0.46, 0.37, 0.51, 0.45), phone_box=Box(0.47, 0.55, 0.5, 0.6))]
    window.video.show_frame(backdrop(), crew, {1: "Desk 1", 2: "Till"})
    window._show_snapshot(snap("team", {
        "Desk 1": [("at_place", 80), ("busy", 40), ("away", 15), ("at_place", 60), ("with_others", 10), ("at_place", 30)],
        "Till": [("busy", 60), ("at_place", 50), ("away", 30), ("busy", 70), ("phone", 8)],
        "Break area": [("empty", 120), ("in_use", 20), ("empty", 80), ("in_use", 15)],
    }), 2)
    window.fps_label.setText("7 frames/s analysed")
    wait(300)
    window.grab().save(str(docs / "team.png"))
    window.close()
    print("saved docs/idle.png, docs/one-worker.png and docs/team.png")


if __name__ == "__main__":
    main()
