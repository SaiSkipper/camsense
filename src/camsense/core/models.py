"""The three MediaPipe models CamSense uses: where they come from, and checking them.

They're downloaded once from Google's official model storage over HTTPS. Each file must match
the size limit and the SHA-256 fingerprint pinned below, so a tampered or wrong file is never
loaded.
"""

from __future__ import annotations

import hashlib
import os
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

_BASE = "https://storage.googleapis.com/mediapipe-models/"


@dataclass(frozen=True)
class Model:
    file: str
    url: str
    sha256: str
    size: int  # bytes
    what: str


MODELS: tuple[Model, ...] = (
    Model("face_landmarker.task", _BASE + "face_landmarker/face_landmarker/float16/1/face_landmarker.task",
          "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff", 3_758_596,
          "face points and expressions"),
    Model("pose_landmarker_full.task", _BASE + "pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task",
          "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1", 9_398_198,
          "body points"),
    Model("efficientdet_lite0.tflite", _BASE + "object_detector/efficientdet_lite0/float16/1/efficientdet_lite0.tflite",
          "4b59100025bea1235a84c1038879a6cccc9f6c49f5e41144e91e74d99e780993", 7_254_339,
          "objects (phones)"),
)
TOTAL_SIZE = sum(m.size for m in MODELS)


class ModelError(Exception):
    """A download or check that failed, with a message fit to show the user."""


def default_dir() -> Path:
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
        return root / "CamSense" / "models"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "camsense" / "models"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def is_valid(model: Model, folder: Path) -> bool:
    path = folder / model.file
    return path.is_file() and path.stat().st_size == model.size and sha256_of(path) == model.sha256


def missing(folder: Path) -> list[Model]:
    return [m for m in MODELS if not is_valid(m, folder)]


def download(folder: Path, progress: Callable[[int, int], None] | None = None,
             cancelled: Callable[[], bool] | None = None, opener=urllib.request.urlopen) -> None:
    """Fetch every missing model. ``progress(done_bytes, total_bytes)`` is called as it goes."""
    folder.mkdir(parents=True, exist_ok=True)
    todo = missing(folder)
    total = sum(m.size for m in todo)
    done = 0
    for model in todo:
        if not model.url.startswith("https://"):
            raise ModelError("Refusing to download over an insecure connection.")
        part = folder / (model.file + ".part")
        digest = hashlib.sha256()
        received = 0
        try:
            with opener(model.url, timeout=30) as response, part.open("wb") as out:
                while chunk := response.read(1 << 16):
                    if cancelled and cancelled():
                        raise ModelError("Download cancelled.")
                    received += len(chunk)
                    if received > model.size:
                        raise ModelError(f"{model.file} is bigger than expected, so it was not kept.")
                    digest.update(chunk)
                    out.write(chunk)
                    if progress:
                        progress(done + received, total)
        except ModelError:
            part.unlink(missing_ok=True)
            raise
        except OSError as e:
            part.unlink(missing_ok=True)
            raise ModelError(f"Couldn't download {model.file}. Check the internet connection. ({e})") from None
        if received != model.size or digest.hexdigest() != model.sha256:
            part.unlink(missing_ok=True)
            raise ModelError(f"{model.file} didn't match its fingerprint, so it was not kept. Try again.")
        os.replace(part, folder / model.file)
        done += model.size
