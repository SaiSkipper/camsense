"""The saved report: a CSV for Excel and one self-contained HTML page."""

from __future__ import annotations

import csv
from datetime import datetime, timedelta
from pathlib import Path

from camsense.core.daylog import Block
from camsense.core.report import LABELS, NOTICE, write_csv, write_html

NINE = datetime(2026, 12, 8, 9, 0)


def blocks(*subjects: str) -> list[Block]:
    out = []
    for s in subjects:
        out.append(Block(s, "busy", NINE, NINE + timedelta(minutes=30)))
        out.append(Block(s, "phone", NINE + timedelta(minutes=30), NINE + timedelta(minutes=40)))
    return out


def rows(path: Path) -> list[list[str]]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_csv_has_one_row_per_block(tmp_path: Path):
    out = write_csv(blocks("Desk 1"), tmp_path / "r.csv")
    table = rows(out)
    assert table[0] == ["Worker or place", "Activity", "Start", "End", "Minutes"]
    assert table[1] == ["Desk 1", LABELS["busy"], "2026-12-08 09:00:00", "2026-12-08 09:30:00", "30.0"]
    assert len(table) == 3


def test_csv_cells_cannot_run_formulas(tmp_path: Path):
    names = ['=HYPERLINK("http://x")', "+1", "-1", "@SUM(A1)", "\tTab", "\rCR"]
    table = rows(write_csv(blocks(*names), tmp_path / "r.csv"))
    firsts = {row[0] for row in table[1:]}
    assert all(cell.startswith("'") for cell in firsts)


def test_html_escapes_names(tmp_path: Path):
    out = write_html(blocks("<script>alert(1)</script>", "Tom & Jerry"), tmp_path / "r.html", "Shop <floor>")
    page = out.read_text(encoding="utf-8")
    assert "&lt;script&gt;" in page and "<script" not in page.lower()
    assert "Tom &amp; Jerry" in page and "Shop &lt;floor&gt;" in page


def test_html_is_self_contained(tmp_path: Path):
    page = write_html(blocks("Desk 1"), tmp_path / "r.html", "Today").read_text(encoding="utf-8")
    assert "://" not in page and "src=" not in page and "<link" not in page
    assert NOTICE in page


def test_totals_add_up(tmp_path: Path):
    page = write_html(blocks("Desk 1"), tmp_path / "r.html", "Today").read_text(encoding="utf-8")
    assert "0:30:00" in page and "0:10:00" in page and "0:40:00" in page  # busy, phone, total


def test_empty_report_still_writes(tmp_path: Path):
    assert "No activity" in write_html([], tmp_path / "r.html", "Today").read_text(encoding="utf-8")
    assert rows(write_csv([], tmp_path / "r.csv")) == [["Worker or place", "Activity", "Start", "End", "Minutes"]]
