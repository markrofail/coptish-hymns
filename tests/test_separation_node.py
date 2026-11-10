import json
import subprocess
import sys

import numpy as np
import pytest

from hymnstring.harness import run_node
from hymnstring.nodes.separation import NODE
from hymnstring.synth.voice import write_wav

RATE = 44100


@pytest.fixture
def wav(tmp_path):
    path = tmp_path / "hymn.wav"
    t = np.arange(int(RATE * 1.5)) / RATE
    write_wav(path, np.sin(2 * np.pi * 220 * t), RATE)
    return path


def run_cli(payload):
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.separation"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def test_bypass_passes_the_recording_through_as_the_voice(wav):
    voice = run_node(NODE, {"recording": {"path": str(wav)}, "backend": "bypass"})

    assert voice["path"] == str(wav)
    assert voice["sample_rate_hz"] == 44100
    assert abs(voice["duration_s"] - 1.5) < 0.01
    assert voice["backend"] == "bypass"
    assert voice["accompaniment_path"] is None


def test_bypass_leaves_the_audio_file_unchanged(wav):
    before = wav.read_bytes()

    run_node(NODE, {"recording": {"path": str(wav)}, "backend": "bypass"})

    assert wav.read_bytes() == before


def test_the_default_backend_is_bypass(wav):
    voice = run_node(NODE, {"recording": {"path": str(wav)}})

    assert voice["backend"] == "bypass"


def test_an_unbuilt_backend_exits_2_naming_it_and_bypass(wav):
    done = run_cli({"recording": {"path": str(wav)}, "backend": "demucs"})

    assert done.returncode == 2
    assert "demucs" in done.stderr and "bypass" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_missing_recording_exits_2_naming_the_file(tmp_path):
    missing = tmp_path / "nothing.wav"

    done = run_cli({"recording": {"path": str(missing)}})

    assert done.returncode == 2
    assert "nothing.wav" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_text_file_exits_2_without_a_traceback(tmp_path):
    text = tmp_path / "notes.txt"
    text.write_text("not audio")

    done = run_cli({"recording": {"path": str(text)}})

    assert done.returncode == 2
    assert "notes.txt" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_relative_path_passes_through_unchanged(wav):
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.separation"],
        input=json.dumps({"recording": {"path": "hymn.wav"}}),
        capture_output=True, text=True, encoding="utf-8", cwd=wav.parent,
        env={**__import__("os").environ, "PYTHONPATH": str(__import__("pathlib").Path(__file__).resolve().parents[1])},
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["path"] == "hymn.wav"
