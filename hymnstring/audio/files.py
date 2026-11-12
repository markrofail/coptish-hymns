"""Reads any audio file through ffmpeg: its facts with `probe`, its samples with `load`.

Decoded samples are the source of truth for length: `len(samples) / rate` gives a later
node's timing, and `decoded_duration` counts them without holding them in memory.
`probe`'s duration is only the header's figure, which can be wrong (a VBR MP3 without a
Xing header, MP3s joined with `cat`, a video that outlasts its audio).
"""

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np

MISSING = "ffmpeg is not installed; install it with Homebrew: brew install ffmpeg"
DURATION_RATE_HZ = 8000
CHUNK_BYTES = 1 << 20


class AudioError(Exception):
    """An audio file could not be read, or ffmpeg is not installed."""


@dataclass(frozen=True)
class AudioInfo:
    """What a file says about its first audio stream."""

    sample_rate_hz: int
    duration_s: float
    channels: int


def _resolve(path: str | Path) -> tuple[Path, str]:
    path = Path(path)
    try:
        return path, str(path.resolve())
    except ValueError as error:
        raise AudioError(f"cannot read audio file {path}: {error}") from error


def _check_tools() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        raise AudioError(MISSING)


def _fail(path: Path, returncode: int, stderr: bytes) -> AudioError:
    lines = stderr.decode("utf-8", "replace").strip().splitlines()
    why = lines[-1] if lines else f"exited with return code {returncode}"
    return AudioError(f"cannot read audio file {path}: {why}")


def _run(command: list[str], path: Path) -> bytes:
    _check_tools()
    result = subprocess.run(command, capture_output=True)
    if result.returncode != 0:
        raise _fail(path, result.returncode, result.stderr)
    return result.stdout


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number != float("inf") else None


def probe(path: str | Path) -> AudioInfo:
    """The sample rate, duration and channel count of the first audio stream.

    The duration is the stream's own figure, or the container's when the stream has none.
    Either is a header's claim; `decoded_duration` counts the samples.
    """
    path, resolved = _resolve(path)
    command = ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
               "stream=sample_rate,channels,duration:format=duration", "-of", "json", "-i", resolved]
    out = _run(command, path)
    try:
        data = json.loads(out)
    except ValueError as error:
        raise AudioError(f"cannot read audio file {path}: unreadable ffprobe output") from error
    streams = data.get("streams") or []
    if not streams:
        raise AudioError(f"cannot read audio file {path}: no audio stream")
    stream = streams[0]
    duration = _number(stream.get("duration"))
    if duration is None:
        duration = _number((data.get("format") or {}).get("duration"))
    rate, channels = _number(stream.get("sample_rate")), _number(stream.get("channels"))
    if duration is None or rate is None or channels is None or duration <= 0:
        raise AudioError(f"cannot read audio file {path}: no audio (zero length)")
    return AudioInfo(int(rate), duration, int(channels))


def _decode_command(resolved: str, sample_rate_hz: int) -> list[str]:
    return ["ffmpeg", "-v", "error", "-nostdin", "-i", resolved, "-map", "0:a:0", "-f", "f32le",
            "-ac", "1", "-ar", str(sample_rate_hz), "-"]


def load(path: str | Path, sample_rate_hz: int) -> np.ndarray:
    """The whole file as mono float32, resampled to `sample_rate_hz`.

    Lossy decodes can exceed plus or minus 1 slightly; the samples are not clipped.
    """
    path, resolved = _resolve(path)
    raw = _run(_decode_command(resolved, sample_rate_hz), path)
    # astype copies, which gives callers a writable array that they own.
    samples = np.frombuffer(raw, dtype="<f4").astype(np.float32)
    if samples.size == 0:
        raise AudioError(f"cannot read audio file {path}: no audio (zero length)")
    bad = int(samples.size - np.count_nonzero(np.isfinite(samples)))
    if bad:
        raise AudioError(f"cannot read audio file {path}: {bad} samples are not finite")
    return samples


def decoded_duration(path: str | Path) -> float:
    """Seconds of audio in the first audio stream, counted from the decoded samples.

    Decodes to mono 8000 Hz through a pipe and counts bytes, so memory stays constant.
    """
    path, resolved = _resolve(path)
    _check_tools()
    total = 0
    # stderr goes to a file, not a pipe, so a long message cannot fill a pipe and stall the decode.
    with tempfile.TemporaryFile() as errors:
        with subprocess.Popen(_decode_command(resolved, DURATION_RATE_HZ), stdout=subprocess.PIPE,
                              stderr=errors) as process:
            try:
                while chunk := process.stdout.read(CHUNK_BYTES):
                    total += len(chunk)
                returncode = process.wait()
            except BaseException:
                process.kill()
                raise
        errors.seek(0)
        stderr = errors.read()
    if returncode != 0:
        raise _fail(path, returncode, stderr)
    samples = total // 4
    if samples == 0:
        raise AudioError(f"cannot read audio file {path}: no audio (zero length)")
    return samples / DURATION_RATE_HZ
