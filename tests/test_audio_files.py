"""Reading audio files through ffmpeg."""

import struct
import subprocess
import sys
import threading
import time
import wave

import numpy as np
import pytest

from hymnstring.audio import AudioError, AudioInfo, decoded_duration, load, probe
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


@pytest.mark.parametrize("call", ["probe", "load", "decoded_duration"])
def test_ffmpeg_missing(monkeypatch, sine_wav, call):
    monkeypatch.setattr(files.shutil, "which", lambda name: None)
    run = {"probe": probe, "load": lambda p: load(p, 16000), "decoded_duration": decoded_duration}[call]
    with pytest.raises(AudioError, match="brew install ffmpeg"):
        run(sine_wav)


def test_long_stderr_does_not_stall_decoded_duration(monkeypatch, sine_wav):
    child = "import sys; sys.stderr.write('x' * 300000); sys.stdout.buffer.write(bytes(32000))"
    monkeypatch.setattr(files, "_decode_command", lambda resolved, rate: [sys.executable, "-c", child])
    result = []
    thread = threading.Thread(target=lambda: result.append(decoded_duration(sine_wav)), daemon=True)
    thread.start()
    thread.join(10)
    assert not thread.is_alive(), "decoded_duration stalled on a long stderr"
    assert result == [1.0]


def test_interrupt_kills_ffmpeg(monkeypatch, sine_wav):
    # The child ignores a closed pipe and gives up only after 6 s, so only a kill ends it sooner.
    child = ("import sys, time\nend = time.time() + 6\nwhile time.time() < end:\n"
             "    try: sys.stdout.buffer.write(bytes(65536)); sys.stdout.buffer.flush()\n"
             "    except OSError: time.sleep(0.05)")
    monkeypatch.setattr(files, "_decode_command", lambda resolved, rate: [sys.executable, "-c", child])
    started = []

    class Interrupting:
        def __init__(self, stream):
            self.stream, self.calls = stream, 0

        def read(self, size):
            self.calls += 1
            if self.calls == 2:
                raise KeyboardInterrupt
            return self.stream.read(size)

        def close(self):
            self.stream.close()

    class Popen(subprocess.Popen):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.stdout = Interrupting(self.stdout)
            started.append(self)

    monkeypatch.setattr(files.subprocess, "Popen", Popen)
    try:
        begun = time.monotonic()
        with pytest.raises(KeyboardInterrupt):
            decoded_duration(sine_wav)
        assert len(started) == 1 and started[0].poll() is not None
        assert time.monotonic() - begun < 4, "ffmpeg was waited for, not killed"
    finally:
        for process in started:
            if process.poll() is None:
                process.kill()
                process.wait()


def test_file_without_audio_stream(tmp_path):
    path = tmp_path / "silent.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=16x16:d=1",
                    "-an", str(path)], check=True)
    with pytest.raises(AudioError, match=path.name):
        load(path, 16000)
    with pytest.raises(AudioError, match=r"no audio stream$"):
        probe(path)


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


def _has_encoder(name):
    out = subprocess.run(["ffmpeg", "-encoders"], capture_output=True, text=True).stdout
    return name in out


def _peak_hz(y, rate):
    return np.argmax(np.abs(np.fft.rfft(y))) * rate / len(y)


def test_load_reads_the_stream_probe_reads(tmp_path):
    path = tmp_path / "two.mp4"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=2:sample_rate=44100",
            "-f", "lavfi", "-i", "sine=f=300:d=2:sample_rate=44100",
            "-map", "0:a", "-map", "1:a", "-ac:a:0", "1", "-ac:a:1", "2",
            "-c:a", "aac", "-disposition:a:1", "default", "-disposition:a:0", "0", path)
    assert probe(path).channels == 1
    y = load(path, 16000)
    assert _peak_hz(y, 16000) == pytest.approx(220, abs=2)


def test_video_longer_than_audio(tmp_path):
    path = tmp_path / "long-video.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=64x64:d=12:r=10",
            "-f", "lavfi", "-i", "sine=f=220:d=10:sample_rate=44100",
            "-c:v", "mpeg4", "-c:a", "aac", path)
    assert probe(path).duration_s == pytest.approx(10, abs=0.2)
    assert decoded_duration(path) == pytest.approx(10, abs=0.05)
    from hymnstring.harness import run_node
    from hymnstring.nodes.separation import NODE
    voice = run_node(NODE, {"recording": {"path": str(path)}, "backend": "bypass"})
    assert voice["duration_s"] == pytest.approx(10, abs=0.05)


@pytest.mark.skipif(not _has_encoder("libmp3lame"), reason="this ffmpeg has no libmp3lame encoder")
def test_vbr_mp3_without_xing_header(tmp_path):
    path = tmp_path / "vbr.mp3"
    _ffmpeg("-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono",
            "-f", "lavfi", "-i", "anoisesrc=d=55:r=44100:a=0.3",
            "-filter_complex", "[0:a]atrim=duration=5[s];[s][1:a]concat=n=2:v=0:a=1",
            "-c:a", "libmp3lame", "-q:a", "9", "-write_xing", "0", path)
    assert decoded_duration(path) == pytest.approx(60, abs=0.1)
    assert abs(probe(path).duration_s - decoded_duration(path)) > 1
    from hymnstring.harness import run_node
    from hymnstring.nodes.separation import NODE
    voice = run_node(NODE, {"recording": {"path": str(path)}, "backend": "bypass"})
    assert voice["duration_s"] == pytest.approx(60, abs=0.1)


def test_m4a_decoded_duration(tmp_path):
    path = tmp_path / "a.m4a"
    _ffmpeg("-f", "lavfi", "-i", "sine=f=220:d=3.3:sample_rate=44100", "-c:a", "aac", path)
    assert decoded_duration(path) == pytest.approx(3.3, abs=0.05)


def test_header_only_wav(tmp_path):
    path = tmp_path / "empty-frames.wav"
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
    for call in (probe, decoded_duration, lambda p: load(p, 16000)):
        with pytest.raises(AudioError, match="no audio"):
            call(path)


def test_accepts_a_plain_string(sine_wav):
    assert probe(str(sine_wav)).sample_rate_hz == RATE
    assert len(load(str(sine_wav), 16000)) > 0
    assert decoded_duration(str(sine_wav)) == pytest.approx(1.5, abs=0.01)


def test_nul_in_path():
    for call in (probe, decoded_duration, lambda p: load(p, 16000)):
        with pytest.raises(AudioError, match="bad"):
            call("bad\0name.wav")


def test_signal_killed_reports_the_return_code(monkeypatch, sine_wav):
    class Dead:
        returncode = -9
        stderr = b""
        stdout = b""
    monkeypatch.setattr(files.subprocess, "run", lambda *a, **k: Dead())
    with pytest.raises(AudioError, match="-9"):
        probe(sine_wav)


def test_nan_samples_are_refused(tmp_path):
    samples = np.full(1600, 0.1, dtype="<f4")
    samples[[3, 40]] = [np.nan, np.inf]
    data = samples.tobytes()
    header = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, 16000, 64000, 4, 32)
              + b"data" + struct.pack("<I", len(data)))
    path = tmp_path / "nan.wav"
    path.write_bytes(header + data)

    with pytest.raises(AudioError, match="2 samples are not finite"):
        load(path, 16000)
