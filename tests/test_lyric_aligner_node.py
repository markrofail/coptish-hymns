import json
import os
import subprocess
import sys

import numpy as np
import pytest
from aligner_helpers import sounds_of

from hymnstring.contracts import SyllableTimes, Voice
from hymnstring.harness import run_node
from hymnstring.nodes.lyric_aligner import NODE
from hymnstring.synth import random_hymn, random_settings, synthesise, write_wav


def sung_wav(tmp_path, seconds=4.0):
    seed = 3
    settings = random_settings(seed, len(random_hymn(seed).string.phrases)).model_copy(
        update={"sample_rate_hz": 16000, "noise_snr_db": None, "echo_rt60_s": None}
    )
    samples = synthesise(random_hymn(seed).string, settings).samples[: int(seconds * 16000)]
    path = tmp_path / "sung.wav"
    write_wav(path, samples, 16000)
    return path, len(samples) / 16000


def payload_for(path, seconds, *romanised):
    voice = Voice(path=str(path), sample_rate_hz=16000, duration_s=seconds, backend="bypass",
                  accompaniment_path=None)
    return {"voice": voice.model_dump(mode="json"), "sounds": sounds_of(*romanised).model_dump(mode="json")}


def run_cli(payload, tmp_path, models):
    source, target = tmp_path / "in.json", tmp_path / "out.json"
    source.write_text(json.dumps(payload))
    models.mkdir(exist_ok=True)
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.lyric_aligner", "--in", str(source), "--out", str(target)],
        capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "HYMNSTRING_MODELS": str(models)},
    )
    return done, target


def test_run_mms_on_synth(tmp_path, mms_weights):
    path, seconds = sung_wav(tmp_path)
    out = run_node(NODE, payload_for(path, seconds, "la", "ma", "na", "ya"))
    times = SyllableTimes.model_validate(out)
    assert len(times.syllables) == 4
    for span in (*times.syllables, *times.catch_all):
        assert 0 <= span.start_s < span.end_s <= seconds + 0.05
    for gap in times.catch_all:
        assert all(gap.end_s <= s.start_s or gap.start_s >= s.end_s for s in times.syllables)
    assert all(a.end_s == b.start_s for a, b in zip(times.syllables, times.syllables[1:]))
    # the clip is cut while the voice is still loud, so the held last vowel can take the whole closing span
    assert len(times.catch_all) in (1, 2)
    assert times.catch_all[0].start_s == 0.0


def test_text_too_long_exits_2(tmp_path):
    path, _ = sung_wav(tmp_path, 0.5)
    done, target = run_cli(payload_for(path, 0.5, *["la"] * 60), tmp_path, tmp_path / "empty")
    assert done.returncode == 2, done.stderr
    assert "lyric_aligner:" in done.stderr
    assert "needs at least" in done.stderr and "s of audio" in done.stderr
    assert "Traceback" not in done.stderr
    assert not target.exists()


def test_missing_weights_exits_2(tmp_path):
    path, seconds = sung_wav(tmp_path, 4.0)
    done, _ = run_cli(payload_for(path, seconds, "la", "ma", "na"), tmp_path, tmp_path / "empty")
    assert done.returncode == 2, done.stderr
    assert "python -m hymnstring.models fetch mms_fa" in done.stderr


def test_missing_recording_exits_2(tmp_path):
    done, _ = run_cli(payload_for(tmp_path / "gone.wav", 4.0, "la"), tmp_path, tmp_path / "empty")
    assert done.returncode == 2, done.stderr
    assert "lyric_aligner:" in done.stderr
