"""Pitch every 10 ms with RMVPE through onnxruntime. The graph holds its own mel front end."""

import functools

import numpy as np
import onnxruntime

from hymnstring.models import RMVPE, ModelError, weights_path
from hymnstring.nodes.pitch_contour import config

BINS = 360
# Bin centres in cents above 10 Hz: 20 cents apart from 32.70 Hz.
CENTS = 1997.3794084376191 + 20.0 * np.arange(BINS)
_NEAR = 4  # bins either side of the peak that the decoder averages
_MIN_TAIL_FRAMES = 100  # a shorter tail is folded into the window before it


@functools.cache
def _session() -> onnxruntime.InferenceSession:
    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = config.THREADS
    path = weights_path(RMVPE)
    try:
        return onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
    except Exception as error:  # onnxruntime's own errors derive straight from Exception
        raise ModelError(
            f"rmvpe weights at {path} cannot be loaded ({error}); "
            f"fetch them again with: python -m hymnstring.models fetch rmvpe"
        ) from error


def decode(salience: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """[T, 360] salience to (f0_hz, confidence), both [T]. f0 is NaN where the frame is unvoiced."""
    salience = np.asarray(salience, dtype=np.float64)
    peak = salience.argmax(axis=1)
    near = np.clip(peak[:, None] + np.arange(-_NEAR, _NEAR + 1)[None, :], 0, BINS - 1)
    weight = np.maximum(np.take_along_axis(salience, near, axis=1), 0.0)
    cents = (weight * CENTS[near]).sum(axis=1) / np.maximum(weight.sum(axis=1), 1e-12)
    confidence = np.clip(salience.max(axis=1), 0.0, 1.0)
    f0 = 10.0 * 2.0 ** (cents / 1200.0)
    return np.where(confidence > config.VOICING_THRESHOLD, f0, np.nan), confidence


def _windows(frames: int, window: int) -> list[tuple[int, int]]:
    """Frame ranges that tile [0, frames); a tail under a second joins the window before it."""
    edges = list(range(0, frames, window))
    if len(edges) > 1 and frames - edges[-1] < _MIN_TAIL_FRAMES:
        edges.pop()
    return list(zip(edges, [*edges[1:], frames]))


def _prepare(samples: np.ndarray) -> tuple[np.ndarray, int]:
    samples = np.ascontiguousarray(samples, dtype=np.float32).reshape(-1)
    if len(samples) == 0:
        return np.zeros(1, dtype=np.float32), 1  # the graph can't pad nothing; one frame comes back
    return samples, len(samples) // config.HOP + 1


def _chunks(samples: np.ndarray, count: int, window_s: float | None):
    """Yield (first, end, salience) for each window; only one window's salience is alive at a time."""
    window = round((config.WINDOW_S if window_s is None else window_s) * config.RATE_HZ) // config.HOP
    context = config.CONTEXT_S * config.RATE_HZ
    session = _session()
    for first, end in _windows(count, max(window, 1)):
        start = max(0, first * config.HOP - context)
        stop = min(len(samples), (end - 1) * config.HOP + context + 1)
        chunk = session.run(None, {"audio": samples[None, start:stop]})[0][0]
        skip = (first * config.HOP - start) // config.HOP
        yield first, end, chunk[skip : skip + end - first]


def salience(samples: np.ndarray, window_s: float | None = None) -> np.ndarray:
    """16 kHz mono float32 samples to [N // 160 + 1, 360] salience, run in windows with context."""
    samples, count = _prepare(samples)
    out = np.empty((count, BINS), dtype=np.float32)
    for first, end, chunk in _chunks(samples, count, window_s):
        out[first:end] = chunk
    return out


def track(samples: np.ndarray, window_s: float | None = None) -> tuple[np.ndarray, np.ndarray]:
    """16 kHz mono samples to (f0_hz, confidence) every 10 ms. Each window is decoded as it comes, so
    the whole file's [T, 360] salience is never held."""
    samples, count = _prepare(samples)
    f0 = np.empty(count, dtype=np.float64)
    confidence = np.empty(count, dtype=np.float64)
    for first, end, chunk in _chunks(samples, count, window_s):
        f0[first:end], confidence[first:end] = decode(chunk)
    return f0, confidence
