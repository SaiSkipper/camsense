# Worker Modes Implementation Plan

**Goal:** Turn CamSense into a workplace activity monitor with two modes (One worker close up,
Team on a far camera), named places, per-worker activities, and a day report that survives restarts.

**Architecture:** Detection stays in `core/analyzer.py` (gains a Team pass: person boxes, then pose on
each crop). A new deep module `core/workday.py` takes the tracker's `PersonState`s each frame and
returns a `WorkSnapshot` (activity and totals per worker or place); behind it sit `places.py`
(places and who occupies them), `activity.py` (the rules) and `daylog.py` (activity blocks, the day
file, midnight). `report.py` writes CSV and HTML. The UI only renders snapshots and edits places.

**Tech Stack:** Python 3.12, PySide6 6.10, MediaPipe Tasks 0.10.33 (pinned), numpy, pytest, ruff, bandit.

**Spec:** `docs/design/worker-modes.md` (approved 2026-12-08). Read it before any task.

## Global Constraints

- `mediapipe==0.10.33` stays pinned; no new model files; no network code outside `core/models.py`.
- `core/` imports no Qt.
- Mood/emotion is removed everywhere: not computed, shown, logged or reported.
- No face recognition, no re-identification by looks: a Team worker is identified only by a place.
- No video or pictures saved automatically. The only automatic file is the day file:
  `%LOCALAPPDATA%\CamSense\days\YYYY-MM-DD.jsonl` (activity blocks only), kept 30 days.
- Places file: `%LOCALAPPDATA%\CamSense\places.json`, keyed per camera.
- A new day starts at local midnight. Video files use the video's own clock, play once, and write
  no day file (in-memory day only).
- Speed: at least 5 analysed frames/s in Team mode with up to 8 people; 15 in One worker mode.
- Notice text (both modes, and report header): "Workers must be told that this camera is monitoring them."
- Face blur is on by default in Team mode.
- **No commits:** the owner commits; each task
  ends with a checkpoint (tests + ruff) instead.
- Arabic folder names must keep working (cwd and model paths); bandit and pip-audit stay clean.

## Review Focus

1. **A place name with spreadsheet or HTML code in it** (`=HYPERLINK(...)`, `<script>`): the CSV cell
   is neutralised with a leading `'` and the HTML shows the text escaped. Test in Task 8.
2. **Someone standing on the edge of a place or flickering in detection**: the report must not fill
   with hundreds of one-second blocks; a change only counts after it held 3 s. Tests in Tasks 5 and 7.
3. **The app left running across midnight**: blocks are cut at midnight and the new day goes to a new
   file. Test in Task 7.
4. **A corrupt, huge or hand-edited `places.json` or day file**: the app starts, skips what is bad and
   says so, never crashes. Tests in Tasks 5 and 7.
5. **A different camera or a video file after drawing places**: places belong to the camera they were
   drawn on, stored in 0..1 coordinates, so they survive resolution changes and don't leak to other
   cameras. Test in Task 5.

---

### Task 1: Remove mood

**Files:**
- Modify: `src/camsense/core/signals.py` (delete `expression`, `Baseline`, `emotion_scores`, `emotion`)
- Modify: `src/camsense/core/tracker.py` (drop `emotion`, `mood_candidate`, `baseline`, "happy" totals, mood events)
- Modify: `src/camsense/ui/labels.py`, `src/camsense/ui/main_window.py`, `src/camsense/ui/video.py` (drop mood rows/chips)
- Modify: `tests/test_core.py`, `tests/test_ui.py`; `README.md` (mood lines and the "Smiling" accuracy row)

**Interfaces:**
- Produces: `PersonState` without `emotion`; `totals` keys are only `"phone"` and `"asleep"`;
  `Event.kind` no longer uses `"mood"`.

- [ ] **Step 1:** Add `test_no_mood_anywhere`: `PersonState` has no `emotion` field, and
  `grep -ri "emotion\|mood\|happy" src` finds nothing (run the search inside the test with `pathlib`
  over `src/camsense/**/*.py`).
- [ ] **Step 2:** Run `pytest tests/test_core.py -q`. Expected: the new test FAILS.
- [ ] **Step 3:** Remove the code listed above and the tests that only covered mood.
- [ ] **Step 4:** Run `pytest -q` and `ruff check .`. Expected: all pass, ruff clean.

### Task 2: Movement per person

**Files:** Modify `src/camsense/core/tracker.py`; Test `tests/test_core.py`

**Interfaces:**
- Produces: `PersonState.motion: float`: how much the shoulders, elbows and wrists moved, in body
  heights per second, smoothed over about 2 s (exponential, `alpha = min(1, dt / 2.0)`). 0 with no
  pose. Constants in `tracker.py`: `MOTION_POINTS = (11, 12, 13, 14, 15, 16)`.

- [ ] **Step 1:** Tests `test_still_body_has_no_motion` (the same `STANDING` pose fed 30 times at
  0.1 s steps → `motion < 0.02`) and `test_moving_arms_show_motion` (wrists shifted by 0.03 each
  0.1 s step for 3 s → `motion > 0.15`).
- [ ] **Step 2:** Run them. Expected: FAIL (`PersonState` has no `motion`).
- [ ] **Step 3:** Implement in `Track.update`: mean displacement of the `MOTION_POINTS` visible
  (≥ 0.5) in both this and the previous pose, divided by pose box height and `dt`; ignore steps with
  `dt == 0`.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 3: Team detection in the analyzer

**Files:** Modify `src/camsense/core/analyzer.py`, `src/camsense/core/types.py`; Test `tests/test_analyzer.py`

**Interfaces:**
- Produces: `Analyzer(model_dir: Path, max_people: int = 4, phone_every: int = 2, team: bool = False)`.
  In team mode `max_people` defaults to 8 when the caller passes `team=True` without it.
  `FrameObs.person_boxes: list[Box]` (people found by the object detector, score ≥ 0.40).
- Produces: `_from_crop(points: list[Point], region: Box) -> list[Point]` (maps crop-relative 0..1
  points back to the frame).

- [ ] **Step 1:** Tests `test_points_from_a_crop_map_back` (`_from_crop([Point(0.5, 0.5)], Box(0.2, 0.4, 0.6, 0.8))`
  → `Point(0.4, 0.6)`), and with real models `test_team_mode_finds_no_one_in_an_empty_room`
  (`Analyzer(FOLDER, team=True).analyze(grey frame, 0)` → `person_boxes == []` and `poses == []`).
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3:** Implement. Team mode: detector allowlist `[PHONE, "person"]`, `max_results=25`;
  phones keep threshold 0.30, people need 0.40. A second pose landmarker in IMAGE mode with
  `num_poses=1` runs on each person box (expanded 15%, upscaled so its height is at least 256 px)
  that no full-frame pose already covers (`iou > 0.5`), largest first, up to `max_people`. Phone
  hand-crops run for every pose (not just the first 2) in team mode. Solo mode behaves exactly as now.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS. Then time 50 frames of a COCO multi-person photo
  (`scratchpad` COCO set, any image with ≥ 5 people) in team mode; record frames/s in the task notes.
  Expected ≥ 5. If lower, analyse the full frame for phones every 3rd frame and crops every 2nd.

### Task 4: Frame time from the source, videos play once

**Files:** Modify `src/camsense/ui/source.py`, `src/camsense/ui/worker.py`, `src/camsense/ui/main_window.py`; Test `tests/test_ui.py`

**Interfaces:**
- Produces: `FrameSource.frame = Signal(QImage, float)`: seconds since the source started (camera:
  `time.monotonic()` difference; file: `QVideoFrame.startTime() / 1e6`).
  `FrameSource.finished = Signal()` when a file reaches its end (`setLoops(1)`, on `EndOfMedia`).
  `FrameSource.is_file: bool`.
- Produces: `AnalysisWorker.process(image: QImage, seconds: float)` uses `seconds` as `now`.

- [ ] **Step 1:** Test `test_worker_uses_the_time_it_is_given`: a worker with a fake analyzer
  (object with `analyze(rgb, ts)` returning `FrameObs()`); call `process(img, 12.5)` and check the
  analyzer saw `ts == 12500`.
- [ ] **Step 2:** Run it. Expected: FAIL (signature).
- [ ] **Step 3:** Implement; the window shows "Video finished" and stops when `finished` fires.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 5: Places

**Files:** Create `src/camsense/core/places.py`; Test `tests/test_places.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Place: name: str; box: Box; kind: str  # "worker" | "shared"
  def load_places(path: Path, camera: str) -> tuple[list[Place], str | None]  # places, problem text
  def save_places(path: Path, camera: str, places: list[Place]) -> None
  @dataclass
  class PlaceView: place: Place; worker: PersonState | None; others: list[PersonState]
  class Occupancy:
      def __init__(self, places: list[Place], enter_after: float = 2.0, leave_after: float = 5.0)
      def update(self, people: list[PersonState], now: float) -> list[PlaceView]
  ```
- A person is inside a place when their box centre is inside it. They become an occupant after
  `enter_after` s inside and stop after `leave_after` s outside (no flicker). Of several occupants of
  a worker place, the one who became occupant first is `worker`; the rest are `others`. Shared areas
  have `worker = None` and all occupants in `others`. Names: stripped, 1-40 chars, unique.
  `places.json`: `{"<camera>": [{"name", "kind", "box": [x1, y1, x2, y2]}]}`; files over 1 MB, bad
  JSON or bad entries are skipped with a problem text; boxes are clipped to 0..1 and must be at
  least 0.02 wide and high. Writes go to a temp file then replace.

- [ ] **Step 1:** Tests:
  - `test_places_round_trip_per_camera` (save for "cam-a", load "cam-a" → same; load "cam-b" → `[]`).
  - `test_bad_places_file_is_skipped` (garbage bytes → `([], "...")`; a 2 MB file → `([], "...")`).
  - `test_worker_needs_two_seconds_inside` (person inside from t=0: no worker at t=1.5, worker at t=2.5).
  - `test_edge_flicker_keeps_the_worker` (inside/outside alternating every 0.5 s for 20 s after
    becoming worker → still worker).
  - `test_first_in_is_the_worker` (A enters at 0, B at 1 → at 5, `worker.id == A`, `others == [B]`).
  - `test_shared_area_has_no_worker`.
- [ ] **Step 2:** Run `pytest tests/test_places.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run it again. Expected: PASS.

### Task 6: Activity rules

**Files:** Create `src/camsense/core/activity.py`; Test `tests/test_activity.py`

**Interfaces:**
- Consumes: `PersonState` (Tasks 1-2), `PlaceView` (Task 5).
- Produces:
  ```python
  SOLO = ("working", "phone", "asleep", "drowsy", "looking_away", "away")
  TEAM = ("at_place", "busy", "phone", "with_others", "lying", "away")
  SHARED = ("empty", "in_use", "idle")
  class SoloJudge:
      def update(self, person: PersonState | None, now: float) -> str
  class TeamJudge:
      def update(self, views: list[PlaceView], now: float) -> dict[str, str]  # place name -> activity
  def person_activity(person: PersonState) -> str  # Team mode with no places: phone > lying > busy > "in_view"
  ```
- Solo priority: `away` (no person for > 5 s) > `asleep` > `phone` > `drowsy` > `looking_away`
  (looking "away" for > 5 s) > `working`.
- Team priority per worker place: `away` (no worker for > 10 s) > `phone` > `lying` > `with_others`
  (someone in `others` for > 10 s) > `busy` (`motion > 0.15`) > `at_place`. Shared area: `empty`,
  `idle` (anyone standing with `motion < 0.05` for > 120 s), else `in_use`. Constants at module top.

- [ ] **Step 1:** One test per rule and one per priority clash, for example
  `test_phone_beats_busy`, `test_still_worker_is_at_place_not_idle` (worker still for 30 min →
  `at_place`), `test_away_after_ten_seconds`, `test_idle_only_in_shared_areas`.
- [ ] **Step 2:** Run. Expected: FAIL (module missing).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.

### Task 7: Day log

**Files:** Create `src/camsense/core/daylog.py`; Test `tests/test_daylog.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class Block: subject: str; activity: str; start: datetime; end: datetime
  class DayLog:
      def __init__(self, folder: Path | None, clock: Callable[[], datetime] = datetime.now,
                   hold: float = 3.0, keep_days: int = 30)   # folder None = memory only (video files)
      def update(self, activities: dict[str, str]) -> None
      def blocks(self) -> list[Block]                       # today's, closed and open
      def totals(self) -> dict[str, dict[str, float]]       # subject -> activity -> seconds
      @property
      def file(self) -> Path | None
      problem: str | None                                   # what was skipped when loading
      def delete_today(self) -> None
      def close(self) -> None
  ```
- A change of activity counts only after it held `hold` s; the block boundary is when the change
  started. A subject missing from `activities` closes its block. Closed blocks are appended to the
  day file as JSON lines `{"subject","activity","start","end"}` (ISO times). On start, today's file is
  loaded (bad lines skipped, file over 20 MB ignored, `problem` set) and files older than `keep_days`
  named `YYYY-MM-DD.jsonl` are deleted; other files in the folder are never touched. At midnight
  open blocks end at 00:00 and continue in the new day's file.

- [ ] **Step 1:** Tests with a fake clock:
  - `test_short_flicker_is_ignored` (A "busy" for 2 s inside a long "at_place" → one block).
  - `test_blocks_survive_a_restart` (log, close, new `DayLog` on same folder → same `blocks()`).
  - `test_midnight_splits_blocks` (23:59:00 → 00:01:00 → two files, block ends at 00:00).
  - `test_old_files_are_pruned_and_others_kept` (a 40-day-old day file goes, `notes.txt` stays).
  - `test_bad_lines_are_skipped`.
  - `test_memory_only_writes_nothing` (`folder=None`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.

### Task 8: Report files

**Files:** Create `src/camsense/core/report.py`; Test `tests/test_report.py`

**Interfaces:**
- Consumes: `Block` (Task 7).
- Produces: `LABELS: dict[str, str]` (activity → English label: "Working", "On the phone", "Asleep",
  "Drowsy", "Looking away", "Away", "At their place", "Moving / busy", "With others", "Lying down",
  "Away from place", "Empty", "In use", "Idle", "In view");
  `write_csv(blocks: list[Block], path: Path) -> Path` (columns: worker or place, activity, start,
  end, minutes; UTF-8 with BOM);
  `write_html(blocks: list[Block], path: Path, title: str) -> Path` (one self-contained file: totals
  table and an inline SVG timeline per subject; no `<script>`, no external URLs; the notice text from
  Global Constraints in the header).

- [ ] **Step 1:** Tests `test_csv_cells_cannot_run_formulas` (subject `=HYPERLINK("x")` → cell starts
  with `'`; same for `+ - @`), `test_html_escapes_names` (subject `<script>x</script>` → `&lt;script&gt;`
  present, `<script` absent), `test_html_has_no_external_links` (no `http`), `test_totals_add_up`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with `csv` and `html.escape`.
- [ ] **Step 4:** Run. Expected: PASS.

### Task 9: Workday: the one interface the UI uses

**Files:** Create `src/camsense/core/workday.py`; Modify `src/camsense/core/__init__.py`, `src/camsense/ui/worker.py`; Test `tests/test_workday.py`

**Interfaces:**
- Consumes: Tasks 5-8.
- Produces:
  ```python
  @dataclass
  class WorkSnapshot:
      mode: str                                   # "solo" | "team"
      activities: dict[str, str]                  # subject -> activity
      totals: dict[str, dict[str, float]]
      blocks: list[Block]                         # today's, for timelines
      people_at: dict[int, str]                   # track id -> place name (for the overlay)
  class WorkDay:
      def __init__(self, mode: str, places: list[Place], log: DayLog)
      def update(self, people: list[PersonState], now: float) -> WorkSnapshot
      def set_places(self, places: list[Place]) -> None
      def close(self) -> None
  ```
  Solo subject is "Worker". Team with places: one subject per place; without places: "Person N".
- `AnalysisWorker`: `set_mode(team: bool)` (rebuilds the analyzer), `set_places(list)`, and
  `result = Signal(QImage, list, list, float, object)` whose last value is the `WorkSnapshot`.

- [ ] **Step 1:** Tests `test_solo_day_runs_end_to_end` (a scripted list of `PersonState`s → snapshot
  activities and totals as expected), `test_team_with_two_places`, `test_team_without_places_numbers_people`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement and wire into the worker.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 10: Window: modes, cards, notice

**Files:** Modify `src/camsense/ui/main_window.py`, `src/camsense/ui/labels.py`, `src/camsense/ui/video.py`; Test `tests/test_ui.py`

**Interfaces:**
- Consumes: `WorkSnapshot`, `LABELS`.
- A two-button switch in the header: "One worker" / "Team". Each subject gets a card: name, current
  activity (big), time in each activity today, and a thin timeline bar of today's blocks coloured by
  activity. Team mode turns face blur on (the user can turn it off). The notice text sits under the
  video in both modes. The header subtitle reads "What each worker is doing, and how their day went.
  All on this computer."

- [ ] **Step 1:** Tests `test_mode_switch_changes_cards` and `test_team_mode_blurs_faces_by_default`
  (offscreen window, feed a fake snapshot through `_on_result`).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement within the existing theme (`ui/theme.py`).
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 11: Drawing places

**Files:** Modify `src/camsense/ui/video.py`, `src/camsense/ui/main_window.py`; Create `src/camsense/ui/place_dialog.py`; Test `tests/test_ui.py`

**Interfaces:**
- `VideoView.set_places(places: list[Place])` draws them (worker places solid, shared dashed, name on
  top). `VideoView.start_drawing()`; dragging emits `place_drawn = Signal(object)` with a `Box` in 0..1
  frame coordinates (letterbox removed). `PlaceDialog.ask(parent, box) -> Place | None` (name field,
  kind choice, OK disabled while the name is invalid or taken).
- Side panel "Places" list with Add and Delete. Camera key: `"camera:" + device.id().toHex()`; files:
  `"file:" + path.name`. Saved with `save_places` to `%LOCALAPPDATA%\CamSense\places.json`; a load
  problem is shown in the toast.

- [ ] **Step 1:** Tests `test_drawn_box_is_in_frame_coordinates` (view 1000x500 showing a 16:9 frame:
  a drag across the full picture area → `Box(0, 0, 1, 1)` within 0.01) and `test_places_saved_per_camera`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 12: Report and day-file controls

**Files:** Modify `src/camsense/ui/main_window.py`; Test `tests/test_ui.py`

- "Save report" asks for an `.html` path and writes the `.html` and a `.csv` with the same name next
  to it, then shows them in Explorer (existing `_reveal`). A small line shows "Today's activity is
  kept on this computer" with the day-file folder and a "Delete today" button that asks first.
  The `DayLog.problem` text, if any, appears in the toast at start.

- [ ] **Step 1:** Tests `test_save_report_writes_both_files` (monkeypatch the file dialog to a
  `tmp_path` file) and `test_delete_today_asks_first` (monkeypatch the question to "No" → file kept).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.

### Task 13: Hands-on test pass

No new code unless a problem is found; every problem found gets a failing test first, then a fix.

- [ ] **Step 1:** Run the app from the Arabic working folder. Check, on the webcam and on two video
  files: start/stop, switch camera, open a file while a camera runs, both modes, draw/delete places,
  every toggle, resize to small and to full screen, save report, delete today, restart and see the
  day continue.
- [ ] **Step 2:** Team mode for 30 minutes on a looping file (temporarily): memory must not keep
  growing (Task Manager or `psutil` sample every minute; growth under 50 MB), frames/s stays ≥ 5.
- [ ] **Step 3:** Write the findings into the task notes: each fixed with its test, or listed as known.

### Task 14: Accuracy and docs

**Files:** Modify `README.md`, `SECURITY.md`, `docs/*.png` (via `scripts/screenshots.py`); scratch tools in the scratchpad only.

- [ ] **Step 1:** Team detection: on the COCO multi-person photos already in the scratchpad, count
  people with a pose before and after Task 3 (person boxes with area ≥ 0.5% of the frame as truth).
- [ ] **Step 2:** Activities: score Solo and Team rules on clips (public clips with licences that
  allow it, or short clips the owner records with consent), one label per 5 s; report per-activity
  accuracy and the number of clips. Write the numbers honestly, including weak ones.
- [ ] **Step 3:** Update README (what the two modes read, the accuracy table, the notice, privacy:
  the day file and how to delete it) and SECURITY (day file contents and location, place-name
  escaping in reports). Regenerate screenshots.
- [ ] **Step 4:** Final checks: `pytest -q`, `ruff check .`, `bandit -q -r src`, `pip-audit`, a search
  for tool or vendor names that don't belong in the repo (expect nothing). Relaunch the app for the owner.
