"""Step size: how big one level is, per section.

One step per pulse section, from the intervals between adjacent held notes inside it. A guess comes from
the spacing of clusters in the section's held pitches, and the comb is fitted only near it. `confidence` is
the share of moves that land on whole numbers of the fitted step, mapped from [0.5, 0.9] to [0, 1]. A
section gets `step_cents` None and confidence 0 when it has too few held notes or too few moves, when its best step is at the grid's
edge, or when its median move is more than `MAX_MOVE_STEPS` steps (the plausibility guard). The pulse
unit's own confidence is not used: only its section spans.

Known limits.
- Real recordings: on the real doxology the steps per section were 51, 42 and 53 cents against median
  moves of 170 to 205. Sub-step moves (ornaments, notes caught mid-glide) and a continuum of real move
  sizes pull the fit to a common divisor.
- The plausibility guard turns such a step, under a third of the median move, into None. It doesn't
  catch a step at half the true one (100 or 86 against about 200), and a hymn whose typical move really
  is more than 3 steps gets None.
- Confidence is a hit share, not a calibrated probability. (The old likelihood-share confidence did not
  separate right from wrong: 5 of 9 wrong dev sections scored 0.99 or more.) Task 4 measures the new one.
- The synthetic test is blind to all this, because the synthesiser's moves are exact whole multiples of
  the step.
- It depends on the pulse node's sections: a merged section mixes two steps, and a stray one splits a
  section's intervals between two estimates.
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
