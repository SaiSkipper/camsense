# Security

## Reporting a problem

Please open a [private security advisory](https://github.com/SaiSkipper/camsense/security/advisories/new)
instead of a public issue. I'll reply as soon as I can.

## What CamSense does to stay safe

- **The camera never leaves your computer.** Frames are analysed in memory and thrown away. No video
  or picture is recorded, uploaded or saved unless you press Snapshot, and then only to the place you see.
- **One small file per day, and nothing else, is written on its own**: `%LOCALAPPDATA%\CamSense\days\YYYY-MM-DD.jsonl`,
  holding only place names, activity words and times (no pictures, no face data, no identities).
  Files older than 30 days are deleted, only files with that exact name pattern are ever deleted, and "Delete today" removes today's. Damaged or oversized files (over 20 MB) are skipped,
  never trusted, and lines that don't belong to that day are skipped. Places are kept in `places.json` next to it
  (names and boxes only; over 1 MB, invalid or non-finite entries are ignored, and at most 50 places per camera are
  loaded), written to a temp file first so a crash can't leave it half-written. A `places.json` that can't be read
  is moved aside to `places.json.bad` before the next save, never silently overwritten.
- **Names are shown as plain text.** Place names and messages never go through Qt's rich-text
  (HTML) rendering, so a name can't load an image or change the layout.
- **Reports can't carry code.** Place names are typed by the user, so in the CSV a cell can't start
  with `= + - @` (Excel formulas) and in the HTML report everything is escaped. The report has no
  scripts, loads nothing from the internet, and has a Content-Security-Policy that blocks all loading.
- **No emotion reading and no face recognition.** Mood detection was removed (emotion recognition at
  work is banned in the EU under the AI Act, Article 5(1)(f)). Team mode knows a worker only by the
  place drawn for them.
- **One download, locked down.** The only network access is the first-run model download: three
  fixed HTTPS addresses on `storage.googleapis.com`. Each file has a size cap and a pinned SHA-256
  fingerprint; a file that doesn't match is deleted and never loaded. The fingerprints are checked
  again every time the app starts, so a model swapped on disk is caught too.
- **Downloads can't land somewhere else.** Files are written to a `.part` file in the models folder and
  renamed only after the check passes. Their names are fixed in the code, never taken from the server.
- **Only video files are opened** (`.mp4 .mov .mkv .avi .webm .m4v .wmv`), and they are decoded by
  Qt's bundled FFmpeg in software mode.
- **No shell.** The one external command (showing a saved file in Explorer) is started with an argument
  list, so nothing in a file name can run.
- **No usage logging.** MediaPipe 0.10.35 ships a Google usage logger that phones home to
  `play.googleapis.com`. CamSense pins `mediapipe==0.10.33`, which makes no network connections
  (checked with a connection watcher while analysing video), and a test fails if the logger shows up
  in the installed MediaPipe files.
- **Dependencies are pinned** where it matters and watched by Dependabot. `pip-audit` reports no known
  vulnerabilities and `bandit` reports no issues.
