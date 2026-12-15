"""Step size: how big one level is, per section.

One step per pulse section, from the intervals between adjacent held notes inside it. A guess comes from
the spacing of clusters in the section's held pitches, and the comb is fitted only near it. `confidence` is
the share of moves that land on whole numbers of the fitted step, mapped from [0.5, 0.9] to [0, 1]. A
section gets `step_cents` None and confidence 0 when it has too few held notes or too few moves, when its
best step is at the grid's edge, or when its median move is more than `MAX_MOVE_STEPS` steps (the
plausibility guard). The pulse unit's own confidence is not used: only its section spans.

Known limits.
- It depends on the pulse node's sections. The pulse merges adjacent verses of like pace, so a step change
  at such a verse start is lost: on dev the chain scores 0.920 plain and 0.732 with realism, against 1.000
  and 0.837 on the true pulse sections, and a majority-step oracle on the pulse's sections caps it at 0.937
  and 0.892. A stray section splits a section's intervals between two estimates. So it misses the plan's 95%
  bar: the held-out check (seeds 1200-1399, run once on 2026-12-15) gave 0.900 within 10% on plain singing.
  With realism it passed: 0.742 within 10%, 0.880 within 20%, no step 0.000, a factor of 2 off 0.018.
- Real singing: on the Conclusion of the Doxologies the whole hymn's step is 148.7 c, verses 0-1 155.3 c and
  verses 2-3 140.9 c, and the median held move 1.14 steps. One verse at a time the steps still spread 1.7
  times (153.7, 160.5, 123.0 and 94.3 c), as the pulse's units do. Real moves look continuous (its
  confidence is 0.045, a hit share near chance), so which step is right needs a cantor.
- The lesson "May their holy blessing" fails the median-move bar (0.49 steps against 1 to 2): note onsets
  over-segment it, into many re-sung notes and sub-step moves.
- Close levels: steps under about 70 c are imprecise, and under 60 c may come out doubled. With 6 levels,
  8 c of scatter and the true intervals, 35 of 40 seeds are within 10% at 60 c, 11 at 50 c (3 doubled) and
  2 at 40 c (4 doubled). Synthetic steps are 80 to 240 c, and the real ones seen so far 145 to 220 c.
- The plausibility guard doesn't catch a step at half the true one, and a hymn whose typical move really
  is more than 3 steps gets None.
- Confidence is ranked, not calibrated: on dev it ranks sections within 10% above the rest with AUC 0.94
  plain and 0.81 with realism, but its value is not a probability.
- `real.py` leaves a half with too few held notes or moves ("too few") out of its ratio.
"""

from hymnstring.contracts import StepInput, StepSize
from hymnstring.contracts.audio import StepSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.step_size.held import held_pitches, intervals, section_cents
from hymnstring.nodes.step_size.step import estimate

SLACK_S = 0.5  # how far short of the last pulse section the pitch track may end


def run(given: StepInput) -> StepSize:
    track_end = len(given.pitch_track.f0_hz) * given.pitch_track.hop_s
    pulse_end = given.pulse_unit.sections[-1].end_s
    if track_end < pulse_end - SLACK_S:
        raise ContractError(
            f"step_size: the pitch track covers {track_end:.2f} s but the pulse sections run to {pulse_end:.2f} s")
    starts, cents = held_pitches(given.pitch_track, given.note_starts)
    sections = []
    for section in given.pulse_unit.sections:
        got = estimate(intervals(starts, cents, section.start_s, section.end_s),
                       section_cents(starts, cents, section.start_s, section.end_s))
        sections.append(StepSection(
            start_s=section.start_s, end_s=section.end_s,
            step_cents=None if got is None else got.step_cents,
            confidence=0.0 if got is None else got.confidence))
    return StepSize(sections=tuple(sections))


NODE = Node("step_size", StepInput, StepSize, run)
