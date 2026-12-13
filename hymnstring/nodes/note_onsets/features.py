"""Features on the pitch track's frames: the pitch in cents, a steady pitch, and a loudness in the
voice's band.

No window here depends on the tempo: each is a fixed time, or one period of a vibrato's own rate.
"""

import math
from collections.abc import Sequence

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from hymnstring.contracts.audio import Vibrato
from hymnstring.nodes.note_onsets import config
from hymnstring.synth.fft import fast_length

FLOOR_DB = -120.0
BLOCK = 8192  # frames whose windows are gathered at a time, so memory doesn't grow with length
_EPS = 1e-6


def cents(f0_hz: Sequence[float | None]) -> np.ndarray:
    """1200 x log2(f / 10) for each frame, NaN where silent."""
    hz = np.array([np.nan if f is None else f for f in f0_hz], dtype=float)
    return 1200 * np.log2(hz / 10)


def steady(cents: np.ndarray, vibratos: Sequence[Vibrato], hop_s: float) -> np.ndarray:
    """The pitch with vibrato and one-frame spikes taken out.

    Inside a vibrato span, a frame takes the mean over one period of the span's rate, centred on it,
    over the span's voiced frames. Elsewhere it takes the median of itself and its two neighbours when
    all three are voiced, and keeps its own value otherwise."""
    raw = np.asarray(cents, dtype=float)
    out = raw.copy()
    if len(raw) >= 3:
        trio = np.stack([raw[:-2], raw[1:-1], raw[2:]])
        full = ~np.isnan(trio).any(axis=0)
        out[1:-1][full] = np.median(trio[:, full], axis=0)
    for span in vibratos:
        lo = max(0, math.ceil(span.start_s / hop_s - _EPS))
        hi = min(len(raw), math.ceil(span.end_s / hop_s - _EPS))
        if hi > lo:
            out[lo:hi] = _period_mean(raw[lo:hi], 1 / (span.rate_hz * hop_s))
    return out


def _period_mean(values: np.ndarray, period: float) -> np.ndarray:
    """Each frame's mean over `period` frames centred on it, silent frames left out. The window's end
    frames are weighted by the share of them it covers, so its length is exactly one period."""
    half = period / 2
    reach = math.ceil(half + 0.5) - 1
    weights = np.clip(half + 0.5 - np.abs(np.arange(-reach, reach + 1)), 0.0, 1.0)
    voiced = ~np.isnan(values)
    total = np.convolve(np.where(voiced, values, 0.0), weights)[reach : reach + len(values)]
    weight = np.convolve(voiced.astype(float), weights)[reach : reach + len(values)]
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(weight > 0, total / weight, np.nan)


def band_energy_db(samples: np.ndarray, frames: int, hop_s: float) -> np.ndarray:
    """Each frame's loudness in dB, for samples at RATE_HZ.

    The signal is band-passed to BAND_HZ by zeroing the FFT bins outside it. Frame i's level is
    10 x log10(sum((w x)^2) / sum(w^2)), with w a Hann window of WINDOW_S centred at sample
    round(i x hop x RATE_HZ), floored at -120 dB. Audio past either end counts as silence."""
    x = np.asarray(samples, dtype=float)
    size = fast_length(max(len(x), 1))
    spectrum = np.fft.rfft(x, size)
    step = config.RATE_HZ / size  # Hz between bins
    low, high = config.BAND_HZ
    spectrum[: math.ceil(low / step)] = 0
    spectrum[math.floor(high / step) + 1 :] = 0
    power = np.fft.irfft(spectrum, size)[: len(x)] ** 2
    del spectrum

    half = round(config.WINDOW_S * config.RATE_HZ / 2)
    weights = np.hanning(2 * half + 1)[1:-1] ** 2  # the squared window, its zero end points left out
    reach = half - 1
    centres = np.rint(np.arange(frames) * hop_s * config.RATE_HZ).astype(int)
    tail = max(0, int(centres.max(initial=0)) + reach + 1 - len(power))
    padded = np.concatenate([np.zeros(reach), power, np.zeros(tail)])
    windows = sliding_window_view(padded, len(weights))  # window j covers samples j - reach to j + reach
    level = np.empty(frames)
    for lo in range(0, frames, BLOCK):
        level[lo : lo + BLOCK] = windows[centres[lo : lo + BLOCK]] @ weights
    return 10 * np.log10(np.maximum(level / weights.sum(), 10 ** (FLOOR_DB / 10)))
