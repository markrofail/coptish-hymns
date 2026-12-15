"""Held-note pitches from the pitch track, and the intervals between adjacent held notes."""

import bisect
import math

import numpy as np

from hymnstring.contracts import NoteStarts, PitchTrack
from hymnstring.nodes.step_size import config

_EPS = 1e-6


def held_pitches(track: PitchTrack, notes: NoteStarts) -> tuple[np.ndarray, np.ndarray]:
    """Each note's start and held pitch in cents above 10 Hz, NaN when not held, in time order.

    A note runs to the next note's start, cut at a breath that starts in between; the last runs to the
    first unvoiced frame after it, or to the track's end. Its pitch is the median over the middle of
    its span, voiced frames only. It is held with enough voiced frames and a narrow enough spread,
    except that a note mostly inside a vibrato span, with a full period of voiced frames in its middle,
    skips the spread rule, and takes the mean over whole vibrato periods, centred, as its pitch: a
    median over part of a period is biased by the phase."""
    hop = track.hop_s
    hz = np.array([np.nan if f is None else f for f in track.f0_hz], dtype=np.float64)
    cents = 1200 * np.log2(hz / 10)
    voiced = ~np.isnan(hz)
    n = len(hz)
    breaths = sorted(b.start_s for b in notes.breaths)
    starts = np.array([note.start_s for note in notes.notes], dtype=np.float64)
    out = np.full(len(starts), np.nan)
    spans = sorted(((v.start_s, v.end_s, v.rate_hz) for v in track.vibrato), key=lambda v: v[0])
    for i, start in enumerate(starts):
        lo = min(n, max(0, math.ceil(start / hop - _EPS)))
        if i + 1 < len(starts):
            end = starts[i + 1]
            for b in breaths:
                if start < b < end:
                    end = b
                    break
            hi = min(n, max(lo, math.ceil(end / hop - _EPS)))
        else:
            hi = lo
            while hi < n and voiced[hi]:
                hi += 1
        span = hi - lo
        m_lo = lo + int(span * (1 - config.MID) / 2)
        m_hi = lo + int(math.ceil(span * (1 + config.MID) / 2))
        mid = cents[m_lo:m_hi]
        mid = mid[~np.isnan(mid)]
        if len(mid) < config.MIN_FRAMES:
            continue
        rate = _vibrato_rate(spans, m_lo, m_hi, len(mid), hop)
        if rate is not None:
            out[i] = _period_mean(cents[m_lo:m_hi], round(1 / (rate * hop)))
            continue
        p10, p90 = np.percentile(mid, [10, 90])
        if p90 - p10 <= config.SPREAD_CENTS:
            out[i] = np.median(mid)
    return starts, out


def section_cents(starts: np.ndarray, cents: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    """The held pitches of the notes starting in [start_s, end_s), in time order."""
    keep = (starts >= start_s) & (starts < end_s) & ~np.isnan(cents)
    return cents[keep]


def intervals(starts: np.ndarray, cents: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    """Absolute differences between consecutive held notes starting in [start_s, end_s)."""
    return np.abs(np.diff(section_cents(starts, cents, start_s, end_s)))


def _vibrato_rate(spans: list[tuple[float, float, float]], m_lo: int, m_hi: int, voiced: int, hop: float) -> float | None:
    """The vibrato rate if at least half of the middle frames lie in vibrato spans and it holds a full period.

    The spans are sorted and don't overlap (the contract), so their ends are sorted too: bisection finds the few
    near the middle, with a frame's margin either side, and the rest hold none of its frames."""
    near = spans[bisect.bisect_right(spans, (m_lo - 1) * hop, key=lambda v: v[1]) :
                 bisect.bisect_right(spans, m_hi * hop + _EPS, key=lambda v: v[0])]
    frames = np.arange(m_lo, m_hi)
    inside = [int(((frames * hop >= a - _EPS) & (frames * hop < b)).sum()) for a, b, _ in near]
    if not inside or sum(inside) * 2 < len(frames):
        return None
    rate = near[int(np.argmax(inside))][2]
    return rate if voiced * hop >= 1 / rate else None


def _period_mean(mid: np.ndarray, period: int) -> float:
    """Mean of the voiced frames over the most whole periods that fit, centred in `mid`."""
    whole = max(1, len(mid) // max(1, period)) * max(1, period)
    lo = max(0, (len(mid) - whole) // 2)
    return float(np.nanmean(mid[lo : lo + whole]))
