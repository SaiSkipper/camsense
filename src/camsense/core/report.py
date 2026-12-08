"""The day report: a CSV that opens in Excel, and one self-contained HTML page with a timeline.

Names come from the user (place names), so they are treated as untrusted: a CSV cell can't start
a formula, and the HTML escapes everything and loads nothing from anywhere.
"""

from __future__ import annotations

import csv
from datetime import datetime
from html import escape
from pathlib import Path

from .daylog import Block

NOTICE = "Workers must be told that this camera is monitoring them."

LABELS = {
    "working": "Working", "phone": "On the phone", "asleep": "Asleep", "drowsy": "Drowsy",
    "looking_away": "Looking away", "away": "Away", "at_place": "At their place", "busy": "Moving / busy",
    "with_others": "With others", "lying": "Lying down", "empty": "Empty", "in_use": "In use", "idle": "Idle",
    "in_view": "In view",
}
COLORS = {
    "working": "#3DDC97", "at_place": "#3DDC97", "busy": "#7C8CFF", "in_use": "#7C8CFF", "in_view": "#7C8CFF",
    "phone": "#4FD1E8", "with_others": "#C792EA", "asleep": "#FFB454", "drowsy": "#FFD58A", "lying": "#FFB454",
    "idle": "#FFB454", "looking_away": "#9AA4BF", "away": "#3A4257", "empty": "#3A4257",
}
HEADER = ["Worker or place", "Activity", "Start", "End", "Minutes"]
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def label(activity: str) -> str:
    return LABELS.get(activity, activity)


def duration(seconds: float) -> str:
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}"


def _cell(text: str) -> str:
    """Text Excel won't run as a formula."""
    return "'" + text if text.startswith(_FORMULA_START) else text


def write_csv(blocks: list[Block], path: Path) -> Path:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for b in sorted(blocks, key=lambda b: (b.start, b.subject)):
            writer.writerow([_cell(b.subject), _cell(label(b.activity)), f"{b.start:%Y-%m-%d %H:%M:%S}",
                             f"{b.end:%Y-%m-%d %H:%M:%S}", f"{b.seconds / 60:.1f}"])
    return path


def totals(blocks: list[Block]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for b in blocks:
        per = out.setdefault(b.subject, {})
        per[b.activity] = per.get(b.activity, 0.0) + b.seconds
    return out


def _timeline(blocks: list[Block], first: datetime, span: float) -> str:
    width, height = 900, 18
    rects = []
    for b in blocks:
        x = (b.start - first).total_seconds() / span * width
        w = max(b.seconds / span * width, 0.5)
        tip = escape(f"{label(b.activity)} {b.start:%H:%M}-{b.end:%H:%M}")
        rects.append(f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="{height}" '
                     f'fill="{COLORS.get(b.activity, "#9AA4BF")}"><title>{tip}</title></rect>')
    return (f'<svg viewBox="0 0 {width} {height}" width="100%" height="{height}" role="img" '
            f'preserveAspectRatio="none">{"".join(rects)}</svg>')


def write_html(blocks: list[Block], path: Path, title: str) -> Path:
    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; style-src 'unsafe-inline'\">",
        f"<title>{escape(title)}</title><style>",
        "body{font-family:Segoe UI,Arial,sans-serif;background:#0f1220;color:#e7e9f3;margin:32px;max-width:1000px}",
        "h1{font-size:22px;margin:0 0 4px}.note{color:#9aa4bf;font-size:13px;margin:0 0 24px}",
        "h2{font-size:16px;margin:28px 0 8px}table{border-collapse:collapse;width:100%;font-size:14px}",
        "td,th{padding:6px 10px;border-bottom:1px solid #262c40;text-align:left}th{color:#9aa4bf;font-weight:600}",
        "td.n{text-align:right;font-variant-numeric:tabular-nums}.dot{display:inline-block;width:10px;height:10px;"
        "border-radius:2px;margin-right:8px}.axis{display:flex;justify-content:space-between;color:#9aa4bf;font-size:12px}",
        "</style></head><body>",
        f"<h1>{escape(title)}</h1><p class='note'>{escape(NOTICE)} Times are estimates from a camera, "
        "not proof of what anyone did.</p>",
    ]
    if not blocks:
        parts.append("<p>No activity was recorded.</p></body></html>")
        path.write_text("".join(parts), encoding="utf-8")
        return path
    first = min(b.start for b in blocks)
    last = max(b.end for b in blocks)
    span = max((last - first).total_seconds(), 1.0)
    for subject, per in totals(blocks).items():
        mine = [b for b in blocks if b.subject == subject]
        parts.append(f"<h2>{escape(subject)}</h2>{_timeline(mine, first, span)}")
        parts.append(f"<div class='axis'><span>{first:%H:%M}</span><span>{last:%H:%M}</span></div>")
        parts.append("<table><tr><th>Activity</th><th class='n'>Time</th><th class='n'>Share</th></tr>")
        whole = sum(per.values()) or 1.0
        for activity, seconds in sorted(per.items(), key=lambda kv: -kv[1]):
            color = COLORS.get(activity, "#9AA4BF")
            parts.append(f"<tr><td><span class='dot' style='background:{color}'></span>{escape(label(activity))}</td>"
                         f"<td class='n'>{duration(seconds)}</td><td class='n'>{seconds / whole:.0%}</td></tr>")
        parts.append(f"<tr><th>Total</th><th class='n'>{duration(sum(per.values()))}</th><th></th></tr></table>")
    parts.append("</body></html>")
    path.write_text("".join(parts), encoding="utf-8")
    return path
