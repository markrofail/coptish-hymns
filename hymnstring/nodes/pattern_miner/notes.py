"""Measured notes (held pitch and length) and the two features every comparison uses.

Pitch is compared only as intervals in yardsticks of the same hymn, and length only as ratios of half notes."""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from hymnstring.contracts import NoteStarts, PitchTrack, PulseUnit
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.step_size.held import held_pitches

_EPS = 1e-6


@dataclass(frozen=True)
class MeasuredNote:
    """One note: its span, held pitch (cents above 10 Hz, None if unknown), length in half notes of its section."""

    start_s: float
    end_s: float
    cents: float | None
    length: float
    syllable: int
    section: int


@dataclass(frozen=True)
class Features:
    """d: the interval into each note in yardsticks (NaN where unknown or first); l: log2 of each length."""

    d: np.ndarray
    l: np.ndarray


def measure(track: PitchTrack, notes: NoteStarts, pulse: PulseUnit) -> tuple[MeasuredNote, ...]:
    """The notes with held pitch, length and section, in time order. Notes starting more than SLACK_S past
    the pitch track's end are dropped."""
    hop = track.hop_s
    hz = np.array([np.nan if f is None else f for f in track.f0_hz], dtype=np.float64)
    voiced = ~np.isnan(hz)
    n = len(hz)
    cents = 1200 * np.log2(hz / 10)
    kept = [x for x in notes.notes if x.start_s <= n * hop + config.SLACK_S + _EPS]
    if not kept:
        return ()
    starts, held = held_pitches(track, NoteStarts(notes=tuple(kept), breaths=notes.breaths))
    breaths = sorted(b.start_s for b in notes.breaths)
    secs = pulse.sections
    out = []
    for i, note in enumerate(kept):
        start = float(starts[i])
        lo = min(n, max(0, math.ceil(start / hop - _EPS)))
        if i + 1 < len(kept):
            end = float(starts[i + 1])
            for b in breaths:
                if start < b < end:
                    end = b
                    break
            hi = min(n, max(lo, math.ceil(end / hop - _EPS)))
        else:
            hi = lo
            while hi < n and voiced[hi]:
                hi += 1
            end = hi * hop
        end = max(end, start + hop)
        pitch = float(held[i]) if not np.isnan(held[i]) else _middle_median(cents, voiced, lo, hi)
        sec = _section(secs, start)
        length = (end - start) / secs[sec].half_note_s
        out.append(MeasuredNote(start, end, pitch, length, note.syllable_index, sec))
    return tuple(out)


def _middle_median(cents: np.ndarray, voiced: np.ndarray, lo: int, hi: int) -> float | None:
    span = hi - lo
    m_lo = lo + int(span * (1 - config.MID) / 2)
    m_hi = lo + int(math.ceil(span * (1 + config.MID) / 2))
    mid = cents[m_lo:m_hi][voiced[m_lo:m_hi]]
    return float(np.median(mid)) if len(mid) >= config.MIN_FRAMES else None


def _section(sections, t: float) -> int:
    """The section holding t (a section's end belongs to the next one), else the nearest."""
    best, gap = 0, math.inf
    for k, s in enumerate(sections):
        if s.start_s <= t < s.end_s:
            return k
        d = min(abs(t - s.start_s), abs(t - s.end_s))
        if d < gap:
            best, gap = k, d
    return best


def yardsticks(notes: Sequence[MeasuredNote]) -> dict[int, float]:
    """Section index to yardstick in cents: the median move between adjacent pitched notes (a move is at least
    MOVE_MIN_CENTS). A section with under MIN_MOVES moves takes the hymn-wide median; no moves gives MOVE_MIN_CENTS."""
    moves: dict[int, list[float]] = {note.section: [] for note in notes}
    for a, b in zip(notes, notes[1:]):
        if a.cents is None or b.cents is None:
            continue
        d = abs(b.cents - a.cents)
        if d >= config.MOVE_MIN_CENTS:
            moves[b.section].append(d)
    everything = [d for ds in moves.values() for d in ds]
    wide = float(np.median(everything)) if everything else config.MOVE_MIN_CENTS
    return {s: float(np.median(ds)) if len(ds) >= config.MIN_MOVES else wide for s, ds in moves.items()}


def measured_features(notes: Sequence[MeasuredNote], yard: Mapping[int, float]) -> Features:
    """d[i] = (cents[i] - cents[i-1]) / yard[section of note i]; l = log2 of the lengths."""
    d = np.full(len(notes), np.nan)
    for i in range(1, len(notes)):
        a, b = notes[i - 1].cents, notes[i].cents
        if a is not None and b is not None:
            d[i] = (b - a) / yard[notes[i].section]
    return Features(d=d, l=np.log2([note.length for note in notes]) if notes else np.empty(0))


def written_features(levels: Sequence[int], lengths: Sequence[float]) -> Features:
    """Features of written notes: d is the level difference (one level is the yardstick), first value NaN."""
    d = np.full(len(levels), np.nan)
    if len(levels) > 1:
        d[1:] = np.diff(np.asarray(levels, dtype=np.float64))
    return Features(d=d, l=np.log2(np.asarray(lengths, dtype=np.float64)) if len(lengths) else np.empty(0))
