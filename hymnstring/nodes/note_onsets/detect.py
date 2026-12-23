"""Note starts and breaths, found on the pitch track's frames from the pitch and the loudness.

- A breath is a run of frames that are unvoiced and quiet, inside the text. Quiet is relative: below a
  share of the way from the recording's quiet floor up to the local loud level, taken as at least
  MIN_SPREAD_DB above the floor, because deep in a long pause the local level is the noise itself. The floor is
  taken as at most MAX_SPREAD_DB below the local loud level, because digital silence somewhere would put it far
  below any rest that an echo fills.
  Both are needed, because a consonant is unvoiced but loud. The breath then starts at the first of the
  unvoiced frames just before that run that are at least TAIL_DROP_DB below the local loud level: under
  echo the voice's tail stays above the quiet threshold after the voice has stopped.
- A pitch change is a new held level, at least MIN_CHANGE_CENTS from the one before; its note starts
  where the slide into it ends, extrapolated linearly from where the pitch comes within 1 - ARRIVE and
  ARRIVE of the change from the new level, and never after the new held stretch starts. Levels are taken
  on the steady pitch, but the arrival on the pitch with only one-frame spikes taken out, because the
  pitch node's vibrato span often starts on the slide before a vibrato note, and a period's mean there
  would put the arrival at the span's start.
- With PASSING_NOTES (off by default), a passing note is one too short to hold, inside the move between
  two held stretches: where the pitch's speed falls to at most PASS_SPEED_SHARE of its peak within
  PASS_REACH_S on either side, at a pitch at least MIN_CHANGE_CENTS from the levels on both sides and
  between them. It starts where the pitch arrives there, timed as a pitch change. It finds the short
  notes of fast synthetic runs, but on real singing it also fires on the wobbles of long glides, and on
  the Conclusion of the Doxologies it takes the pulse's split-half below its bar (see config).
- A re-sung note is a short loudness dip with the same pitch either side, at least DIP_DB deep, or
  DIP_DB_VIBRATO inside a vibrato span, where a vibrato under echo ripples the loudness. Outside a vibrato span,
  a dip of SHAPE_MIN_DB to DIP_DB is one too when it has a dip's shape: three frames down by SHAPE_MEAN_DB on
  average, and its lowest frame SHAPE_JITTER times deeper than the loudness wanders from frame to frame around it.
  Echo fills a re-sung note's dip, but the loudness around it stays steady.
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

Known limits of the 2026-12-23 fix, on the interpreter's dev hymns 4000-4049:
- A rest of under about 0.2 s under a 1.2 s echo never gets quiet, so it is no breath (5 of 156).
- With PASSING_NOTES off, a note of a fast run that slides over half its length (40 to 80 ms) holds
  for a frame or two, too short for a held stretch, so it is missed. Even with it on, a passing note at
  a turn (up then down) isn't found: such a turn looks like a vibrato swing that the pitch node hasn't
  marked, which would give false notes.
- A vibrato the pitch node hasn't marked (often on notes of 1 or 2 cycles) has held stretches at its
  peaks, so a change out of it can be missed or put on a swing, 60 to 130 ms off.
- Most re-sung notes still missed are under echo, with dips filled to under 4 dB (DIP_DB's bound) inside a
  vibrato span, or under 3 dB, or in a loudness that noise makes wander (the second pass's shape test).
- A short rest under echo in a noisy recording still never gets quiet; the floor cap only helps where the floor
  is digital silence (a real recording's floor is its room noise, 16 to 39 dB under the singing in those checked).
- An unvoiced sound just before a breath and at least TAIL_DROP_DB below the loud level, such as a word's
  last consonant, is taken into the breath: the breath starts where the voice stops.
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
    candidates = [*_changes(held, breaths, voiced, spikeless),
                  *_passing(held, breaths, voiced, pitch, spikeless, hop),
                  *_dips(voiced, pitch, energy, hop, _in_vibrato(track)),
                  *_after_breaths(held, breaths, len(energy), syllables, hop)]
    return NoteStarts(
        notes=_assemble(candidates, syllables, hop),
        breaths=tuple(TimeSpan(start_s=first * hop, end_s=(last + 1) * hop) for first, last in breaths),
    )


def _in_vibrato(track: PitchTrack) -> np.ndarray:
    """True on the frames inside one of the track's vibrato spans."""
    inside = np.zeros(len(track.f0_hz), dtype=bool)
    for span in track.vibrato:
        lo = max(0, math.ceil(span.start_s / track.hop_s - _EPS))
        hi = min(len(inside), math.ceil(span.end_s / track.hop_s - _EPS))
        inside[lo:hi] = True
    return inside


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
    """Runs of unvoiced, quiet frames at least MIN_BREATH_S long that lie inside the text, each started at
    the first of the unvoiced frames just before it that are at least TAIL_DROP_DB below the loud level."""
    first = math.ceil(start_s / hop - _EPS)  # the text's first frame
    after = math.floor(end_s / hop + _EPS)  # a breath's span ends at most here
    text = energy[first : math.ceil(end_s / hop - _EPS)]
    if not len(text):  # the text lies past the track, or is empty
        return []
    level = _loud_level(energy, round(config.LEVEL_S / hop))
    floor = np.maximum(np.percentile(text, config.FLOOR_PCT), level - config.MAX_SPREAD_DB)
    spread = np.maximum(level - floor, config.MIN_SPREAD_DB)
    quiet = ~voiced & (energy < floor + config.QUIET_SHARE * spread)
    tail = ~voiced & (energy <= level - config.TAIL_DROP_DB)
    out: list[tuple[int, int]] = []
    for a, b in _runs(quiet):
        if a < first or b + 1 > after or (b - a + 1) * hop < config.MIN_BREATH_S - _EPS:
            continue
        stop = max(first, out[-1][1] + 1 if out else 0)
        while a > stop and tail[a - 1]:
            a -= 1
        out.append((a, b))
    return out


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
        end = _arrival(frames, voiced, spikeless, now.level, change, now.first)
        frame = now.first if end is None else round(end)
        out.append(_Candidate(int(frame), 1, "pitch_change", min(1.0, change / (2 * config.MIN_CHANGE_CENTS))))
    return out


def _crossing(frames: np.ndarray, voiced: np.ndarray, pitch: np.ndarray, level: float, within: float
              ) -> float | None:
    """The first time, in frames and between frames, that the pitch comes within `within` cents of `level`,
    or None if it never does."""
    distance = np.abs(pitch[frames] - level)
    near = voiced[frames] & (distance <= within)
    if not near.any():
        return None
    i = int(np.argmax(near))
    if i == 0 or not voiced[frames[i - 1]] or distance[i - 1] == distance[i]:
        return float(frames[i])
    return frames[i - 1] + (distance[i - 1] - within) / (distance[i - 1] - distance[i])


def _arrival(frames: np.ndarray, voiced: np.ndarray, pitch: np.ndarray, level: float, change: float,
             latest: int) -> float | None:
    """Where a slide of `change` cents into `level` ends, in frames: extrapolated linearly from where the pitch
    comes within 1 - ARRIVE and within ARRIVE of the change, but not after `latest` unless it only comes
    within ARRIVE later. None if it never comes within ARRIVE."""
    late = _crossing(frames, voiced, pitch, level, config.ARRIVE * change)
    if late is None:
        return None
    early = _crossing(frames, voiced, pitch, level, (1 - config.ARRIVE) * change)
    if early is None or early > late:
        return late
    return min(late + config.ARRIVE / (1 - 2 * config.ARRIVE) * (late - early), max(late, latest))


def _passing(held: list[_Held], breaths: list[tuple[int, int]], voiced: np.ndarray, pitch: np.ndarray,
             spikeless: np.ndarray, hop: float) -> list[_Candidate]:
    """Notes too short to hold, inside the move between two held stretches with no breath between: where the
    steady pitch's speed falls to at most PASS_SPEED_SHARE of its peak within PASS_REACH_S on either side, at
    least MIN_CHANGE_CENTS from the levels on both sides and between them. Each starts where the pitch arrives
    there, timed as a pitch change, and never after the slowest frame."""
    if not config.PASSING_NOTES:
        return []
    reach = max(1, round(config.PASS_REACH_S / hop))
    breath_firsts = np.array([a for a, _ in breaths], dtype=int)
    out = []
    for before, now in zip(held, held[1:]):
        lo, hi = before.last, now.first  # the move's frames are lo + 1 to hi - 1
        k = np.searchsorted(breath_firsts, lo, side="right")
        if hi - lo < 4 or not voiced[lo : hi + 1].all() or (k < len(breath_firsts) and breath_firsts[k] < hi):
            continue
        speed = np.abs(pitch[lo + 2 : hi + 1] - pitch[lo : hi - 1]) / 2  # speed[j] is frame lo + 1 + j's
        last_level, last_frame = before.level, lo
        for j in range(1, len(speed) - 1):
            i = lo + 1 + j
            if not (speed[j] <= speed[j - 1] and speed[j] < speed[j + 1]):
                continue
            peak = min(speed[max(0, j - reach) : j].max(), speed[j + 1 : j + 1 + reach].max())
            level = float(pitch[i])
            if (speed[j] > config.PASS_SPEED_SHARE * peak
                    or abs(level - last_level) < config.MIN_CHANGE_CENTS
                    or abs(now.level - level) < config.MIN_CHANGE_CENTS
                    or (level - last_level) * (now.level - level) <= 0):
                continue
            change = abs(level - last_level)
            end = _arrival(np.arange(last_frame + 1, i + 1), voiced, spikeless, level, change, i)
            frame = i if end is None else round(end)
            out.append(_Candidate(int(frame), 1, "pitch_change", min(1.0, change / (2 * config.MIN_CHANGE_CENTS))))
            last_level, last_frame = level, i
    return out


def _dips(voiced: np.ndarray, pitch: np.ndarray, energy: np.ndarray, hop: float, in_vibrato: np.ndarray
          ) -> list[_Candidate]:
    """A note at each loudness dip with the same pitch either side: at least DIP_DB deep either side
    (DIP_DB_VIBRATO inside a vibrato span), or, outside a vibrato span, at least SHAPE_MIN_DB deep with a dip's
    shape (`_shaped`)."""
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
    deep = depth >= np.where(in_vibrato[m], config.DIP_DB_VIBRATO, config.DIP_DB)
    found = lowest & same & deep
    shallow = lowest & same & ~deep & ~in_vibrato[m] & (depth >= config.SHAPE_MIN_DB)
    found[shallow] = _shaped(energy, m[shallow], hop)
    return [
        _Candidate(int(frame), 2, "resung", float(min(1.0, d / (2 * config.DIP_DB))))
        for frame, d in zip(m[found], depth[found])
    ]


def _shaped(energy: np.ndarray, frames: np.ndarray, hop: float) -> np.ndarray:
    """For each dip's lowest frame, whether it has a dip's shape: the mean of it and its two neighbours at least
    SHAPE_MEAN_DB under the reference, the smaller of the median loudness 30 to 60 ms before and after it, and the
    frame itself at least SHAPE_JITTER times the loudness's jitter under the reference. The jitter is the median
    change from one frame to the next within SHAPE_CONTEXT_S either side, the DIP_REACH_S around the dip left out.
    A dip too near either end of the track has no shape."""
    near = max(1, round(0.03 / hop))  # the reference is from 30 ms ...
    far = max(near + 1, round(0.06 / hop))  # ... to 60 ms either side
    keep_out = max(1, round(config.DIP_REACH_S / hop))
    context = max(far, keep_out + 2, round(config.SHAPE_CONTEXT_S / hop))
    n = len(energy)
    inside = (frames >= context) & (frames < n - context)
    out = np.zeros(len(frames), dtype=bool)
    f = frames[inside]
    if not len(f):
        return out
    before = np.median(sliding_window_view(energy, far - near + 1)[f - far], axis=1)  # frames f - far to f - near
    after = np.median(sliding_window_view(energy, far - near + 1)[f + near], axis=1)  # frames f + near to f + far
    reference = np.minimum(before, after)
    core = (energy[f - 1] + energy[f] + energy[f + 1]) / 3
    steps = np.abs(np.diff(energy))  # steps[j] is from frame j to j + 1
    width = context - keep_out  # steps on each side: frames f - context to f - keep_out, and f + keep_out on
    jitter = np.median(np.concatenate([sliding_window_view(steps, width)[f - context],
                                       sliding_window_view(steps, width)[f + keep_out]], axis=1), axis=1)
    out[inside] = ((reference - core >= config.SHAPE_MEAN_DB)
                   & (reference - energy[f] >= config.SHAPE_JITTER * jitter))
    return out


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
