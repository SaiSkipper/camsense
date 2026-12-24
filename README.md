# CamSense

[![CI](https://github.com/SaiSkipper/camsense/actions/workflows/ci.yml/badge.svg)](https://github.com/SaiSkipper/camsense/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%E2%80%933.12-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-blue)

A desktop app that watches a camera (or a video file) and shows **what each worker is doing, and how
their day went**: at their place, busy, on the phone, asleep, away. It has two modes, one for a
camera close to one person's desk and one for a camera over a whole room, shop or workshop. It runs
entirely on your computer: no account, no cloud, no video recorded.

![CamSense in Team mode with three places](docs/team.png)

*Team mode, shown here with sample readings over a plain background.*

## Two modes

**One worker.** A webcam on or near one person's desk. The face is close, so the eyes and where
they look can be read.

| Activity | When |
| --- | --- |
| Working | at the desk, awake, no phone, looking at the screen or down at the desk |
| On the phone | a phone in the hand, in use, or held to the ear |
| Asleep / Drowsy | eyes shut longer than the "Asleep after" setting / long blinks or yawns |
| Looking away | face turned away from the screen for more than 5 seconds (a glance back under a second doesn't reset it) |
| Away | nobody in front of the camera for more than 5 seconds |

**Team.** One camera far away over several people. You drag a box over each desk, till or
workbench on the picture and name it ("Desk 1", "Till"). A worker is known only by their place:
nobody is recognised by their face or followed around the room. Places can also be **shared areas**
(a break room, a counter), where CamSense only counts people.

| Activity | When |
| --- | --- |
| At their place | the place's worker is there. Sitting still counts as this, never as "idle": a far camera can't see typing or reading |
| Moving / busy | at their place and clearly moving |
| On the phone | a phone found in or near their hand |
| With others | someone else at the place for more than 10 seconds |
| Lying down | lying posture at the place |
| Away from place | nobody at the place for more than 10 seconds |
| Shared area: empty / in use / idle | "idle" only when someone stands still there for over 2 minutes |

A far camera makes people small, so in Team mode an object detector first finds every person, and
the body model runs again on each one it missed. On 39 COCO photos with five or more people this
found **132 bodies instead of 63**.

## The day report

Each worker or place has a card with what they're doing now, a coloured timeline of the day, and
the time spent on each activity. **Save report** writes a web page (a totals table and a timeline
per worker) and a CSV that opens in Excel.

The day's activity times (place, start, end, activity: no pictures, no face data) are written as
they happen to one small file per day in `%LOCALAPPDATA%\CamSense\days`, so closing the app or a
crash loses nothing. A new day starts at midnight, files older than 30 days are deleted, and
**Delete today** removes today's file. A video file gets its own report from the video's clock and
never touches the real day.

**Tell people.** Workers must be told that a camera is monitoring them; the app says so on screen
and in every report. CamSense does not read emotions: reading workers' emotions is banned at work
in the EU (AI Act, Article 5(1)(f)).

![One worker mode](docs/one-worker.png)

## Features

- **Camera or video file**: pick any connected camera, or open an `.mp4 .mov .mkv .avi .webm .m4v .wmv`.
- **Places** are saved per camera, so a different camera or a video file starts with its own.
- **Mirror**, **Skeleton** (draws the body points), and **Blur faces** (pixelates faces; on by
  default in Team mode).
- **Event log** ("Person 2 fell asleep", "Person 1 picked up a phone"), saved as CSV if you want it.
- **Snapshot** (`Ctrl+S`) saves the picture with its labels to `Pictures\CamSense`.
- **Space** starts and stops the camera.
- Speed on a Ryzen 5 7600X CPU, no GPU: about 17 analysed frames per second in One worker mode and
  7 in Team mode with 13 people in view. Frames that arrive while the last one is still being
  analysed are skipped, so the picture never lags behind.

## Download for Windows

**[Download CamSense-windows.zip](https://github.com/SaiSkipper/camsense/releases/latest/download/CamSense-windows.zip)**,
extract it and start `CamSense.exe`. Python is not needed.
At the first start it downloads its three models (20 MB) from Google; after that it works offline.

The program is built from this code by [GitHub Actions](.github/workflows/release.yml), but it is not signed with a
paid certificate. Windows may warn about it, and Smart App Control refuses to start it. If so, use Python as below.

## Run it

Needs Python 3.10 to 3.12 (MediaPipe has no wheels for 3.13 yet).

```powershell
git clone https://github.com/SaiSkipper/camsense.git
cd camsense
py -3.12 -m venv .venv        # macOS / Linux: python3.12 -m venv .venv
.venv\Scripts\python -m pip install -e .
.venv\Scripts\python -m camsense
```

On macOS and Linux, write `.venv/bin/python` instead of `.venv\Scripts\python`.

On Ubuntu or Debian, MediaPipe and Qt also need a few system libraries:
`sudo apt install libgles2 libegl1 libgl1 libxkbcommon0`.

On first start the app downloads three Google MediaPipe models (about 20 MB, once) into
`%LOCALAPPDATA%\CamSense\models` (`~/.local/share/camsense/models` on Linux). Each file is checked
against a pinned SHA-256 fingerprint before it's used. To keep them somewhere else, set
`CAMSENSE_MODELS` to a folder.

## How it works

```
camera / video ──► FrameSource (Qt Multimedia)
                        │ newest frame only
                        ▼
                  AnalysisWorker (background thread)
                        │
          ┌─────────────┼──────────────────┐
          ▼             ▼                  ▼
   FaceLandmarker  PoseLandmarker   ObjectDetector
   (blendshapes)   (33 points;      (phones, full frame + hand crops;
                    + person crops   people in Team mode)
                    in Team mode)
          └─────────────┼──────────────────┘
                        ▼
        combine()  ── pairs faces, bodies and phones into people
                        ▼
        Tracker    ── keeps ids, smooths readings, measures movement, writes events
                        ▼
        WorkDay    ── places (who's where) ► activity rules ► day log (blocks, day file)
                        ▼
              VideoView + worker cards + event log ► report (HTML + CSV)
```

| Folder | What's inside |
| --- | --- |
| `src/camsense/core/` | Everything that isn't UI: model download and checks, the analyzer, the rules that turn landmarks into readings (`signals.py`), people matching, the tracker, places, activity rules, the day log and the report. No Qt here, so it's easy to test. |
| `src/camsense/ui/` | The PySide6 window, the video overlay, the camera/video source and the background worker. |
| `tests/` | Rules, tracker, places, activity and day-log tests on synthetic data, report escaping, model-download checks with a fake server, the window run offscreen, and (when the models are present) real-model tests. |

## Measured accuracy

Checked on still photos from the COCO 2017 validation set (labels taken from the photo captions and
boxes). Live video does better than single photos, because each reading is smoothed over many frames.

| Reading | Result |
| --- | --- |
| Phone in hand (96 photos with one, 96 without) | found in 55%, false alarm in 2% |
| Standing | 30 of 34 |
| Sitting | 24 of 29 |
| Lying down | 8 of 11 |

Phones are the weakest part: small or half-hidden phones are often missed, but when CamSense says
"phone" it is almost always right. Sleep couldn't be measured this way (photos of sleeping people
rarely show the eyes), so treat it as the roughest reading.

The activity rules (how long counts as "away", what counts as "busy") are covered by tests on
scripted sequences, but they have **not yet been scored on real workplace video**. Until they are,
treat the times in a report as a rough guide.

## Honest limits

These are estimates from the shape of a face and body, not facts about anyone. A person with their
eyes closed may just be resting them, and a still worker may be thinking hard. Phone detection needs
the phone to be at least partly visible. Lighting, distance and camera angle all matter, and a
large photo or painting of a person can be counted as a person. Please don't use the times to judge
or discipline anyone, and tell people when a camera is analysing them.

## Development

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m ruff check .
.venv\Scripts\python -m pytest -q
```

To include the real-model smoke test, point `CAMSENSE_MODELS` at a folder with the downloaded models.
`python scripts/screenshots.py` re-renders the images in `docs/`.

## License

MIT. The MediaPipe models are by Google, under the Apache License 2.0.
