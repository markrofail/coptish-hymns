"""Reads any audio file through ffmpeg: its facts with `probe`, its samples with `load`."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MISSING = "ffmpeg is not installed; install it with Homebrew: brew install ffmpeg"


class AudioError(Exception):
    """An audio file could not be read, or ffmpeg is not installed."""


@dataclass(frozen=True)
class AudioInfo:
    """What a file says about its first audio stream."""

    sample_rate_hz: int
    duration_s: float
    channels: int


def _run(command: list[str], path: Path) -> bytes:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise AudioError(MISSING)
    result = subprocess.run(command, capture_output=True)
    if result.returncode != 0:
        lines = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise AudioError(f"cannot read audio file {path}: {lines[-1] if lines else 'unknown error'}")
    return result.stdout


def probe(path: Path) -> AudioInfo:
    """The sample rate, duration and channel count of the first audio stream."""
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
               "stream=sample_rate,channels:format=duration", "-of", "json", "-i", str(path.resolve())]
    out = _run(command, path)
    try:
        data = json.loads(out)
        stream = data["streams"][0]
        return AudioInfo(int(stream["sample_rate"]), float(data["format"]["duration"]), int(stream["channels"]))
    except (ValueError, KeyError, IndexError, TypeError) as error:
        raise AudioError(f"cannot read audio file {path}: no audio stream or missing {error!r}") from error


def load(path: Path, sample_rate_hz: int) -> np.ndarray:
    """The whole file as mono float32 in -1 to 1, resampled to `sample_rate_hz`."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path.resolve()), "-f", "f32le",
               "-ac", "1", "-ar", str(sample_rate_hz), "-"]
    samples = np.frombuffer(_run(command, path), dtype="<f4").astype(np.float32)
    if samples.size == 0:
        raise AudioError(f"cannot read audio file {path}: no samples")
    return samples
