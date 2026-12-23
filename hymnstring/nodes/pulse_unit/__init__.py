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
  Those held-out figures predate the pulse fix (2026-12-22: `TAIL_FLOOR` and `INNER_MIN_NOTES`). With seeds
  1000-1799 spent, the fix was checked on dev: 0.970 within 10% plain (unchanged); with realism 0.789 within 10%,
  0.925 within 20%, octave errors 0.013 (was 0.008), 344 sections found for 399; the Conclusion passes with
  split-half 0.887 (was 0.801). On the interpreter's one-tempo hymns (four phrases), dev seeds 4000-4049 went
  from 44/50 to 50/50 one section within 10%. A fresh realism held-out check on seeds 6000-6199, run once on
  2026-12-22 at the fix's final code, passed every realism bar: 0.815 within 10%, 0.945 within 20%, octave errors
  0.008 (3 of 399), 336 sections found for 399 (hymn by hymn, 13 of 200 had an extra section). So the octave bar
  has held-out margin (0.008 against 0.02, below dev's 0.013), unlike the projection from dev plus the last
  held-out gap (about 0.020).
- The first round's held-out check, on interpreter hymns 5000-5099 (run once, 2026-12-22, `evaluate --hymns
  interpreter`), was on an earlier guard for inner cuts (`INNER_FLAT_GAIN_PER_NOTE`, below): 0.990 within 10% and
  no octave errors, but 3 of 100 hymns had an extra section, which fails that bar, all from inner cuts. The final
  code's check on interpreter hymns 5100-5199 (run once, 2026-12-22, at b47d228) fails the same bar: 0.990 one
  section within 10% (5149 at x0.849, onset errors) and no octave errors, but 2 of 100 hymns had an extra section,
  both the same on the true notes. In 5115 a long rest made a candidate cut and the 30 mostly fast notes after
  it fit at x0.51 (gain 0.211 per note against CUT_GAIN_PER_NOTE 0.13); in 5152 a run of exactly 30 fast notes
  was cut off at x0.50 by an inner cut (0.309 per note). So on one-tempo hymns about 2 to 3 in 100 still get an
  extra section. 5115's shape is an xfail known limit in `tests/test_pulse_unit_node.py`; 5152's is now merged by
  the octave merge (below).
- Out-of-range durations. At each candidate unit, a duration shorter than the shortest length or longer than the
  longest scores at least `TAIL_FLOOR` (durations between lengths get no floor). Before the fix one of them
  could flip a hymn or make a section: on the interpreter's dev hymns a 6.1-half-note rest (two pauses) doubled
  4011, an 8.6-half-note merged note doubled 4023, five spurious splits of 0.1 half notes pulled 4029 to x0.59,
  and spurious splits made inner cuts in 4005 and 4017. The floor is a trade, since out-of-range durations are
  also the evidence against half the unit in a hymn of mostly fast notes (4033 flips from 1e-4) and against
  merging verses of different pace: with realism, three dev sections that already missed now land near half
  their unit, hence the octave errors above. It also costs one weak inner change of x2 of 40 in the node tests.
  A floor everywhere, log(mix + floor), was tried in the redesign and not kept (it moved misses around and from
  1e-4 broke the Conclusion's split-half). The floor bounds one outlier, not a cluster: three spurious splits in
  a row still made an inner cut in held-out 5062 (`tests/pulse_unit_cases.py`, an xfail known limit).
- Inner cuts are only partly guarded. Over twenty-odd notes, a run of 2/3 or 1/2 notes or a few spurious splits
  can look like a change of pace, because the length prior finds fast notes unlikely (4018 on onset and true
  notes, 4008 on true notes). An inner cut must now leave `INNER_MIN_NOTES` (30) notes on each side. That trades
  such extra sections on one-tempo hymns against true inner changes of pace with fewer than 30 notes on a side,
  which are missed, and a run of fast notes of 30 or more can still be cut unless the octave merge (below) drops the
  cut, as it does in held-out 5152. The first round's guard kept
  an inner cut only if it also gained 0.05 per note with a flat length prior. It could not separate the two
  cases: its spurious cuts on held-out gained 0.087 to 0.116 per note, true x2 changes on dev as little as 0.079.
  It cost true x2 changes (4 of 40 node-test verses missed, against 1 before the fix and 2 now) and still left
  about 3 of 100 one-tempo hymns with an extra section. Cuts at verse starts and long pauses are not guarded at
  all (guarding them with the flat prior cost a section or two on dev), so a run of fast notes right after a
  long pause can still make a section (held-out 5115).
- The octave merge (2026-12-23, `sections.merge_octaves`) drops an inner cut whose two pieces fit units about 2:1
  apart when the faster piece's own durations, scored with a flat length prior, fit twice its unit better than its
  own by at least OCTAVE_EVIDENCE per note. The split then rests on the length prior alone, which finds a run of
  fast notes unlikely, against the durations: a 3 or 4 (out of range at half the unit) or 2/3 notes (4/3, off its
  comb) among the fast ones. It fixed 2 of the 3 octave splits on the interpreter hymns 5200-5299 (5242 and 5276,
  0.146 and 0.133 per note) and the 5152 shape (0.071), and changed nothing on A, B, 4000-4049 or the node tests'
  inner changes (config.py has the figures). On fresh held-out seeds, run once at its final code, it changed
  nothing on the onset notes. With realism, 6400-6599 passed every realism bar: 0.818 within 10%, 0.960 within 20%,
  octave errors 0.007 (3 of 401), 341 sections found for 401 (7 hymns with an extra section); on the true notes it
  merged one extra section (6594). The interpreter hymns 5400-5499 gave 97/100 one section within 10% but fail the
  octave bar (0.030) and the extra-section bar (1 hymn), as without the merge: 5401 (x1.94) and 5455 (x0.51) are
  whole hymns at the wrong octave, the same on the true notes, and in 5422 a long pause cuts off 24 notes fitted at
  x2.02, a protected cut whose slower piece is the wrong one.
  Its limits:
  - A run of fast notes whose durations all sit on both units' combs (1/2, 1 and 2 at the slower unit) gives no
    evidence either way, and neither does a true change of x0.5 whose faster notes do (seed 4 of the node tests'
    x0.5 changes, +0.0006 per note). So such splits stay: 5232's faster piece even fits its own unit better (by
    0.037 per note), an xfail known limit. Telling those apart would need more than durations: fast notes grouped
    into whole beats would tell in the synthesiser's hymns, but long runs under tempo drift and onset errors blur
    that, and real singing shows no grid.
  - Onset errors can fake the evidence: a merged note or two rests in a row, out of range at the faster unit, speak
    for twice it. That is why cuts at verse starts and long pauses are never merged (a true change at a verse start,
    B seed 2 on the true notes, shows +0.241); an inner true change with such errors in its faster piece would
    merge (none on dev).
  - Only the faster piece is judged, so a split whose slower piece is the wrong one (a run of long notes fitted at
    twice the unit, A seed 95) stays.
  - The evidence hangs on the faster piece's best unit, which a few short durations can move: rounding 5276's
    durations to 0.01 moves that unit 6% and halves the evidence (0.133 to 0.065).
- Units at the wrong multiple are still the biggest kind of miss on dev: a verse, or a piece split off by an
  inner cut, fitted at twice or half its unit (or 4/3 or 5/3), nearly always with echo, after which a whole verse
  may also merge with the neighbour it now matches. Dropping every inner cut whose pieces are an octave apart was
  tried and not kept (inner cuts rescue the rest of such a verse: without them the whole verse flips); the octave
  merge (above) drops one only on the faster piece's own evidence.
- Extra sections hymn by hymn. The realism bar sums sections over hymns, so a merge in one hymn can hide an extra
  cut in another: on dev, 10 of 200 plain and 11 of 200 realism hymns still have more sections than true (19 and
  27 before the fix). `evaluate` prints that count beside the sums.
- A held final note (the aligner's `hold_last` allows up to 8 s) or a mid-text `catch_all` span, which
  `durations` doesn't cut at, is floored like any out-of-range duration, but several in one section still pull.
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
  onsets over-segment it. Its split-half fell from 0.963 to 0.738 with the pulse fix (it is reported, not judged).
- Confidence is ranked, not calibrated: on dev it ranks sections within 10% above the rest with AUC 0.86
  plain and 0.73 with realism (0.84 and 0.72 before the pulse fix), but its value is not a probability. The
  Conclusion's section gets 0.07.
- Merging verses of like pace hides any step change there; the step node cuts these sections again where the
  step changes.
- `real.py` leaves a verse with too few notes ("too few") out of its ratio.
"""

import numpy as np

from hymnstring.contracts import PulseInput, PulseUnit
from hymnstring.contracts.audio import PulseSection
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.sections import cut, merge_octaves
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
    firsts = cut(starts, rows_cut, candidates)
    snapped = {int(k) for k in np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")}
    firsts = merge_octaves(d, rows, firsts, snapped)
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
