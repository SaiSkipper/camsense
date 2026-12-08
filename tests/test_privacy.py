"""CamSense promises that nothing leaves the computer. These tests keep that true."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src" / "camsense"


def test_the_vision_library_has_no_usage_uploader():
    # mediapipe 0.10.35 started shipping Google's "Clearcut" usage logger, which phones home to
    # play.googleapis.com while the models run. CamSense pins a release without it; this test fails
    # if an upgrade brings it back.
    mediapipe = pytest.importorskip("mediapipe")
    root = Path(mediapipe.__file__).parent
    binaries = [p for p in root.rglob("*") if p.suffix.lower() in (".dll", ".pyd", ".so", ".dylib")]
    assert binaries
    offenders = [p.name for p in binaries if b"play.googleapis.com/log" in p.read_bytes()]
    assert not offenders, f"usage logging found in {offenders}"


def test_only_the_model_download_touches_the_network():
    network = re.compile(r"\b(?:urllib|http\.client|requests|socket|QNetwork\w*|urlopen)\b")
    users = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if network.search(p.read_text(encoding="utf-8")))
    assert users == ["core/models.py"]


def test_model_addresses_are_fixed_https_on_google_storage():
    from camsense.core.models import MODELS

    for model in MODELS:
        assert model.url.startswith("https://storage.googleapis.com/mediapipe-models/")
        assert re.fullmatch(r"[0-9a-f]{64}", model.sha256)
