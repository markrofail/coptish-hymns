"""Step size: how big one level is, per section.

One step per pulse section, from the intervals between adjacent held notes inside it. `confidence` is
the best step's share of the likelihood among the curve's local maxima. A section with too few held
notes or too few moves gets `step_cents` None and confidence 0. The pulse unit's own confidence is not
used: only its section spans."""

from hymnstring.contracts import StepInput, StepSize
from hymnstring.contracts.audio import StepSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.step_size.held import held_pitches, intervals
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
        got = estimate(intervals(starts, cents, section.start_s, section.end_s))
        sections.append(StepSection(
            start_s=section.start_s, end_s=section.end_s,
            step_cents=None if got is None else got.step_cents,
            confidence=0.0 if got is None else got.confidence))
    return StepSize(sections=tuple(sections))


NODE = Node("step_size", StepInput, StepSize, run)
