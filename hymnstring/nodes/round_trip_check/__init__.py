"""Round-trip check: compares the string with the recording and the text.

Order: the track must reach the last syllable; then the text check (the string's written syllables against the
text's, exactly), and when they differ the phrases with a difference fail and the pitch is not checked. Otherwise
the string is redrawn on the syllable times with the step and pulse unit looked up by time (the line in cents, each
move counted at the step where it lands), fitted to the pitch track (one offset per chain in a step section, one drift
for the hymn) and compared phrase by phrase. A phrase that fails at its own step section's step may then take a
neighbouring section's (the step node can misplace a boundary by a phrase), and the redraw is fitted again; a phrase
that passes keeps its own step.

- `pitch:` a phrase fails when a stretch of its voiced frames is too long off the line, or its median error is too big
  (a vibrato note counts at its centre, the pitch the string gives it);
- `join:` ... or its error jumps from the previous phrase of its chain;
- `motif:` ... or a motif sung in it disagrees with its other uses in the same merged step section (adjacent input
  sections whose steps differ by under MERGE_LOG are one; merges chain, so a merged section can span input sections
  whose steps differ by more than MERGE_LOG, as in dev seed 209, where the three sections of 229, 219 and 209 cents are
  one). Their distance is taken in cents and divided by the pair's mean step. Across merged sections, a use's place
  carries about its level times the change in step, so such pairs are not compared. A use is placed with the run
  rule's time tolerance, its stretch of line moved as a whole: a note held longer moves the rest of its syllable.

What the check cannot say about a phrase is a caveat on it (a step section that drifts when refitted, a step taken from
the next section, nothing voiced, no step); what applies to the whole report (a suspect pulse unit, the resolution,
how many motif pairs span different merged step sections and were not compared) is a note. A step the check could not
confirm (a refit that failed) or took from a neighbour is a caveat too. All thresholds are in steps and
half notes: see `config`.

Known limits:
- Resolution: changes of RESOLUTION_HALF_NOTES half notes of line or more are checked. Smaller changes, and changes
  that leave the line the same (a missing re-sung note, two like syllables swapped), are not verified.
- Pitch-identical faults: the check cannot see these.
- The offsets and drift absorb a whole chain shifted by a constant, which only the motif check can see.
- Realism operating point: with node inputs, 136/200 held-out correct hymns were flagged (dev about 2/3). It is
  reported, not judged.
- Misplaced boundaries: a misplaced step or pulse boundary can fail correct phrases without a caveat (held-out: 18/200
  hymns with node inputs, all traced to node errors). The layout weights the notes inside a syllable by the phrase's
  pulse unit, and the run statistic is measured in that unit.
- A wrong step or pulse unit is reported as a caveat or a note, not as a string fault.
- Vibrato centre: it assumes a swing symmetric about the written pitch, and only on notes the string marks `~`.
  Natural vibrato on other notes is judged frame by frame.
- Motif time tolerance: a motif use sung more than RUN_TIME_TOL off its even layout can still fail a correct string.
  Its guard counts the use's own frames only at shift 0.
- Motif shifts and merges: motif uses are moved in time within RUN_TIME_TOL, and MU2 compares within a merged
  section. Merges chain, so a merged section can span input sections more than MERGE_LOG apart.
- Octave folding: an error of about an octave in cents folds to near zero.
- Leading notes: notes before the first syllable are not laid out.
- Untested on real singing: no real recording has a correct string yet, so the thresholds are untested on real
  singing (vibrato, slides, a tracker that misses notes). A cantor-approved string for the Conclusion of the
  Doxologies is the first real test.
- Slowing singers: a pulse unit that can't follow a slowing singer (the Midnight Doxology's median note rises from
  1.43 to 2.06 half notes) reaches this check as a duration mismatch.
- Snap rescue: a snap to a neighbouring step only rescues a phrase that fails at its own step; a phrase that passes at
  a wrong step keeps it. On dev it hid 3 of 5293 faults.
- Dev seeds were not blind: 300–599 shaped some Task 5 changes. The held-out run on 2200–2399 is the clean test.
- Review page (for later work): the page ignores `caveats` and `notes`, and caveat texts may contain "cents", which
  the page's no-pitch rule forbids. Showing them needs rewording.
"""

import numpy as np

from hymnstring.contracts import RoundTripInput, RoundTripReport
from hymnstring.contracts.judgement import PhraseCheck, StepCheck
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.round_trip_check import config
from hymnstring.nodes.round_trip_check.compare import draw_and_judge, motif_pairs, pulse_mismatch
from hymnstring.nodes.round_trip_check.redraw import Redraw
from hymnstring.nodes.round_trip_check.steps import refit_with_failures
from hymnstring.nodes.round_trip_check.text import text_errors
from hymnstring.notation import parse_hymn

MISMATCH = "pitch not checked: the string's syllables don't match the text"
RESOLUTION = (f"Checks changes of {config.RESOLUTION_HALF_NOTES} half notes of line or more; smaller changes, and "
              "changes that leave the pitch line the same (such as a missing re-sung note), are not verified.")


def _span(rd: Redraw, phrase: int) -> str:
    times = [(n.start_s, n.end_s) for n in rd.note_spans if n.phrase == phrase]
    return f"{min(a for a, _ in times):.1f}-{max(b for _, b in times):.1f} s" if times else "no notes"


def _section_of(rd: Redraw, phrase: int, steps: tuple[StepCheck, ...]) -> int | None:
    """The input step section holding the middle of the phrase's notes."""
    times = [(n.start_s + n.end_s) / 2 for n in rd.note_spans if n.phrase == phrase]
    if not times or not steps:
        return None
    mid = float(np.mean(times))
    return int(np.clip(np.searchsorted([s.start_s for s in steps], mid, side="right") - 1, 0, len(steps) - 1))


def _text_failure(data: RoundTripInput, errors: dict[int, list[str]]) -> RoundTripReport:
    phrases = tuple(
        PhraseCheck(phrase_id=phrase.phrase_id, passed=index not in errors, pitch_error_cents=None,
                    errors=tuple(errors.get(index, ())), caveats=() if index in errors else (MISMATCH,))
        for index, phrase in enumerate(data.string.phrases)
    )
    steps = tuple(StepCheck(start_s=s.start_s, end_s=s.end_s, estimated_cents=s.step_cents, drift_cents=None)
                  for s in data.step_size.sections)
    return RoundTripReport(steps=steps, phrases=phrases, notes=(MISMATCH,))


def run(data: RoundTripInput) -> RoundTripReport:
    hymn = parse_hymn(data.string.text)
    track, times = data.pitch_track, data.syllable_times.syllables
    if times and len(track.f0_hz) * track.hop_s < times[-1].end_s - config.TRACK_SLACK_S:
        raise ContractError(f"round_trip_check: the pitch track ({len(track.f0_hz) * track.hop_s:.1f} s) is shorter "
                            f"than the syllable times (last ends at {times[-1].end_s:.1f} s)")
    errors = text_errors(hymn, data.text)
    if errors:
        return _text_failure(data, errors)
    try:
        rd, stats = draw_and_judge(hymn, track, data.syllable_times, data.pulse_unit, data.step_size)
    except ValueError as error:  # the text matches the string, so the times are what disagree
        raise ContractError(f"round_trip_check: the syllable times disagree with the text: the text and the string "
                            f"have {len(data.text.syllables)} syllables, the times {len(times)} ({error})") from error
    steps, unconfirmed = refit_with_failures(rd, data.step_size)
    found: dict[int, list[str]] = {}
    for index, s in enumerate(stats):
        where = _span(rd, index)
        if s.run_half_notes is not None and s.run_half_notes > config.RUN_HALF_NOTES:
            found.setdefault(index, []).append(
                f"pitch: {s.run_half_notes:.2f} half notes in a row more than {config.RUN_BAD_STEPS:g} steps off "
                f"(bar {config.RUN_HALF_NOTES:g}), at {where}")
        if s.med_steps is not None and s.med_steps > config.MED_STEPS:
            found.setdefault(index, []).append(
                f"pitch: median error {s.med_steps:.2f} steps (bar {config.MED_STEPS:g}), at {where}")
        if s.join_steps is not None and s.join_steps > config.JOIN_STEPS:
            found.setdefault(index, []).append(
                f"join: the pitch jumps {s.join_steps:.2f} steps from the previous phrase of its chain "
                f"(bar {config.JOIN_STEPS:g}), at {where}")
    notes = []
    pairs = motif_pairs(rd)
    worst: dict[tuple[int, int, int], float] = {}  # (phrase, label, other phrase) -> the largest distance
    for pair in pairs:
        a, b = pair.phrases
        if pair.same_section and abs(pair.d_steps) > config.MOTIF_STEPS:
            for mine, other in ((a, b), (b, a)):
                key = (mine, pair.label, other)
                worst[key] = max(worst.get(key, 0.0), abs(pair.d_steps))
    for (mine, label, other), d in worst.items():
        found.setdefault(mine, []).append(
            f"motif: motif {label} sits {d:.2f} steps from its use in "
            f"{data.string.phrases[other].phrase_id} (bar {config.MOTIF_STEPS:g}), at {_span(rd, mine)}")
    if across := sum(not pair.same_section for pair in pairs):
        notes.append(f"{across} motif pair{'s span' if across > 1 else ' spans'} different step sections and "
                     f"{'were' if across > 1 else 'was'} not compared")
    mismatch = pulse_mismatch(hymn, data.syllable_times, data.pulse_unit)
    if mismatch > config.PULSE_SUSPECT:
        notes.insert(0, f"pulse unit suspect: the phrase lengths differ from the written lengths by a factor of "
                        f"{np.exp(mismatch):.2f} (median); a wrong pulse unit can fail correct phrases")
    notes.append(RESOLUTION)
    phrases = []
    for index, phrase in enumerate(data.string.phrases):
        caveats = []
        has_notes = any(n.phrase == index for n in rd.note_spans)
        if not has_notes:
            caveats.append("pitch not checked: the phrase has no notes")
        elif rd.step_of_phrase[index] is None:
            caveats.append("pitch not checked: no step estimate for this phrase")
        elif stats[index].med_steps is None:
            caveats.append("pitch not checked: no pitch to compare in this phrase (unvoiced or too short)")
        if rd.snapped[index]:
            caveats.append("step taken from the neighbouring step section, which fits this phrase better")
        mine = [n.input_section for n in rd.note_spans if n.phrase == index]
        if mine and data.step_size.sections[mine[0]].step_cents is None and rd.step_of_phrase[index] is not None:
            caveats.append("step borrowed from the neighbouring section")
        section = _section_of(rd, index, steps)
        if section is not None:
            if unconfirmed[section]:
                caveats.append("step not confirmed: the section could not be refitted")
            check = steps[section]
            if check.drift_cents is not None and abs(check.drift_cents) > config.DRIFT_SUSPECT * check.estimated_cents:
                caveats.append(f"step suspect: refitting section {check.start_s:.1f}-{check.end_s:.1f} s moves its "
                               f"step from {check.estimated_cents:.0f} to "
                               f"{check.estimated_cents + check.drift_cents:.0f} cents "
                               f"({check.drift_cents / check.estimated_cents:+.0%})")
        phrases.append(PhraseCheck(phrase_id=phrase.phrase_id, passed=index not in found,
                                   pitch_error_cents=stats[index].med_cents, errors=tuple(found.get(index, ())),
                                   caveats=tuple(caveats)))
    return RoundTripReport(steps=steps, phrases=tuple(phrases), notes=tuple(notes))


NODE = Node("round_trip_check", RoundTripInput, RoundTripReport, run)
