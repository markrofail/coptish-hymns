"""Note starts and breaths, found on the pitch track's frames from the pitch and the loudness.

- A breath is a run of frames that are unvoiced and quiet, inside the text. Quiet is relative: below a
  share of the way from the recording's quiet floor up to the local loud level, taken as at least
  MIN_SPREAD_DB above the floor, because deep in a long pause the local level is the noise itself.
  Both are needed, because a consonant is unvoiced but loud.
- A pitch change is a new held level, at least MIN_CHANGE_CENTS from the one before; its note starts
  where the pitch arrives near the new level. Levels are taken on the steady pitch, but the arrival on
  the pitch with only one-frame spikes taken out, because the pitch node's vibrato span often starts on
  the slide before a vibrato note, and a period's mean there would put the arrival at the span's start.
- A re-sung note is a short loudness dip with the same pitch either side.
- The frame after each breath starts a note, unless a syllable starts inside the breath or within
  AFTER_BREATH_S after it: that syllable's start is the note.

Every syllable's first note is at its start. The other notes are kept only inside a syllable's window,
away from its start, so nothing is reported in `catch_all` or before the first syllable. No threshold
uses the tempo or the step size, which are measured after this node.

Known limits: the quiet floor is a percentile of the loudness over the text, so a text with no real
silence can't set it, and long unvoiced consonants there could be called breaths. MIN_SPREAD_DB widens
that risk, since it keeps the threshold at least QUIET_SHARE x MIN_SPREAD_DB above the floor even when
the floor is the quietest singing (on the dev hymns it added 5 false breaths in 200). Noise that swings
by more than that inside a long pause can still split its breath.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from hymnstring.contracts import NoteStarts, PitchTrack, SyllableTimes
from hymnstring.contracts.audio import NoteStart, SyllableTime
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets import config
from hymnstring.nodes.note_onsets.features import cents, steady

_EPS = 1e-6
_BLOCK = 4096  # frames whose loud level is taken at a time


@dataclass(frozen=True)
class _Held:
    first: int
    last: int
    level: float  # the median steady pitch, in cents


@dataclass(frozen=True)
class _Candidate:
    frame: int
    rank: int  # orders candidates on one frame: after a breath, then a pitch change, then a dip
    cause: str
    confidence: float


def note_starts(track: PitchTrack, energy_db: np.ndarray, times: SyllableTimes) -> NoteStarts:
    """Every note start and breath. `energy_db` has one loudness value per pitch frame."""
    energy = np.asarray(energy_db, dtype=float)
    if len(energy) != len(track.f0_hz):
        raise ValueError("note_starts needs one loudness value per pitch frame")
    syllables = times.syllables
    if not syllables:
        return NoteStarts(notes=(), breaths=())
    hop = track.hop_s
    raw = cents(track.f0_hz)
    voiced = ~np.isnan(raw)  # from the track itself: the steady pitch fills gaps inside a vibrato
    pitch = steady(raw, track.vibrato, hop)
    spikeless = steady(raw, (), hop)  # vibrato left in: a period's mean would smear an arrival
    breaths = _breaths(voiced, energy, hop, syllables[0].start_s, syllables[-1].end_s)
    held = _held(voiced, pitch, hop)
    candidates = [*_changes(held, breaths, voiced, spikeless), *_dips(voiced, pitch, energy, hop),
                  *_after_breaths(held, breaths, len(energy), syllables, hop)]
    return NoteStarts(
        notes=_assemble(candidates, syllables, hop),
        breaths=tuple(TimeSpan(start_s=first * hop, end_s=(last + 1) * hop) for first, last in breaths),
    )


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """(first, last) frames of each run of True."""
    edges = np.diff(np.concatenate([[0], mask.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(edges == 1).tolist(), (np.flatnonzero(edges == -1) - 1).tolist()))


def _loud_level(energy: np.ndarray, reach: int) -> np.ndarray:
    """The 90th percentile of the loudness within `reach` frames either side of each frame."""
    n = len(energy)
    level = np.empty(n)
    inner = range(reach, n - reach)
    if len(inner):
        windows = sliding_window_view(energy, 2 * reach + 1)
        for lo in range(0, len(inner), _BLOCK):
            hi = min(lo + _BLOCK, len(inner))
            level[reach + lo : reach + hi] = np.percentile(windows[lo:hi], 90, axis=1)
    for i in [*range(min(reach, n)), *range(max(reach, n - reach), n)]:  # near the ends, a cut window
        level[i] = np.percentile(energy[max(0, i - reach) : i + reach + 1], 90)
    return level


def _breaths(voiced: np.ndarray, energy: np.ndarray, hop: float, start_s: float, end_s: float
             ) -> list[tuple[int, int]]:
    """Runs of unvoiced, quiet frames at least MIN_BREATH_S long that lie inside the text."""
    first = math.ceil(start_s / hop - _EPS)  # the text's first frame
    after = math.floor(end_s / hop + _EPS)  # a breath's span ends at most here
    text = energy[first : math.ceil(end_s / hop - _EPS)]
    if not len(text):  # the text lies past the track, or is empty
        return []
    floor = np.percentile(text, config.FLOOR_PCT)
    level = _loud_level(energy, round(config.LEVEL_S / hop))
    spread = np.maximum(level - floor, config.MIN_SPREAD_DB)
    quiet = ~voiced & (energy < floor + config.QUIET_SHARE * spread)
    return [
        (a, b) for a, b in _runs(quiet)
        if a >= first and b + 1 <= after and (b - a + 1) * hop >= config.MIN_BREATH_S - _EPS
    ]


def _held(voiced: np.ndarray, pitch: np.ndarray, hop: float) -> list[_Held]:
    """Runs of at least MIN_STEADY_S whose pitch moves slower than SLOPE_CENTS_PER_S."""
    holding = np.zeros(len(pitch), dtype=bool)
    if len(pitch) >= 3:
        with np.errstate(invalid="ignore"):
            holding[1:-1] = voiced[1:-1] & (
                np.abs(pitch[2:] - pitch[:-2]) / (2 * hop) <= config.SLOPE_CENTS_PER_S
            )
    return [
        _Held(a, b, float(np.median(pitch[a : b + 1])))
        for a, b in _runs(holding)
        if (b - a + 1) * hop >= config.MIN_STEADY_S - _EPS
    ]


def _changes(held: list[_Held], breaths: list[tuple[int, int]], voiced: np.ndarray, spikeless: np.ndarray
             ) -> list[_Candidate]:
    """A note where the pitch arrives at a new held level, between held stretches with no breath between.
    The arrival is timed on the pitch with only its one-frame spikes taken out."""
    breath_firsts = np.array([a for a, _ in breaths], dtype=int)
    out = []
    for before, now in zip(held, held[1:]):
        change = abs(now.level - before.level)
        if change < config.MIN_CHANGE_CENTS:
            continue
        k = np.searchsorted(breath_firsts, before.last, side="right")
        if k < len(breath_firsts) and breath_firsts[k] < now.first:
            continue
        frames = np.arange(before.last + 1, now.last + 1)
        near = voiced[frames] & (np.abs(spikeless[frames] - now.level) <= config.ARRIVE * change)
        frame = int(frames[np.argmax(near)]) if near.any() else now.first
        out.append(_Candidate(frame, 1, "pitch_change", min(1.0, change / (2 * config.MIN_CHANGE_CENTS))))
    return out


def _dips(voiced: np.ndarray, pitch: np.ndarray, energy: np.ndarray, hop: float) -> list[_Candidate]:
    """A note at each loudness dip at least DIP_DB deep either side, with the same pitch either side."""
    k = max(1, round(config.DIP_REACH_S / hop))
    n = len(energy)
    if n < 2 * max(k, 2) + 1:
        return []
    m = np.arange(max(k, 2), n - max(k, 2))
    lowest = sliding_window_view(energy, 5).min(axis=1)[m - 2] >= energy[m]
    lowest &= energy[m] < np.minimum(energy[m - 1], energy[m - 2])  # a flat bottom counts once
    loudest = sliding_window_view(energy, k).max(axis=1)  # loudest[j] covers frames j to j + k - 1
    depth = np.minimum(loudest[m - k], loudest[m + 1]) - energy[m]
    with np.errstate(invalid="ignore"):
        alike = np.abs(pitch[m + k] - pitch[m - k]) < config.MIN_CHANGE_CENTS
    same = voiced[m - k] & voiced[m + k] & alike
    found = lowest & (depth >= config.DIP_DB) & same
    return [
        _Candidate(int(frame), 2, "resung", float(min(1.0, d / (2 * config.DIP_DB))))
        for frame, d in zip(m[found], depth[found])
    ]


def _after_breaths(held: list[_Held], breaths: list[tuple[int, int]], frames: int,
                   syllables: tuple[SyllableTime, ...], hop: float) -> list[_Candidate]:
    """A note on the frame after each breath: a pitch change when the held levels either side differ.
    None when a syllable starts inside the breath or within AFTER_BREATH_S after it, since the aligner's
    tiled windows often start the next syllable there, and its start is that note."""
    lasts = np.array([h.last for h in held], dtype=int)
    firsts = np.array([h.first for h in held], dtype=int)
    starts = np.array([s.start_s for s in syllables])
    out = []
    for first, last in breaths:
        if last + 1 >= frames:
            continue
        lo = np.searchsorted(starts, first * hop - _EPS)  # the first syllable starting in the breath or later
        if lo < len(starts) and starts[lo] <= (last + 1) * hop + config.AFTER_BREATH_S + _EPS:
            continue
        i = np.searchsorted(lasts, first) - 1  # the last held stretch ending before the breath
        j = np.searchsorted(firsts, last, side="right")  # the first starting after it
        moved = 0 <= i and j < len(held) and abs(held[j].level - held[i].level) >= config.MIN_CHANGE_CENTS
        out.append(_Candidate(last + 1, 0, "pitch_change" if moved else "resung", 1.0))
    return out


def _assemble(candidates: list[_Candidate], syllables: tuple[SyllableTime, ...], hop: float
              ) -> tuple[NoteStart, ...]:
    """A note at each syllable's start, then the candidates in time order that lie inside a syllable's
    window, at least MIN_GAP_S from every syllable start and after the last one kept."""
    starts = np.array([s.start_s for s in syllables])
    notes = [NoteStart(start_s=s.start_s, syllable_index=s.syllable_index, cause="syllable_start",
                       confidence=s.confidence) for s in syllables]
    last_kept = -math.inf
    for candidate in sorted(candidates, key=lambda c: (c.frame, c.rank)):
        t = candidate.frame * hop
        k = int(np.searchsorted(starts, t, side="right")) - 1  # the last syllable starting by t
        if k < 0 or t >= syllables[k].end_s:
            continue
        nearest = min(t - starts[k], starts[k + 1] - t if k + 1 < len(starts) else math.inf)
        if nearest < config.MIN_GAP_S - _EPS or t - last_kept < config.MIN_GAP_S - _EPS:
            continue
        notes.append(NoteStart(start_s=t, syllable_index=syllables[k].syllable_index, cause=candidate.cause,
                               confidence=candidate.confidence))
        last_kept = t
    return tuple(sorted(notes, key=lambda note: note.start_s))
