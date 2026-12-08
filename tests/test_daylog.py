"""The day's activity blocks: holding changes, the day file, restarts and midnight."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from camsense.core.daylog import Block, DayLog


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def tick(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


NINE = datetime(2026, 12, 8, 9, 0, 0)


def feed(log: DayLog, clock: Clock, subject: str, activity: str, seconds: float, step: float = 0.5) -> None:
    for _ in range(int(seconds / step)):
        log.update({subject: activity})
        clock.tick(step)


def test_short_flicker_is_ignored(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "at_place", 60)
    feed(log, clock, "Desk 1", "busy", 2)
    feed(log, clock, "Desk 1", "at_place", 60)
    assert [b.activity for b in log.blocks()] == ["at_place"]


def test_a_held_change_starts_when_it_began(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "at_place", 60)
    feed(log, clock, "Desk 1", "phone", 30)
    blocks = log.blocks()
    assert [b.activity for b in blocks] == ["at_place", "phone"]
    assert blocks[1].start == NINE + timedelta(seconds=60)
    assert log.totals()["Desk 1"]["phone"] > 29


def test_blocks_survive_a_restart(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "at_place", 60)
    feed(log, clock, "Desk 1", "phone", 30)
    log.close()
    before = log.blocks()
    again = DayLog(tmp_path, clock)
    assert again.blocks() == before
    assert again.problem is None


def test_midnight_splits_blocks(tmp_path: Path):
    clock = Clock(datetime(2026, 12, 8, 23, 59, 0))
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "busy", 120)  # until 00:01
    midnight = datetime(2026, 12, 9)
    assert log.blocks() == [Block("Desk 1", "busy", midnight, clock.now - timedelta(seconds=0.5))]  # to the last frame
    assert (tmp_path / "2026-12-08.jsonl").exists()
    yesterday = DayLog(tmp_path, Clock(datetime(2026, 12, 8, 23, 59, 30)))
    assert yesterday.blocks()[0].end == midnight
    log.close()
    assert (tmp_path / "2026-12-09.jsonl").exists()


def test_old_files_are_pruned_and_others_kept(tmp_path: Path):
    (tmp_path / "2026-10-01.jsonl").write_text("", encoding="utf-8")  # 68 days old
    (tmp_path / "2026-12-01.jsonl").write_text("", encoding="utf-8")  # a week old
    (tmp_path / "notes.txt").write_text("mine", encoding="utf-8")
    DayLog(tmp_path, Clock(NINE))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-12-01.jsonl", "notes.txt"]


def test_bad_lines_are_skipped(tmp_path: Path):
    good = '{"subject": "Desk 1", "activity": "busy", "start": "2026-12-08T08:00:00", "end": "2026-12-08T08:10:00"}'
    (tmp_path / "2026-12-08.jsonl").write_text(
        "\n".join([good, "not json", '{"subject": 5}', '{"subject": "x", "activity": "busy", "start": "bad", "end": "x"}']),
        encoding="utf-8")
    log = DayLog(tmp_path, Clock(NINE))
    assert [b.activity for b in log.blocks()] == ["busy"]
    assert log.problem


def test_huge_day_file_is_ignored(tmp_path: Path):
    (tmp_path / "2026-12-08.jsonl").write_bytes(b" " * (21 * 1024 * 1024))
    log = DayLog(tmp_path, Clock(NINE))
    assert log.blocks() == [] and log.problem


def test_memory_only_writes_nothing(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(None, clock)
    feed(log, clock, "Worker", "working", 30)
    log.close()
    assert log.file is None and log.blocks()
    assert list(tmp_path.iterdir()) == []


def test_delete_today(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "busy", 30)
    feed(log, clock, "Desk 1", "phone", 30)
    log.delete_today()
    assert not (tmp_path / "2026-12-08.jsonl").exists()
    assert sum(b.end > b.start for b in log.blocks()) <= 1


def test_a_subject_that_goes_missing_is_closed(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Person 1", "busy", 30)
    log.update({})
    assert log.blocks()[0].end == NINE + timedelta(seconds=30)


# ------------------------------------------------------------------ review fixes
def test_a_gap_in_frames_ends_blocks_when_frames_stopped(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Worker", "working", 60)  # 09:00 - 09:01
    last = clock.now - timedelta(seconds=0.5)
    clock.tick(3600)  # camera off for lunch
    feed(log, clock, "Worker", "working", 30)
    blocks = log.blocks()
    assert blocks[0].end == last
    assert blocks[1].start >= NINE + timedelta(hours=1)
    assert log.totals()["Worker"]["working"] < 95


def test_close_ends_at_the_last_frame(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Worker", "working", 60)
    last = clock.now - timedelta(seconds=0.5)
    clock.tick(3600)
    log.close()
    assert log.blocks()[0].end == last


def test_a_gap_over_midnight_keeps_yesterday_short(tmp_path: Path):
    clock = Clock(datetime(2026, 12, 8, 17, 0))
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "busy", 60)
    clock.now = datetime(2026, 12, 9, 9, 0)
    feed(log, clock, "Desk 1", "busy", 30)
    yesterday = DayLog(tmp_path, Clock(datetime(2026, 12, 8, 23, 0)))
    assert [b.end.hour for b in yesterday.blocks()] == [17]
    assert log.blocks()[0].start == datetime(2026, 12, 9, 9, 0)


def test_a_subject_missing_for_a_moment_keeps_its_block(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    for i in range(600):  # 60 s at 10 fps, missed one frame in four
        log.update({} if i % 4 == 3 else {"Person 1": "busy"})
        clock.tick(0.1)
    assert len(log.blocks()) == 1


def test_damaged_deeply_nested_line_is_skipped(tmp_path: Path):
    (tmp_path / "2026-12-08.jsonl").write_text("[" * 5000 + "\n" + "x" * 10000, encoding="utf-8")
    log = DayLog(tmp_path, Clock(NINE))
    assert log.blocks() == [] and log.problem


def test_a_day_file_that_cannot_be_written_keeps_the_day_in_memory(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    log.file.mkdir()  # a folder where the file should be: every write fails
    feed(log, clock, "Desk 1", "busy", 10)
    feed(log, clock, "Desk 1", "phone", 10)
    assert [b.activity for b in log.blocks()] == ["busy", "phone"]
    assert log.problem and "saved" in log.problem


def test_read_day_only_reads(tmp_path: Path):
    from camsense.core.daylog import read_day

    missing = tmp_path / "nothing-here"
    assert read_day(missing, NINE.date()) == ([], None)
    assert not missing.exists()
    old = tmp_path / "2020-01-01.jsonl"
    old.write_text("", encoding="utf-8")
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "busy", 10)
    log.close()
    old.write_text("", encoding="utf-8")  # DayLog pruned it; read_day must not
    blocks, problem = read_day(tmp_path, NINE.date())
    assert [b.activity for b in blocks] == ["busy"] and problem is None
    assert old.exists()


def test_clocks_going_back_keep_the_block(tmp_path: Path):
    clock = Clock(NINE)
    log = DayLog(tmp_path, clock)
    feed(log, clock, "Desk 1", "busy", 10)
    clock.now -= timedelta(hours=1)  # summer time ends
    feed(log, clock, "Desk 1", "busy", 5)
    log.close()
    assert sum(b.seconds for b in log.blocks()) >= 14


def test_blocks_from_another_day_are_skipped(tmp_path: Path):
    good = '{"subject": "Desk 1", "activity": "busy", "start": "2026-12-08T09:00:00", "end": "2026-12-08T09:10:00"}'
    old = '{"subject": "Desk 1", "activity": "busy", "start": "2020-01-01T09:00:00", "end": "2026-12-08T09:10:00"}'
    (tmp_path / "2026-12-08.jsonl").write_text(good + "\n" + old + "\n", encoding="utf-8")
    log = DayLog(tmp_path, Clock(NINE))
    assert len(log.blocks()) == 1 and log.problem
