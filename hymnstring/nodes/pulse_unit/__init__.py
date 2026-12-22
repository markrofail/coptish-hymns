"""Pulse unit: the size of the half note, per section.

Sections are cut by log-likelihood gain per note (see `sections`). Each section's `confidence` comes
from `unit.confidence`, by `config.CONFIDENCE_RULE`: the agreement of the units fitted to its two
halves, or how well the comb explains its durations, so it separates a right unit from a wrong one.

Known limits.
- On held-out synthetic singing it passes the plan's bars: the check on seeds 1600-1799, run once on 2026-12-15,
  gave 0.978 within 10% on plain singing (dev 0.970), weakest without wobble (0.956) and with three sections
  (0.965); with realism 0.808 within 10%, 0.925 within 20%, octave errors 0.015, 371 sections found for 401.
  Seeds 1200-1399 were spent on Task 4's settings (Tasks 4 and 5: docs/superpowers/plans/2026-12-15-pulse-step-redesign.md;
  SIG_CUT 0.11, CUT_GAIN_PER_NOTE 0.05): 0.945 plain, which missed the 95% bar, and 0.799 with realism.
- Units at the wrong multiple are the biggest kind of miss on dev: a verse, or a piece split off by an inner cut,
  fitted at twice or half its unit (or 4/3 or 5/3), nearly always with echo, after which a whole verse may also
  merge with the neighbour it now matches. Two changes aimed at them were tried and not kept: a floor in the
  duration likelihood (it moved misses around rather than removing them, doubled the octave errors with realism,
  and from 1e-4 broke the Conclusion's split-half), and dropping inner cuts whose pieces are an octave apart (inner
  cuts rescue the rest of such a verse: without them the whole verse flips).
- No outlier floor, then: a duration longer than 4 half notes can create a stray section or flip the unit.
  Such durations come from a held final note (the aligner's `hold_last` allows up to 8 s), merged
  notes, or a mid-text `catch_all` span, which `durations` doesn't cut at.
- The units of real singing still spread: fitted one verse at a time, the four verses of the Conclusion of
  the Doxologies (one tune) get 0.145, 0.202, 0.206 and 0.160 s, 1.42 times apart. The node gives them one
  section (0.161 s) because their verse cuts gain too little per note once the weaker cuts are merged away: at
  SIG_CUT 0.09 it is one section from CUT_GAIN_PER_NOTE 0.11, and 0.13 is used; at CUT_GAIN_PER_NOTE 0.10 (same
  SIG_CUT 0.09) it splits into 5 sections (max/min 2.05). Before any merge its verse-0/1 cut gains 0.126 per
  note (merge_look.log: pair 84, 167 notes), more than some true changes of pace on dev (0.037 and 0.085 per
  note, units 1.07 and 1.21 times apart); the merge loop first removes the 0.0004 cut between verses 1 and 2,
  then recomputes the gains on the wider pairs, and what is left is below the bar, so those merge too.
- Which real unit is right needs a cantor: 0.161 s puts the median note at 1.55 to 1.86 half notes, but real
  durations show no grid, so a unit near the median note itself (0.25 to 0.30 s) can't be ruled out.
- The lesson "May their holy blessing" fails the median-note bar (0.70 half notes against 1 to 2): note
  onsets over-segment it.
- Confidence is ranked, not calibrated: on dev it ranks sections within 10% above the rest with AUC 0.84
  plain and 0.72 with realism, but its value is not a probability. The Conclusion's section gets 0.07.
- Merging verses of like pace hides any step change there; the step node cuts these sections again where the
  step changes.
- `real.py` leaves a verse with too few notes ("too few") out of its ratio.
"""

from hymnstring.contracts import PulseInput, PulseUnit
from hymnstring.contracts.audio import PulseSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.sections import cut
from hymnstring.nodes.pulse_unit.unit import confidence, durations, fit, table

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
    rows_cut = table(d, config.SIG_CUT)
    whole = fit(rows.sum(axis=0))
    duration = given.voice.duration_s
    if len(d) < config.MIN_FOR_CONFIDENCE:
        return PulseUnit(source="note_durations", sections=(
            PulseSection(start_s=0.0, end_s=duration, half_note_s=whole.half_note_s, confidence=0.0),))
    long_pause = config.LONG_PAUSE_HALVES * whole.half_note_s
    candidates = _verse_starts(given) + [
        b.end_s for b in given.note_starts.breaths if b.end_s - b.start_s >= long_pause]
    firsts = cut(starts, rows_cut, candidates, flat=table(d, config.SIG_CUT, flat=True))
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
                                     confidence=confidence(d[a:b], got)))
    return PulseUnit(source="note_durations", sections=tuple(sections))


NODE = Node("pulse_unit", PulseInput, PulseUnit, run)
