"""Pulse unit: the size of the half note, per section.

Each section's `confidence` is the posterior of its chosen unit against half and double it, under the
model, with the prior applied to each duration. It saturates near 1 as a section grows and is not
calibrated: on dev, all 63 sections more than 10% off had confidence of 0.99 or more. Downstream nodes
must not gate on it.

Known limits.
- No outlier floor: a duration longer than 4 half notes can create a stray section or flip the unit.
  Such durations come from a held final note (the aligner's `hold_last` allows up to 8 s), merged
  notes, or a mid-text `catch_all` span, which `durations` doesn't cut at.
- Real durations are continuous: on the real doxology the units varied 2.1 times within a verse, all at
  confidence 1.00, against the plan's sanity bar of a steady 0.2 to 0.7 s.
- Stray sections: on dev, 449 sections were found against 399 true, and the case-based score doesn't
  see them.
- The way forward is an owner decision: a redesign would use split-half agreement or a fit-quality
  signal, and would be scored on fresh seeds 1200 to 1399.
"""

from hymnstring.contracts import PulseInput, PulseUnit
from hymnstring.contracts.audio import PulseSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.sections import cut
from hymnstring.nodes.pulse_unit.unit import durations, fit, table

def _verse_starts(given: PulseInput) -> list[float]:
    """The start of the first syllable of each line whose verse differs from the line before."""
    times = {t.syllable_index: t.start_s for t in given.syllable_times.syllables}
    out, previous = [], None
    for line in given.text.lines:
        if previous is not None and line.verse_index != previous and line.first_syllable in times:
            out.append(times[line.first_syllable])
        previous = line.verse_index
    return out


def run(given: PulseInput) -> PulseUnit:
    syllables = given.syllable_times.syllables
    if not syllables:
        raise ContractError("pulse_unit: no notes to measure the pulse from")
    text_start, text_end = syllables[0].start_s, syllables[-1].end_s
    starts, d = durations(given.note_starts, text_end)
    inside = (starts >= text_start) & (starts < text_end)
    starts, d = starts[inside], d[inside]
    if len(d) == 0:
        raise ContractError("pulse_unit: no notes to measure the pulse from")
    rows = table(d)
    whole = fit(rows.sum(axis=0))
    duration = given.voice.duration_s
    if len(d) < config.MIN_FOR_CONFIDENCE:
        return PulseUnit(source="note_durations", sections=(
            PulseSection(start_s=0.0, end_s=duration, half_note_s=whole.half_note_s, confidence=0.0),))
    long_pause = config.LONG_PAUSE_HALVES * whole.half_note_s
    candidates = _verse_starts(given) + [
        b.end_s for b in given.note_starts.breaths if b.end_s - b.start_s >= long_pause]
    firsts = cut(starts, rows, candidates)
    edges = [0, *firsts, len(d)]
    bounds = [0.0]
    for k in firsts:
        if bounds[-1] < starts[k] < duration:
            bounds.append(float(starts[k]))
        else:
            edges.remove(k)
    bounds.append(duration)
    sections = []
    for (a, b), start, end in zip(zip(edges[:-1], edges[1:]), bounds[:-1], bounds[1:]):
        got = fit(rows[a:b].sum(axis=0))
        sections.append(PulseSection(start_s=start, end_s=end, half_note_s=got.half_note_s,
                                     confidence=got.confidence))
    return PulseUnit(source="note_durations", sections=tuple(sections))


NODE = Node("pulse_unit", PulseInput, PulseUnit, run)
