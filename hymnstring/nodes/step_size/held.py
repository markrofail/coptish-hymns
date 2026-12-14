"""Held-note pitches from the pitch track, and the intervals between adjacent held notes."""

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
    skips the spread rule: the median over a vibrato is its centre."""
    hop = track.hop_s
    hz = np.array([np.nan if f is None else f for f in track.f0_hz], dtype=np.float64)
    cents = 1200 * np.log2(hz / 10)
    voiced = ~np.isnan(hz)
    n = len(hz)
    breaths = sorted(b.start_s for b in notes.breaths)
    starts = np.array([note.start_s for note in notes.notes], dtype=np.float64)
    out = np.full(len(starts), np.nan)
    spans = [(v.start_s, v.end_s, v.rate_hz) for v in track.vibrato]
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
        p10, p90 = np.percentile(mid, [10, 90])
        if p90 - p10 <= config.SPREAD_CENTS or _vibrato_note(spans, m_lo, m_hi, len(mid), hop):
            out[i] = np.median(mid)
    return starts, out


def intervals(starts: np.ndarray, cents: np.ndarray, start_s: float, end_s: float) -> np.ndarray:
    """Absolute differences between consecutive held notes starting in [start_s, end_s)."""
    keep = (starts >= start_s) & (starts < end_s) & ~np.isnan(cents)
    return np.abs(np.diff(cents[keep]))


def _vibrato_note(spans: list[tuple[float, float, float]], m_lo: int, m_hi: int, voiced: int, hop: float) -> bool:
    """Whether at least half of the middle frames lie in vibrato spans and the middle holds a full period."""
    frames = np.arange(m_lo, m_hi)
    inside = [int(((frames * hop >= a - _EPS) & (frames * hop < b)).sum()) for a, b, _ in spans]
    if not inside or sum(inside) * 2 < len(frames):
        return False
    rate = spans[int(np.argmax(inside))][2]
    return voiced * hop >= 1 / rate
