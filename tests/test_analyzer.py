"""The real models on generated frames. Skipped until the models are downloaded
(run the app once, or set CAMSENSE_MODELS to a folder holding them)."""

import os
import time
from pathlib import Path

import numpy as np
import pytest

from camsense.core import models

FOLDER = Path(os.environ.get("CAMSENSE_MODELS") or models.default_dir())
needs_models = pytest.mark.skipif(bool(models.missing(FOLDER)), reason="MediaPipe models not downloaded")


@pytest.fixture(scope="module")
def analyzer():
    from camsense.core.analyzer import Analyzer

    a = Analyzer(FOLDER)
    yield a
    a.close()


@needs_models
def test_an_empty_room_has_nobody(analyzer):
    frame = analyzer.analyze(np.full((480, 640, 3), 90, np.uint8), 0)
    assert frame.faces == [] and frame.poses == []
    assert frame.aspect == pytest.approx(640 / 480)


@needs_models
def test_it_keeps_up_with_a_live_camera(analyzer):
    rng = np.random.default_rng(1)
    start = time.perf_counter()
    for i in range(10):
        analyzer.analyze(rng.integers(0, 255, (480, 640, 3), dtype=np.uint8), 100 + i * 33)
    assert (time.perf_counter() - start) / 10 < 0.25  # comfortably more than 4 frames a second on a CPU


@needs_models
def test_timestamps_that_go_backwards_are_fixed(analyzer):
    blank = np.zeros((360, 640, 3), np.uint8)
    analyzer.analyze(blank, 10_000)
    analyzer.analyze(blank, 5)  # MediaPipe would raise; the analyzer keeps time moving forward


@needs_models
def test_it_starts_from_folders_with_arabic_names(tmp_path):
    # MediaPipe used to abort the whole process when the working folder (or the model folder)
    # had non-ASCII letters, so run it in a child process: a crash there fails the test, not pytest.
    import shutil
    import subprocess
    import sys

    workdir = tmp_path / "المستندات"
    model_dir = tmp_path / "نماذج"
    workdir.mkdir()
    model_dir.mkdir()
    for m in models.MODELS:
        shutil.copy(FOLDER / m.file, model_dir / m.file)
    code = (
        "import sys, numpy as np; from pathlib import Path; from camsense.core.analyzer import Analyzer; "
        "a = Analyzer(Path(sys.argv[1])); a.analyze(np.zeros((240, 320, 3), np.uint8), 0); print('ok')"
    )
    run = subprocess.run(  # noqa: S603 (fixed command: this Python and our own code)
        [sys.executable, "-c", code, str(model_dir)], cwd=workdir, capture_output=True, text=True, timeout=120,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    assert run.stdout.strip().endswith("ok")


def test_points_from_a_crop_map_back():
    from camsense.core.analyzer import _from_crop
    from camsense.core.types import Box, Point

    (p,) = _from_crop([Point(0.5, 0.5, 0.9)], Box(0.2, 0.4, 0.6, 0.8))
    assert (p.x, p.y, p.visibility) == pytest.approx((0.4, 0.6, 0.9))


@needs_models
def test_team_mode_finds_no_one_in_an_empty_room():
    from camsense.core.analyzer import Analyzer

    a = Analyzer(FOLDER, team=True)
    try:
        frame = a.analyze(np.full((480, 640, 3), 90, np.uint8), 0)
    finally:
        a.close()
    assert frame.person_boxes == [] and frame.poses == []
