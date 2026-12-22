"""The statistics behind the phrase rule: how far each phrase's measured pitch is from the redrawn string, the jump at
each join, the agreement of a motif's uses, and how well the pulse unit explains the phrase lengths; and the redraw the
check judges, in which only a phrase that fails at its own step section's step may take a neighbouring section's."""

from dataclasses import dataclass

import numpy as np

from hymnstring.contracts import PitchTrack, PulseUnit, StepSize, SyllableTimes
from hymnstring.nodes.round_trip_check import config
from hymnstring.nodes.round_trip_check.redraw import Redraw, _ByTime, _events_of, _layout, draw, fold
from hymnstring.notation import Hymn


@dataclass(frozen=True)
class PhraseStats:
    """All None when the phrase has no step or fewer than MIN_FRAMES compared frames."""

    run_half_notes: float | None  # longest stretch more than RUN_BAD_STEPS off (time tolerance RUN_TIME_TOL)
    med_steps: float | None  # median |residual|, each vibrato note's frames at the note's centre (`centred`)
    join_steps: float | None  # jump of the signed median residual from the previous phrase of the same chain and unit
    med_cents: float | None  # med_steps in cents


@dataclass(frozen=True)
class MotifPair:
    """Two uses of one motif label in different chains; `d_steps` is how far apart they sit, in cents divided by the
    pair's mean step."""

    label: int
    phrases: tuple[int, int]
    same_section: bool  # both uses sit in one merged step section (NoteSpan.section); only such a pair is judged.
    # Merges chain (adjacent steps within MERGE_LOG), so such a section can span input sections whose steps differ by
    # more than MERGE_LOG (dev seed 209: 229, 219, 209 cents); across merged sections a use's place carries about its
    # level times the change in step
    d_steps: float


def longest_run(mask: np.ndarray, valid: np.ndarray, max_gap: int = config.RUN_MAX_GAP_FRAMES) -> list[tuple[int, int]]:
    """The (start, end) frames of each run of True among the valid frames; up to `max_gap` invalid frames in a row
    do not end a run, and a False valid frame does."""
    runs, start, gap, last_true = [], None, 0, 0
    for j in range(len(mask)):
        if not valid[j]:
            if start is not None:
                gap += 1
                if gap > max_gap:
                    runs.append((start, last_true + 1))
                    start, gap = None, 0
        elif mask[j]:
            if start is None:
                start = j
            last_true, gap = j, 0
        elif start is not None:
            runs.append((start, last_true + 1))
            start, gap = None, 0
    if start is not None:
        runs.append((start, last_true + 1))
    return runs


def _tolerant_error(rd: Redraw, frames: np.ndarray, k: int) -> np.ndarray:
    """|measured - predicted(t + tau) - offset - drift| for each frame, the smallest over |tau| <= k frames."""
    unit_offset = np.array([rd.offsets.get(int(u), np.nan) for u in rd.unit])
    best = np.abs(rd.residual[frames])
    n = len(rd.t)
    for shift in range(-k, k + 1):
        if shift == 0:
            continue
        j = np.clip(frames + shift, 0, n - 1)
        with np.errstate(invalid="ignore"):
            error = np.abs(fold(rd.measured[frames] - rd.predicted[j] - unit_offset[j]
                                - rd.drift_cents_per_s * rd.t[frames]))
        best = np.fmin(best, np.where((frames + shift >= 0) & (frames + shift < n), error, np.nan))
    return best


def centred(rd: Redraw) -> np.ndarray:
    """The residual with every frame of a vibrato note set to the note's median residual. The string writes a
    vibrato note as a swing about one pitch, so its centre is what the string says; frame by frame, a swing as wide as
    the step (dev hymns: 60-140 cents peak to peak, steps 80-240) gives a phrase sung mostly in vibrato a median error
    near the bar on its own (held-out 1862, 1886 and 1926: 0.41-0.47 steps). Other notes keep every frame's residual,
    so a note drawn partly over its neighbour still counts only the frames that are off."""
    out = rd.residual.copy()
    for k in np.flatnonzero([n.vibrato for n in rd.note_spans]):
        frames = np.flatnonzero((rd.note == k) & ~np.isnan(rd.residual))
        if len(frames):
            out[frames] = np.median(rd.residual[frames])
    return out


def phrase_stats(rd: Redraw) -> list[PhraseStats]:
    hop = rd.t[1] - rd.t[0] if len(rd.t) > 1 else 1.0
    at_centre = centred(rd)
    out: list[PhraseStats] = []
    last_signed: dict[int, float] = {}  # offset unit -> signed median residual (steps) of its last phrase
    for p, step in enumerate(rd.step_of_phrase):
        frames = np.flatnonzero(rd.phrase == p)
        compared = frames[~np.isnan(rd.residual[frames])] if len(frames) else frames
        if step is None or len(compared) < config.MIN_FRAMES:
            out.append(PhraseStats(None, None, None, None))
            continue
        residual = rd.residual[compared]
        unit = int(np.bincount(rd.unit[compared]).argmax())
        signed = float(np.median(residual)) / step
        join = abs(signed - last_signed[unit]) if unit in last_signed else None
        last_signed[unit] = signed
        # the longest run of frames more than RUN_BAD_STEPS off, each frame at its best within the time tolerance
        span = np.arange(frames[0], frames[-1] + 1)
        valid = ~np.isnan(rd.residual[span]) & (rd.phrase[span] == p)
        error = _tolerant_error(rd, span, int(round(config.RUN_TIME_TOL * rd.unit_of_phrase[p] / hop))) / step
        run = max((b - a for a, b in longest_run(error > config.RUN_BAD_STEPS, valid & ~np.isnan(error))), default=0)
        med = float(np.median(np.abs(at_centre[compared])))
        out.append(PhraseStats(run_half_notes=run * hop / rd.unit_of_phrase[p], med_steps=med / step, join_steps=join,
                               med_cents=med))
    return out


def fails(s: PhraseStats) -> bool:
    """The phrase rule's pitch and join parts (the errors `run` writes for a phrase, motifs aside)."""
    return ((s.run_half_notes or 0.0) > config.RUN_HALF_NOTES or (s.med_steps or 0.0) > config.MED_STEPS
            or (s.join_steps or 0.0) > config.JOIN_STEPS)


def draw_and_judge(hymn: Hymn, track: PitchTrack, syllable_times: SyllableTimes, pulse: PulseUnit,
                   step: StepSize) -> tuple[Redraw, list[PhraseStats]]:
    """The redraw the check judges, and its phrase statistics. Every phrase first takes its own step section's step;
    only the phrases that then fail (`fails`) may take a neighbouring section's (the snap), and the redraw is fitted
    again. The step node can place a boundary up to a phrase from the true change, and a phrase left on the wrong side
    fails at the step it was given; a phrase that fits its own step keeps it. Its error at either step can be noise
    alone (two adjacent levels, much vibrato), and a snap made on noise moved held-out 1885 p7 off by 1.29 steps."""
    rd = draw(hymn, track, syllable_times, pulse, step, may_snap=())
    stats = phrase_stats(rd)
    failing = {p for p, s in enumerate(stats) if fails(s)}
    if failing:
        again = draw(hymn, track, syllable_times, pulse, step, may_snap=failing)
        if any(again.snapped):
            return again, phrase_stats(again)
    return rd, stats


def _placed(rd: Redraw, frames: np.ndarray, k: int) -> float | None:
    """How far the measured pitch sits from the line through a motif use's frames, in cents with its unit's offset
    left in: the median over the frames, with the use's stretch of line moved as a whole in time by the shift of at
    most `k` frames that fits it best (the smallest median |error|; on a tie, the smaller shift), among the shifts
    that leave MIN_FRAMES voiced frames. None when the use has fewer than MIN_FRAMES voiced frames at its own place: a
    shift only moves the comparison, and a use the tracker missed would be placed by its neighbours' frames (dev 404:
    one voiced frame of 42, placed through the note before it, 1.80 steps off on a correct string)."""
    offset = np.array([rd.offsets.get(int(u), np.nan) for u in rd.unit[frames]])
    line = rd.predicted[frames] + offset
    best: tuple[float, float] | None = None
    for shift in sorted(range(-k, k + 1), key=abs):  # 0 first
        sung = frames + shift
        inside = (sung >= 0) & (sung < len(rd.t))
        with np.errstate(invalid="ignore"):
            error = fold(rd.measured[sung[inside]] - line[inside] - rd.drift_cents_per_s * rd.t[sung[inside]])
        kept = ~np.isnan(error)
        if kept.sum() < config.MIN_FRAMES:
            if shift == 0:
                return None
            continue
        fit = float(np.median(np.abs(error[kept])))
        if best is None or fit < best[0]:
            best = (fit, float(np.median(error[kept] + offset[inside][kept])))
    return None if best is None else best[1]


def motif_pairs(rd: Redraw) -> list[MotifPair]:
    """Each motif use is placed by its measured start pitch (its frames, through its shape) against the pitch the string
    gives it, in the hymn's frame. Uses of one label in different chains are paired; they should agree.

    A use is measured with the run rule's time tolerance (RUN_TIME_TOL half notes of its phrase), its stretch of line
    moved as a whole (`_placed`). The syllable times fix only where each syllable starts and ends, and its notes are
    spread evenly between; a singer who holds one note longer moves the rest of the syllable. Frame by frame, a motif of
    short notes sung that late met its neighbours' levels: held-out 2078's #3+1, four beads of 0.25 half notes sung
    0.29 half notes after a long note held 15% longer, sat 0.86-1.00 steps from its other uses on a correct string. One
    shift for the whole use keeps its shape, so it cannot take up a level that is wrong; frame by frame, a frame near a
    move could find the right level next to it."""
    hop = rd.t[1] - rd.t[0] if len(rd.t) > 1 else 1.0
    uses = []
    for m in rd.motif_spans:
        notes = rd.note_spans[m.first_note:m.end_note]
        first = notes[0]
        if first.step_cents is None or first.cents is None:
            continue
        frames = np.flatnonzero((rd.t >= first.start_s) & (rd.t < notes[-1].end_s) & ~np.isnan(rd.predicted)
                                & (rd.unit >= 0))
        placed = _placed(rd, frames, int(round(config.RUN_TIME_TOL * rd.unit_of_phrase[first.phrase] / hop)))
        if placed is None:
            continue
        measured = placed + first.cents  # the line at its first note, plus how far the measured pitch sits from the
        # line through the use's frames
        expected = first.cents + (m.expected_level - first.level) * first.step_cents
        uses.append((m, first, measured - expected))  # cents
    pairs = []
    for i, (a, na, da) in enumerate(uses):
        for b, nb, db in uses[i + 1:]:
            if a.label == b.label and a.chain != b.chain:
                pairs.append(MotifPair(a.label, (na.phrase, nb.phrase), na.section == nb.section,
                                       (db - da) / ((na.step_cents + nb.step_cents) / 2)))
    return pairs


def pulse_mismatch(hymn: Hymn, syllable_times: SyllableTimes, pulse: PulseUnit) -> float:
    """The median over phrases of |log(span / (written length x unit))|: the span runs from the phrase's first syllable
    start to its last syllable end, the length counts every event between, each at its phrase's pulse unit. A phrase
    with no syllable has no span and does not count. 0 when no phrase has one."""
    ev = _events_of(hymn)
    times = np.array([[s.start_s, s.end_s] for s in syllable_times.syllables])
    _, _, unit = _layout(ev, times, _ByTime(pulse.sections, [s.half_note_s for s in pulse.sections]))
    weight = ev.length * unit[ev.phrase]
    syllable_phrase = np.array([ev.phrase[first] for first in ev.syl_first])
    logs = []
    for p in range(ev.n_phrases):
        ks = np.flatnonzero(syllable_phrase == p)
        if len(ks):
            span = times[ks[-1]][1] - times[ks[0]][0]
            written = weight[ev.syl_first[ks[0]]:ev.syl_last[ks[-1]] + 1].sum()
            logs.append(abs(np.log(span / written)))
    return float(np.median(logs)) if logs else 0.0
