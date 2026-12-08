"""The day's activity, as blocks of time: "Desk 1 was busy from 09:02 to 09:40".

A change only counts once it has held for a few seconds, so a flicker in the readings doesn't
cut the day into slivers. Finished blocks are appended to one small file per day (names, times
and activity words only: no pictures, no face data), so closing the app or a crash loses nothing.
A new day starts at local midnight; day files older than 30 days are deleted.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

MAX_FILE = 20 * 1024 * 1024
MAX_TEXT = 60
MAX_LINE = 4096  # a real line is ~150 characters; anything far longer is damage
GAP = timedelta(seconds=30)  # no frames for this long (camera stopped, PC asleep): blocks end at the last frame
DAY_FILE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\.jsonl$")


@dataclass(frozen=True)
class Block:
    subject: str  # a place name, "Worker" or "Person 3"
    activity: str
    start: datetime
    end: datetime

    @property
    def seconds(self) -> float:
        return max(0.0, (self.end - self.start).total_seconds())


class DayLog:
    def __init__(self, folder: Path | None, clock: Callable[[], datetime] = datetime.now,
                 hold: float = 3.0, keep_days: int = 30) -> None:
        """``folder`` None keeps the day in memory only (used for video files)."""
        self.folder = folder
        self.clock = clock
        self.hold = timedelta(seconds=hold)
        self.keep_days = keep_days
        self.problem: str | None = None
        self._day: date = clock().date()
        self._closed: list[Block] = []
        self._open: dict[str, tuple[str, datetime]] = {}
        self._pending: dict[str, tuple[str, datetime]] = {}
        self._seen: dict[str, datetime] = {}  # subject -> last time it was reported
        self._last_update: datetime | None = None
        self._closed_totals: dict[str, dict[str, float]] = {}
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            self._prune()
            self._closed, self.problem = read_day(folder, self._day)
            for block in self._closed:
                self._count(block)

    # ------------------------------------------------------------------ reading
    @property
    def file(self) -> Path | None:
        return None if self.folder is None else self.folder / f"{self._day.isoformat()}.jsonl"

    def _running(self) -> list[Block]:
        now = self._last_update or self.clock()
        return [Block(s, a, start, max(now, start)) for s, (a, start) in self._open.items()]

    def blocks(self) -> list[Block]:
        """Today's blocks: finished ones in the order they ended, then the running ones."""
        return self._closed + self._running()

    def totals(self) -> dict[str, dict[str, float]]:
        out = {s: dict(per) for s, per in self._closed_totals.items()}
        for b in self._running():
            per = out.setdefault(b.subject, {})
            per[b.activity] = per.get(b.activity, 0.0) + b.seconds
        return out

    def _count(self, block: Block) -> None:
        per = self._closed_totals.setdefault(block.subject, {})
        per[block.activity] = per.get(block.activity, 0.0) + block.seconds

    # ------------------------------------------------------------------ writing
    def update(self, activities: dict[str, str]) -> None:
        """What every subject is doing now. A subject left out has gone: its block ends."""
        now = self.clock()
        if self._last_update is not None and (now - self._last_update > GAP or now < self._last_update):
            # Frames stopped (nothing is known about the gap), or the clock went back (summer time
            # ended): what was running ends at the last frame, and starts again from now.
            self._end_all(self._last_update)
        if now.date() != self._day:
            self._new_day(now.date())
        self._last_update = now
        for subject, activity in activities.items():
            self._seen[subject] = now
            current = self._open.get(subject)
            if current is None:
                self._open[subject] = (activity, now)
                self._pending.pop(subject, None)
            elif activity == current[0]:
                self._pending.pop(subject, None)
            else:
                candidate = self._pending.get(subject)
                if candidate is None or candidate[0] != activity:
                    self._pending[subject] = (activity, now)
                elif now - candidate[1] >= self.hold:
                    self._finish(subject, candidate[1])
                    self._open[subject] = (activity, candidate[1])
                    del self._pending[subject]
        # A subject gone for a moment (a missed detection) keeps its block; gone for longer, it ends
        # when it was last seen.
        for subject in [s for s in self._open if s not in activities and now - self._seen[s] >= self.hold]:
            self._finish(subject, self._seen[subject])
            del self._open[subject]
            self._pending.pop(subject, None)

    def close(self) -> None:
        """The source stopped: running blocks end at the last frame, not at the time of closing."""
        self._end_all(self._last_update or self.clock())

    def _end_all(self, end: datetime) -> None:
        for subject in list(self._open):
            self._finish(subject, end)
        self._open.clear()
        self._pending.clear()

    def delete_today(self) -> None:
        """Forget today: the file and what's in memory. Running activities start again from now."""
        now = self.clock()
        self._closed.clear()
        self._closed_totals.clear()
        self._open = {s: (a, now) for s, (a, _start) in self._open.items()}
        self._pending.clear()
        if self.file is not None:
            self.file.unlink(missing_ok=True)

    def _finish(self, subject: str, end: datetime) -> None:
        activity, start = self._open[subject]
        if end <= start:
            return
        block = Block(subject, activity, start, end)
        self._closed.append(block)
        self._count(block)
        if self.file is not None:
            line = json.dumps({"subject": subject, "activity": activity,
                               "start": start.isoformat(), "end": end.isoformat()}, ensure_ascii=False)
            try:
                with self.file.open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError as e:  # folder gone, disk full, file locked: keep the day in memory
                self.problem = (f"Today's activity couldn't be saved to {self.file.name} ({e.strerror or e}); "
                                "it is kept until you close the app.")

    def _new_day(self, day: date) -> None:
        midnight = datetime.combine(day, time())
        for subject in list(self._open):
            self._finish(subject, midnight)
        self._day = day
        self._closed = []
        self._closed_totals = {}
        self._open = {s: (a, midnight) for s, (a, _start) in self._open.items()}
        self._pending = {s: (a, max(t, midnight)) for s, (a, t) in self._pending.items()}
        if self.folder is not None:
            self._prune()

    # ------------------------------------------------------------------ files
    def _prune(self) -> None:
        oldest = self._day - timedelta(days=self.keep_days)
        for path in self.folder.iterdir():
            match = DAY_FILE.match(path.name)
            if not match or not path.is_file():
                continue
            try:
                day = date(*(int(g) for g in match.groups()))
            except ValueError:
                continue
            if day < oldest:
                path.unlink(missing_ok=True)


def read_day(folder: Path, day: date) -> tuple[list[Block], str | None]:
    """One day's finished blocks from its file, and a message if anything was skipped.

    Only reads: it makes no folder and deletes nothing, so the window can call it while the
    worker is writing.
    """
    path = folder / f"{day.isoformat()}.jsonl"
    try:
        if not path.is_file():
            return [], None
        if path.stat().st_size > MAX_FILE:
            return [], f"Today's activity file is too big and was ignored ({path.name})."
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return [], f"Today's activity file couldn't be read ({path.name})."
    next_midnight = datetime.combine(day + timedelta(days=1), time())
    blocks, bad = [], 0
    for line in lines:
        if not line.strip():
            continue
        block = _block_from(line)
        if block is None or block.start.date() != day or block.end > next_midnight:  # not this day's
            bad += 1
        else:
            blocks.append(block)
    return blocks, (f"{bad} damaged line(s) in today's activity file were skipped." if bad else None)


def _block_from(line: str) -> Block | None:
    if len(line) > MAX_LINE:
        return None
    try:
        data = json.loads(line)
        subject, activity = data["subject"], data["activity"]
        start, end = datetime.fromisoformat(data["start"]), datetime.fromisoformat(data["end"])
    except (ValueError, KeyError, TypeError, RecursionError):
        return None
    if not (isinstance(subject, str) and isinstance(activity, str)) or end < start:
        return None
    if not (0 < len(subject) <= MAX_TEXT and 0 < len(activity) <= MAX_TEXT) or start.tzinfo or end.tzinfo:
        return None
    return Block(subject, activity, start, end)
