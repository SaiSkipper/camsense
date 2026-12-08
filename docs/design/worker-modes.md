# Design: worker modes for CamSense

Status: draft for approval, 2026-12-08. Reviewed once by a fresh reader; its questions are answered
below (marked "owner's decision") or settled by the author (marked "my call").

## Intent

CamSense today reads, for each person a camera sees: phone use, sleep, mood, posture and where
they look. The owner wants it to answer a different question: **what is each worker doing, and how
did their day go?** It has to work for real in a workplace (an office, a shop or a workshop) and
also look good as a portfolio project for remote-work job applications.

Two situations, so two modes:

- **One worker, close up.** A webcam on or near one person's desk (a laptop camera, a monitor
  camera). The face is big and clear.
- **Several workers, from far.** One fixed camera covering a room, a shop floor or a workshop, like
  a security camera. Faces are small, people move around, several are in view at once.

## Goals

1. A mode switch in the app: **One worker** / **Team (far camera)**. The current all-purpose view is
   replaced by these two; nothing it does well is lost (phone, sleep, posture, looking, events).
2. For each worker, a live **activity** (one word that answers "what are they doing?") plus the
   detail behind it.
3. **Places (zones):** the user draws named rectangles on the camera picture ("Desk 1", "Cashier",
   "Workbench"). A worker is identified by the place they belong to, not by their face.
4. A **day report**: per worker or place, how much of the time was spent in each activity, with a
   timeline. Shown in the app and saved as CSV (opens in Excel) plus a simple HTML page with a chart.
5. Runs for a full working day on a normal CPU without slowing down or growing memory.
6. Fix whatever is broken in the current app. The owner saw problems but hasn't described them
   yet; a hands-on test pass on camera and on video files is part of this work, every problem found
   is fixed or written down, and anything the owner describes later is added to that pass. (Already
   found and fixed: the crash when started from a folder with Arabic letters.)
7. Accuracy is measured, not claimed: numbers for each activity on labelled clips, in the README.

## Non-goals

- Recognising who someone is by their face. Identity comes only from places the user draws.
- Recording or storing video or pictures of workers. Frames stay in memory and are thrown away, as
  today. (Snapshot stays as a manual button.) The only automatic file is the day's activity times
  described under Report.
- Productivity scores, rankings of workers, or alerts sent to anyone.
- Network features: no cloud, no remote viewing, no accounts.
- A heavy action-recognition model (rejected below).

## Anti-goals (a failure even if it works)

- **Reading emotions of workers.** The EU AI Act (Article 5(1)(f), in force since February 2025)
  bans emotion recognition in the workplace. Mood is removed from both worker modes: not computed,
  not shown, not logged, not in reports.
- Monitoring people secretly. The app shows a clear notice that workers must be told they are being
  monitored, and the report header says the same.
- Any change that sends data off the computer, weakens the model checks, or brings back the
  MediaPipe usage logger (`mediapipe==0.10.33` stays pinned).

## Constraints

- Builds on the existing code: Python 3.12, PySide6, MediaPipe Tasks (face landmarker, pose
  landmarker full, EfficientDet-Lite0), the existing tracker, the pinned and hash-checked model
  downloads. No new model files unless they go through the same pinned-hash download.
- CPU only must be enough. Target at least 5 analysed frames a second in Team mode with up to 8
  people, and 15 in One worker mode, on the owner's Ryzen 7600X.
- Windows first (the owner's machine), but nothing Windows-only in the core.
- Security standards already set stay: pip-audit and bandit clean, no shell, fixed file names,
  user-chosen save locations only, the Arabic-folder fix kept.

## Approaches considered

1. **Extend CamSense with two modes (chosen).** Reuse the analyzer, tracker and UI; add the person
   detector for far cameras, places, activities and reports. One strong app instead of two thin
   ones; all the earlier accuracy and security work carries over.
2. **A new separate app for workers.** One more repo for the portfolio, but the core would be copied
   and every fix made twice. Rejected.
3. **A large video action-recognition model** (e.g. trained on Kinetics) to name actions like
   "typing" or "carrying". Needs a strong GPU and big downloads, and works poorly on a far camera
   with many small people. Rejected for now.

The owner picked approach 1.

## What is decided

### Activities

One worker mode (face visible most of the time):

| Activity | Rule (from existing readings) |
| --- | --- |
| Working | at the desk, awake, no phone, looking at the screen or down at the desk |
| On the phone | phone held, used or on a call (existing phone reading) |
| Asleep | eyes closed for longer than the slider setting (existing) |
| Drowsy | long blinks or yawns (existing) |
| Looking away | face turned away for a while |
| Away | nobody in view (or outside the desk place) for longer than a short grace time |

Team mode (bodies visible, faces small). Activities describe a worker's **place**:

| Activity | Rule |
| --- | --- |
| At their place | their worker is in the place, with no stronger reading below. Deliberately neutral: a far camera can't see typing or reading, so stillness at a place is never called idle (owner's decision) |
| Moving / busy | in the place and clearly moving body or arms |
| On the phone | phone found in or near the hand (detector on hand crops, existing) |
| With others | someone else is in or right next to the place for a while (talking or helping) |
| Lying down | lying posture in the place |
| Away from place | nobody in the place for longer than a short grace time |

"Asleep" is not claimed from far (eyes can't be seen). "Idle" is used only for people standing
still outside every place for a long time, and only in the shared-area counts, never against a
named worker (owner's decision). The thresholds (how long is "a while", how much movement is
"moving") are settings with sensible defaults, tuned on clips.

### People and identity

- One worker mode: the single most central, largest person is the worker. Others are ignored.
- Team mode: identity is the place, never the face or the body's look (my call, the doc's non-goal
  made strict). Nobody is followed across the room: a worker who leaves their place makes that
  place "Away from place"; out there they are just a person in view. This keeps the existing
  tracker good enough, since it only has to hold a person while they stay in one area.
- Two kinds of places (my call):
  - **Worker place** (desk, workbench, till): one named worker. A person whose body centre is
    inside it for most of the recent seconds is its worker; if two are inside, the one who has been
    there longer is the worker and the other makes it "With others".
  - **Shared area** (break area, counter, aisle): no worker; the report shows how many people were
    in it over time, and how long anyone stood idle there.
- People outside every place are counted as "in view" only. With no places drawn, people are
  numbered as today ("Person 1") and the report is per person while in view.
- Places are saved per camera in a small JSON file in the app's settings folder, and can be edited.

### Far-camera detection

The pose model alone misses small, far people. Team mode adds a person pass: EfficientDet-Lite0
already finds people (COCO class "person"); its allowlist gains "person". Each person box is cropped
(with margin), upscaled, and run through the pose landmarker, and through the phone check on the
hand areas. The face landmarker runs only where a face is big enough to be useful.

### Report

- Live: each worker card shows the current activity, time in each activity today, and a thin
  coloured timeline bar.
- Save: CSV (one row per worker per activity block: start, end, activity) and a self-contained HTML
  report (totals table and timeline chart, no external scripts or fonts), saved where the user
  chooses.
- **The day survives a restart** (owner's decision): the day's activity blocks (place or worker
  name, start, end, activity; no pictures, no face data) are written as they close to a small file
  in the app's own data folder, one file per day. On start the app picks up today's file. A new day
  starts at local midnight. The app shows where this file is and has a button to delete it; files
  older than 30 days are removed (my call).
- Video files: the report uses the video's own clock and stops at the end of the file instead of
  looping (my call), so a test clip gives a clean report.

### Privacy and notice

- A notice line under the video in both modes: workers must be told about the monitoring.
- Faces can be blurred in the view and in snapshots (existing toggle), on by default in Team mode.

## Left to the builder

- Exact thresholds and smoothing windows, tuned on test clips; defaults documented.
- How the mode switch and place drawing look, within the existing dark theme.
- How many frames to skip per model in Team mode to meet the speed target.
- Where the clips for accuracy measurement come from (public datasets with suitable licences, or
  clips recorded on the owner's machine with their consent), and how they are labelled.
- Internal structure (new modules for activities, places and reports are expected, keeping `core/`
  free of Qt).
