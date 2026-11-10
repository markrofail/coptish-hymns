"""Reading audio files through ffmpeg."""

import subprocess
import wave

import numpy as np
import pytest

from hymnstring.audio import AudioError, AudioInfo, load, probe
from hymnstring.audio import files
from hymnstring.synth.voice import write_wav

RATE = 44100


def _sine(seconds=1.5, hz=220.0, rate=RATE):
    t = np.arange(round(seconds * rate)) / rate
    return 0.5 * np.sin(2 * np.pi * hz * t)


def _stereo(path, left, right, rate=RATE):
    pcm = np.stack([left, right], axis=1)
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(rate)
        out.writeframes(np.round(pcm * 32767).astype("<i2").tobytes())


@pytest.fixture
def sine_wav(tmp_path):
    path = tmp_path / "sine.wav"
    write_wav(path, _sine(), RATE)
    return path


def test_probe_mono_wav(sine_wav):
    info = probe(sine_wav)
    assert isinstance(info, AudioInfo)
    assert (info.sample_rate_hz, info.channels) == (44100, 1)
    assert info.duration_s == pytest.approx(1.5, abs=0.01)


def test_probe_stereo_and_flac(tmp_path, sine_wav):
    x = _sine()
    stereo = tmp_path / "st.wav"
    _stereo(stereo, x, x)
    assert probe(stereo).channels == 2
    flac = tmp_path / "out.flac"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(sine_wav), str(flac)], check=True)
    a, b = probe(sine_wav), probe(flac)
    assert b.sample_rate_hz == a.sample_rate_hz
    assert b.duration_s == pytest.approx(a.duration_s, abs=0.01)


def test_load_resamples(sine_wav):
    y = load(sine_wav, 16000)
    assert y.dtype == np.float32 and y.ndim == 1
    assert abs(len(y) - round(1.5 * 16000)) <= 1
    assert np.max(np.abs(y)) <= 1.0
    spectrum = np.abs(np.fft.rfft(y))
    assert np.argmax(spectrum) * 16000 / len(y) == pytest.approx(220, abs=2)


def test_load_downmixes(tmp_path):
    x = _sine() * 0.9
    path = tmp_path / "anti.wav"
    _stereo(path, x, -x)
    y = load(path, RATE)
    assert len(y) > 0 and np.max(np.abs(y)) < 1e-4


def test_awkward_path(tmp_path):
    path = tmp_path / "-odd name ⲁ.wav"
    write_wav(path, _sine(0.5), RATE)
    assert probe(path).sample_rate_hz == RATE
    assert abs(len(load(path, RATE)) - RATE // 2) <= 1


@pytest.mark.parametrize("make", ["missing", "empty", "text"])
@pytest.mark.parametrize("call", ["probe", "load"])
def test_bad_files_name_the_path(tmp_path, make, call):
    path = tmp_path / f"bad-{make}.wav"
    if make == "empty":
        path.write_bytes(b"")
    elif make == "text":
        path.write_text("this is not audio\n")
    with pytest.raises(AudioError, match=path.name):
        probe(path) if call == "probe" else load(path, 16000)


def test_ffmpeg_missing(monkeypatch, sine_wav):
    monkeypatch.setattr(files.shutil, "which", lambda name: None)
    with pytest.raises(AudioError, match="brew install ffmpeg"):
        probe(sine_wav)
    with pytest.raises(AudioError, match="brew install ffmpeg"):
        load(sine_wav, 16000)


def test_file_without_audio_stream(tmp_path):
    path = tmp_path / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=1",
                    "-an", str(path)], check=True)
    with pytest.raises(AudioError, match=path.name):
        probe(path)
    with pytest.raises(AudioError, match=path.name):
        load(path, 16000)
