import json
import subprocess
import sys

import numpy as np
import pytest
from onset_helpers import sung

from hymnstring.contracts import NoteStarts, OnsetsInput, SyllableTimes, Voice
from hymnstring.contracts.audio import SyllableTime
from hymnstring.harness import ContractError
from hymnstring.nodes.note_onsets import NODE, run
from hymnstring.nodes.note_onsets.evaluate import evaluate
from hymnstring.nodes.pitch_contour import run as pitch_run
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.synth import random_hymn, synthesise, write_wav


def voice_of(path, seconds):
    return Voice(path=str(path), sample_rate_hz=16000, duration_s=seconds, backend="bypass",
                 accompaniment_path=None)


def run_cli(payload, tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload))
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.note_onsets", "--in", str(source)],
        capture_output=True, text=True, encoding="utf-8",
    )


def test_node_on_a_synthetic_hymn(rmvpe_weights, tmp_path):
    seed = 3
    settings = conditions(seed).model_copy(
        update={"sample_rate_hz": 16000, "noise_snr_db": None, "echo_rt60_s": None})
    out = synthesise(random_hymn(seed).string, settings)
    path = tmp_path / "hymn.wav"
    write_wav(path, out.samples, 16000)
    voice = voice_of(path, len(out.samples) / 16000)
    track = pitch_run(voice)
    given = OnsetsInput(voice=voice, pitch_track=track, syllable_times=out.truth.syllable_times)
    source = tmp_path / "input.json"
    source.write_text(given.model_dump_json())

    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.note_onsets", "--in", str(source)],
                          capture_output=True, text=True, encoding="utf-8")

    assert done.returncode == 0, done.stderr
    got = NoteStarts.model_validate(json.loads(done.stdout))
    starts = [n for n in got.notes if n.cause == "syllable_start"]
    assert len(starts) == len(out.truth.syllable_times.syllables)


def test_track_must_fit_the_voice(tmp_path):
    path = tmp_path / "six.wav"
    write_wav(path, 0.3 * np.sin(2 * np.pi * 220 * np.arange(96000) / 16000), 16000)
    track = {"hop_s": 0.01, "f0_hz": [None] * 300, "confidence": [0.0] * 300, "vibrato": []}
    times = {"syllables": [{"start_s": 0.0, "end_s": 1.0, "syllable_index": 0, "confidence": 1.0}],
             "catch_all": []}

    done = run_cli({"voice": voice_of(path, 6.0).model_dump(mode="json"), "pitch_track": track,
                    "syllable_times": times}, tmp_path)

    assert done.returncode == 2
    assert "pitch track covers" in done.stderr and "Traceback" not in done.stderr


def test_syllables_may_not_run_past_the_track(tmp_path):
    path = tmp_path / "one.wav"
    write_wav(path, 0.3 * np.sin(2 * np.pi * 220 * np.arange(16000) / 16000), 16000)
    track = {"hop_s": 0.01, "f0_hz": [None] * 100, "confidence": [0.0] * 100, "vibrato": []}
    times = {"syllables": [{"start_s": 0.0, "end_s": 3.0, "syllable_index": 0, "confidence": 1.0}],
             "catch_all": []}
    given = {"voice": voice_of(path, 1.0).model_dump(mode="json"), "pitch_track": track,
             "syllable_times": times}

    with pytest.raises(ContractError, match="syllable times run to 3.00 s but the pitch track covers 1.00 s"):
        NODE.run(OnsetsInput.model_validate(given))
    done = run_cli(given, tmp_path)
    assert done.returncode == 2 and "Traceback" not in done.stderr


def test_other_hop(tmp_path):
    samples, truth = sung("p1 ltr: a:4 !^ 4", hop_s=0.02)
    path = tmp_path / "hop.wav"
    write_wav(path, samples, 16000)
    given = OnsetsInput(voice=voice_of(path, len(samples) / 16000), pitch_track=truth.pitch_track,
                        syllable_times=truth.syllable_times)

    got = run(given)

    [change] = [n for n in got.notes if n.cause == "pitch_change"]
    assert abs(change.start_s - 1.0) <= 0.04


def test_missing_audio_exits_2(tmp_path):
    track = {"hop_s": 0.01, "f0_hz": [None] * 100, "confidence": [0.0] * 100, "vibrato": []}
    times = {"syllables": [], "catch_all": []}

    done = run_cli({"voice": voice_of(tmp_path / "nope.wav", 1.0).model_dump(mode="json"),
                    "pitch_track": track, "syllable_times": times}, tmp_path)

    assert done.returncode == 2
    assert "note_onsets" in done.stderr and "Traceback" not in done.stderr


def test_done_when_on_24_held_out_seeds(rmvpe_weights):
    inside, _, _ = evaluate(range(1000, 1024))

    assert inside.f1 >= 0.9
