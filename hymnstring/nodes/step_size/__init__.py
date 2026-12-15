"""Step size: how big one level is, per section.

Each pulse section is cut again where the step changes (at most `config.MAX_STEP_CUTS` times, where fitting
the intervals apart gains at least `config.STEP_CUT_GAIN` per interval, see `cuts`), so its step sections tile
it. Each step section gets one step, from the intervals between adjacent held notes inside it. A guess comes
from the spacing of clusters in the section's held pitches, and the comb is fitted only near it. `confidence` is
the share of moves that land on whole numbers of the fitted step, mapped from [0.5, 0.9] to [0, 1]. A
section gets `step_cents` None and confidence 0 when it has too few held notes or too few moves, when its
best step is at the grid's edge, or when its median move is more than `MAX_MOVE_STEPS` steps (the
plausibility guard). The pulse unit's own confidence is not used: only its section spans.

Known limits.
- It cuts each pulse section again where the step changes, at most twice and with at least 40 held intervals on
  each side, so a change nearer than that to a pulse boundary or to another cut is missed; a cut falls where the
  likelihood puts it, within a few notes (in the unit test's walks from 100 to 180 c, within 5 notes of the true
  change in 192 of 200). On dev the chain scores 1.000 plain and 0.789 with realism, against 0.882 and 0.707 with
  one step per pulse section. The held-out check on seeds 1600-1799, run once on 2026-12-15, passed: 0.973 within
  10% on plain singing (dev 1.000), its misses mostly near half the true step (a factor of 2 off 0.010); with
  realism 0.743 within 10%, 0.893 within 20%, no step 0.000, a factor of 2 off 0.017 (dev 0.018: the thinnest
  margin against the bar of 0.02). Seeds 1200-1399 were spent on Task 4's settings (Tasks 4 and 5:
  docs/superpowers/plans/2026-12-15-pulse-step-redesign.md), one step per pulse section:
  0.900 plain, which missed the 95% bar, and 0.742 with realism.
- It finds more step sections than true ones (417 for 401 on held-out plain singing, 411 with realism): a stray
  cut splits a section's intervals between two estimates.
- Real singing: on the Conclusion of the Doxologies the whole hymn's step is 148.7 c, verses 0-1 155.3 c and
  verses 2-3 140.9 c, and the median held move 1.14 steps. The node keeps it one step section (148.7 c); at a
  cut gain of 0.02 per interval it would cut it into 156.2 and 135.6 c. One verse at a time the steps still
  spread 1.7 times (153.7, 160.5, 123.0 and 94.3 c), as the pulse's units do. Real moves look continuous (its
  confidence is 0.045, a hit share near chance), so which step is right needs a cantor.
- The lesson "May their holy blessing" fails the median-move bar (0.49 steps against 1 to 2): note onsets
  over-segment it, into many re-sung notes and sub-step moves.
- Close levels: steps under about 70 c are imprecise, and under 60 c may come out doubled. With 6 levels,
  8 c of scatter and the true intervals, 35 of 40 seeds are within 10% at 60 c, 11 at 50 c (3 doubled) and
  2 at 40 c (4 doubled). Synthetic steps are 80 to 240 c, and the real ones seen so far 145 to 220 c.
- The plausibility guard doesn't catch a step at half the true one, and a hymn whose typical move really
  is more than 3 steps gets None.
- Confidence is ranked, not calibrated: on dev with realism it ranks sections within 10% above the rest with
  AUC 0.79 (plain singing on dev leaves none outside 10%), but its value is not a probability.
- `real.py` leaves a half with too few held notes or moves ("too few") out of its ratio, and a node section with
  no step out of the node sections' ratio.
"""

import numpy as np

from hymnstring.contracts import StepInput, StepSize
from hymnstring.contracts.audio import StepSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.cuts import inner_cuts, prefix
from hymnstring.nodes.step_size import config
from hymnstring.nodes.step_size.held import held_pitches, intervals, section_cents
from hymnstring.nodes.step_size.step import estimate, table

SLACK_S = 0.5  # how far short of the last pulse section the pitch track may end


def _spans(starts: np.ndarray, cents: np.ndarray, start_s: float, end_s: float) -> list[tuple[float, float]]:
    """[start_s, end_s) cut where the step changes, as spans in time order that tile it.

    Intervals are cut by `cuts.inner_cuts` on the step table. A cut at interval k starts a new span at held
    note k + 1, so the span before it holds exactly the intervals [.., k) that the cut measured, and interval k,
    which crosses the boundary, is in neither span. (Note k would do as well: over 1200 synthetic step changes
    either lands within 5 notes of the true change as often.)"""
    keep = (starts >= start_s) & (starts < end_s) & ~np.isnan(cents)
    held_starts = starts[keep]
    d = np.abs(np.diff(cents[keep]))
    if config.MAX_STEP_CUTS < 1 or len(d) < 2 * config.MIN_CUT_INTERVALS:
        return [(start_s, end_s)]
    cuts = inner_cuts(prefix(table(d)), 0, len(d), config.MIN_CUT_INTERVALS, config.STEP_CUT_GAIN,
                      config.MAX_STEP_CUTS)
    bounds = [start_s]
    for k in cuts:
        if bounds[-1] < held_starts[k + 1] < end_s:
            bounds.append(float(held_starts[k + 1]))
    bounds.append(end_s)
    return list(zip(bounds[:-1], bounds[1:]))


def run(given: StepInput) -> StepSize:
    track_end = len(given.pitch_track.f0_hz) * given.pitch_track.hop_s
    pulse_end = given.pulse_unit.sections[-1].end_s
    if track_end < pulse_end - SLACK_S:
        raise ContractError(
            f"step_size: the pitch track covers {track_end:.2f} s but the pulse sections run to {pulse_end:.2f} s")
    starts, cents = held_pitches(given.pitch_track, given.note_starts)
    sections = []
    for section in given.pulse_unit.sections:
        for a, b in _spans(starts, cents, section.start_s, section.end_s):
            got = estimate(intervals(starts, cents, a, b), section_cents(starts, cents, a, b))
            sections.append(StepSection(
                start_s=a, end_s=b,
                step_cents=None if got is None else got.step_cents,
                confidence=0.0 if got is None else got.confidence))
    return StepSize(sections=tuple(sections))


NODE = Node("step_size", StepInput, StepSize, run)
