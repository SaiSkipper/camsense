"""Save the event log ("Person 1 picked up a phone at 0:42") as CSV."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

from .tracker import Event


def clock(seconds: float) -> str:
    seconds = int(seconds)
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def save_events(events: list[Event], path: Path | str, started: datetime) -> Path:
    path = Path(path)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["time", "since start", "person", "event", "kind"])
        for e in events:
            when = started + timedelta(seconds=e.time)
            writer.writerow([when.strftime("%Y-%m-%d %H:%M:%S"), clock(e.time), f"Person {e.person}", e.text, e.kind])
    return path
