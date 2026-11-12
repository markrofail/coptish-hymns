import json
import os
import struct
import subprocess
import sys
import wave

import numpy as np
import pytest

from hymnstring.audio import load
from hymnstring.contracts import PitchTrack
from hymnstring.harness import ContractError, run_node
from hymnstring.nodes.pitch_contour import NODE, config
from hymnstring.nodes.pitch_contour.evaluate import PitchScore, evaluate, score_pitch
from hymnstring.synth import random_hymn, random_settings, synthesise, write_wav


def track_of(*f0, confidence=1.0):
    return PitchTrack(hop_s=0.01, f0_hz=tuple(f0), confidence=(confidence,) * len(f0), vibrato=())


def clean(rate):
    seed = 3
    settings = random_settings(seed, len(random_hymn(seed).string.phrases)).model_copy(
        update={"hop_s": 0.01, "sample_rate_hz": rate, "noise_snr_db": None, "echo_rt60_s": None}
    )
    return synthesise(random_hymn(seed).string, settings)


@pytest.fixture(scope="module")
def hymn16(tmp_path_factory, rmvpe_weights):
    path = tmp_path_factory.mktemp("hymn") / "hymn16.wav"
    sung = clean(16000)
    write_wav(path, sung.samples, 16000)
    return path, sung


@pytest.fixture
def quiet_wav(tmp_path):
    """A short WAV that needs no model."""
    path = tmp_path / "quiet.wav"
    write_wav(path, 0.3 * np.sin(2 * np.pi * 220 * np.arange(8000) / 16000), 16000)
    return path


def voice_json(path, rate=16000):
    return {"path": str(path), "sample_rate_hz": rate, "duration_s": 1.0, "backend": "bypass",
            "accompaniment_path": None}


def run_cli(payload, tmp_path, env=None):
    source = tmp_path / "voice.json"
    source.write_text(json.dumps(payload))
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.pitch_contour", "--in", str(source)],
        capture_output=True, text=True, encoding="utf-8", env=env,
    )


# -- the node


def test_node_on_a_synthetic_hymn(hymn16):
    path, sung = hymn16
    out = run_node(NODE, voice_json(path))
    track = PitchTrack.model_validate(out)

    assert len(track.f0_hz) == len(load(path, 16000)) // 160 + 1
    assert score_pitch(sung.truth.pitch_track, track).median_cents < 20


def test_44k_stereo_matches_the_16k_mono_track(hymn16, tmp_path):
    path16, _ = hymn16
    sung = clean(44100)
    mono = np.round(sung.samples / np.max(np.abs(sung.samples)) * 0.9 * 32767).astype("<i2")
    stereo = tmp_path / "stereo.wav"
    with wave.open(str(stereo), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(44100)
        out.writeframes(np.repeat(mono[:, None], 2, axis=1).tobytes())

    got = PitchTrack.model_validate(run_node(NODE, voice_json(stereo, 44100)))

    assert len(got.f0_hz) == len(load(stereo, 16000)) // 160 + 1
    truth = sung.truth.pitch_track
    base = PitchTrack.model_validate(run_node(NODE, voice_json(path16)))
    assert abs(score_pitch(truth, got).median_cents - score_pitch(truth, base).median_cents) < 1


def test_an_unbuilt_backend_is_refused(quiet_wav, monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "crepe")
    with pytest.raises(ContractError, match="crepe backend isn't built in version 1; use rmvpe"):
        run_node(NODE, voice_json(quiet_wav))


def test_cli_prints_a_pitch_track(hymn16, tmp_path):
    done = run_cli(voice_json(hymn16[0]), tmp_path)

    assert done.returncode == 0, done.stderr
    PitchTrack.model_validate(json.loads(done.stdout))


def test_cli_exits_2_for_a_missing_file(tmp_path):
    done = run_cli(voice_json(tmp_path / "nope.wav"), tmp_path)

    assert done.returncode == 2
    assert "pitch_contour" in done.stderr and "Traceback" not in done.stderr


def test_cli_exits_2_for_text_given_as_audio(tmp_path):
    text = tmp_path / "words.wav"
    text.write_text("not audio at all")

    done = run_cli(voice_json(text), tmp_path)

    assert done.returncode == 2
    assert "Traceback" not in done.stderr


def test_cli_exits_2_naming_the_fetch_command_when_weights_are_missing(quiet_wav, tmp_path):
    empty = tmp_path / "models"
    empty.mkdir()

    done = run_cli(voice_json(quiet_wav), tmp_path, env={**os.environ, "HYMNSTRING_MODELS": str(empty)})

    assert done.returncode == 2
    assert "python -m hymnstring.models fetch rmvpe" in done.stderr
    assert "Traceback" not in done.stderr


def test_cli_exits_2_for_weights_of_the_right_size_that_will_not_load(quiet_wav, tmp_path):
    from hymnstring.models import RMVPE

    models = tmp_path / "models"
    weights = models / RMVPE.relative_path
    weights.parent.mkdir(parents=True)
    with weights.open("wb") as handle:
        handle.truncate(RMVPE.size)  # sparse: all zeros, so not a valid graph

    done = run_cli(voice_json(quiet_wav), tmp_path, env={**os.environ, "HYMNSTRING_MODELS": str(models)})

    assert done.returncode == 2
    assert "python -m hymnstring.models fetch rmvpe" in done.stderr and str(weights) in done.stderr
    assert "Traceback" not in done.stderr


def test_cli_exits_2_for_a_float_wav_with_nan(tmp_path):
    path = tmp_path / "nan.wav"
    samples = np.full(1600, 0.1, dtype="<f4")
    samples[10] = np.nan
    data = samples.tobytes()
    header = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, 16000, 64000, 4, 32)
              + b"data" + struct.pack("<I", len(data)))
    path.write_bytes(header + data)

    done = run_cli(voice_json(path), tmp_path)

    assert done.returncode == 2
    assert "not finite" in done.stderr and "Traceback" not in done.stderr


# -- score_pitch, with no model


def test_score_pitch_by_hand():
    cents = lambda c: 100 * 2 ** (c / 1200)
    truth = track_of(100, 100, 100, None, None, 100)
    got = track_of(cents(10), cents(-30), None, cents(5), None, cents(20))
    score = score_pitch(truth, got)

    assert score.frames == 3  # frame 2 is silent in got, frame 3 in truth
    assert score.median_cents == pytest.approx(20)
    assert score.p90_cents == pytest.approx(28)
    assert score.voiced_recall == pytest.approx(3 / 4)
    assert score.voiced_false_alarm == pytest.approx(1 / 2)


def test_score_pitch_with_nothing_voiced_in_both():
    score = score_pitch(track_of(100, None), track_of(None, 100))

    assert score.frames == 0 and np.isnan(score.median_cents)
    assert isinstance(score, PitchScore)


# -- Done when, on a small held-out sample


def test_done_when_on_24_held_out_seeds(rmvpe_weights):
    pitch, vibrato = evaluate(range(1000, 1024))

    assert pitch.median_cents < 20
    assert vibrato.recall >= 0.9
    assert vibrato.false_alarm_rate < 0.05
