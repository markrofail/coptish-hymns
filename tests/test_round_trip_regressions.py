"""Regression cases for the round-trip check, on the step node's test hymns (`step_size.evaluate.test_settings`), as
in the evaluation. The held-out misses of 2026-12-16 are seeds 1862, 1885, 1886 and 1926, and of 2026-12-22 seed 2078
(spent, so usable here); 1, 4, 23, 197, 208, 209, 404, 435, 506 and 586 are dev seeds. Every case runs on the
synthesiser's own values, with the pitch node's track read from the evaluation's cache where the miss needs it (skipped
when that cache is absent): no audio model runs."""

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from hymnstring.contracts import PitchTrack, RoundTripInput
from hymnstring.contracts.audio import PulseSection, PulseUnit, StepSize
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.nodes.round_trip_check import config, redraw, run
from hymnstring.nodes.round_trip_check.compare import fails, motif_pairs, phrase_stats
from hymnstring.nodes.round_trip_check.evaluate import FAULTS_PER_KIND
from hymnstring.nodes.round_trip_check.faults import plant, to_string
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.nodes.step_size.evaluate import test_settings as step_test_settings
from hymnstring.notation import FlatNote, Motif, parse_hymn, walk_chains
from hymnstring.synth import true_values

CACHE = Path(__file__).resolve().parents[1] / "work" / "rt-eval-cache" / "plain"
SNAPPED = "step taken from the neighbouring step section, which fits this phrase better"


def true_input(seed: int, **replace_parts) -> RoundTripInput:
    """The check's input from the synthesiser's true values, with its exact pitch track."""
    string, settings = step_test_settings(seed)
    truth = true_values(string, settings)
    parts = dict(string=string, text=synthetic_text(string, settings), pitch_track=truth.pitch_track,
                 pulse_unit=truth.pulse_unit, step_size=truth.step_size, syllable_times=truth.syllable_times)
    return RoundTripInput(**(parts | replace_parts))


def node_track(seed: int) -> PitchTrack:
    """The pitch node's track for the seed, as the evaluation cached it."""
    path = CACHE / f"{seed}.json"
    if not path.exists():
        pytest.skip(f"no cached pitch track for seed {seed} (run the evaluation once to make it)")
    return PitchTrack.model_validate(json.loads(path.read_text())["track"])


def failing(report):
    return {(c.phrase_id, e) for c in report.phrases for e in c.errors}


@pytest.mark.parametrize("seed, phrase", [(1862, 1), (1886, 11), (1926, 2)])
def test_a_phrase_sung_mostly_in_vibrato_is_judged_at_its_notes_centres(seed, phrase):
    """Held-out misses: 78-100% of the phrase is vibrato 128-135 cents wide over a step of 84-105 cents. Frame by
    frame the swing alone gave a median error of 0.38-0.47 steps (bar 0.4); at the notes' centres it is a small share
    of the bar."""
    given = true_input(seed)
    hymn = parse_hymn(given.string.text)
    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    assert any(e.kind == "vibrato" for w in walk_chains(hymn) if w.index == phrase for e in w.flat.events
               if isinstance(e, FlatNote))

    report = run(given)

    assert failing(report) == set()
    check = report.phrases[phrase]
    assert check.pitch_error_cents / rd.step_of_phrase[phrase] < config.MED_STEPS / 2, check


@pytest.mark.parametrize("seed", [1862, 1885, 1886, 1926])
def test_the_held_out_misses_pass_with_the_pitch_nodes_track(seed):
    """The four correct strings that failed on the held-out run, with the same pitch track (true step and pulse)."""
    report = run(true_input(seed, pitch_track=node_track(seed)))

    assert failing(report) == set()
    assert not any(SNAPPED in c.caveats for c in report.phrases)


def test_a_phrase_that_fits_its_own_step_keeps_it():
    """Dev seed 197, exact track: p2 holds two adjacent levels, so its error is noise at either step and it snapped to
    the next section's (the held-out 1885 p7 did the same and failed by 1.29 steps); the snap moved the motif uses
    after it by over half a step."""
    report = run(true_input(197))

    assert failing(report) == set()
    assert not any(SNAPPED in c.caveats for c in report.phrases)


def test_a_phrase_that_fails_at_its_own_step_can_still_take_a_neighbours():
    """The step boundary placed one phrase early, as the step node can: the phrase left on the wrong side fails at the
    step it was given and takes the neighbouring section's, with the caveat. Dev seed 4: 177 and 240 cents."""
    given = true_input(4)
    first, second = given.step_size.sections
    hymn = parse_hymn(given.string.text)
    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    early = min(n.start_s for n in rd.note_spans if n.phrase == 5)  # p6, the last phrase of the first section
    moved = StepSize(sections=(first.model_copy(update={"end_s": early}),
                               second.model_copy(update={"start_s": early})))

    moved_input = given.model_copy(update={"step_size": moved})
    unsnapped = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, moved, may_snap=())
    assert fails(phrase_stats(unsnapped)[5]), "the test needs p6 to fail at the step it was given"

    assert not any(draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, moved).snapped), \
        "draw()'s default lets no phrase snap, as run's first pass"
    assert any(draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, moved, may_snap={5}).snapped)

    report = run(moved_input)

    assert SNAPPED in report.phrases[5].caveats
    assert report.phrases[5].passed, report.phrases[5].errors


def test_a_syllable_sung_across_a_tempo_change_is_laid_out_at_each_phrases_tempo():
    """Dev seed 208: one syllable runs from p5 through p6 into p7, across the tempo change at p7. Laid out at one
    tempo, most of p6 fell after the change, so p6 took the slow unit and p5 and p6 were drawn up to 0.9 s late."""
    given = true_input(208)
    hymn = parse_hymn(given.string.text)

    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    report = run(given)

    fast, slow = (s.half_note_s for s in given.pulse_unit.sections)
    assert rd.unit_of_phrase[4:7] == (fast, fast, slow)
    assert failing(report) == set()


def test_a_layout_that_cycles_takes_the_earliest_state_of_the_cycle_whatever_the_pass_cap(monkeypatch):
    """Dev seed 32 with the pulse node's own sections: p7's share of time swings between the fast and slow section on
    every pass (never settles), so the cap decided the verdict (p7 failed at 4 passes, passed at 3 and 5). A repeated
    assignment now stops the loop at the earliest state of the cycle: pass 0's, which matches the truth."""
    given = true_input(32)
    node_pulse = PulseUnit(source="note_durations", sections=(
        PulseSection(start_s=0.0, end_s=32.13298018422463, half_note_s=0.24870316717168428, confidence=1.0),
        PulseSection(start_s=32.13298018422463, end_s=118.6366875, half_note_s=0.3425612212744445, confidence=1.0)))
    hymn = parse_hymn(given.string.text)

    units = {}
    for passes in (3, 4, 5):
        monkeypatch.setattr(redraw, "LAYOUT_PASSES", passes)
        units[passes] = draw(hymn, given.pitch_track, given.syllable_times, node_pulse, given.step_size).unit_of_phrase

    assert units[3] == units[4] == units[5]
    assert units[3][5:7] == (node_pulse.sections[0].half_note_s, node_pulse.sections[1].half_note_s)  # as the truth


def test_a_long_note_just_past_a_tempo_change_does_not_carry_its_phrase_over():
    """Dev seed 23: p12's last note ran 77.03-77.77 s drawn at the next section's unit, against 77.03-77.38 s sung.
    Counted whole at its middle (77.40 s, past the change at 77.38 s) it held p12 in the next section, a layout that
    agreed with itself; shared by overlap, 0.88 s of p12 lies before the change and 0.39 s after."""
    given = true_input(23)
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
              given.step_size)

    assert rd.unit_of_phrase[11] == given.pulse_unit.sections[1].half_note_s
    assert rd.step_of_phrase[11] == given.step_size.sections[1].step_cents
    assert not any(rd.snapped)


def test_steps_that_merge_are_each_drawn_at_their_own_step():
    """Dev seed 209: 229, 219 and 209 cents, each under 5% (MERGE_LOG) from the next, are one offset unit per chain.
    Drawn at their mean, 219, the line was 10 cents a level off at either end and p7 failed its join (0.40 steps);
    drawn as the synthesiser sings, each move at the step where it lands, the unit is exact."""
    given = true_input(209)
    steps = [s.step_cents for s in given.step_size.sections]
    assert all(abs(np.log(b / a)) < config.MERGE_LOG for a, b in zip(steps, steps[1:]))

    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
              given.step_size)
    report = run(given)

    assert {n.section for n in rd.note_spans} == {0}
    assert set(rd.step_of_phrase) == set(steps)
    assert failing(report) == set()
    assert max(p.pitch_error_cents or 0.0 for p in report.phrases) < config.MED_STEPS / 4 * min(steps)


def test_a_motif_used_in_two_merged_sections_is_judged_in_one(seed=197):
    """Dev seed 197, the synthesiser's exact track: p7 (162 cents) and p16 (169 cents) are two input sections within
    MERGE_LOG, so one merged section. A correct string must pass the motif check there, and the pairs across the two
    input sections are compared (in cents over their mean step): 0.011 steps or less, no failure."""
    given = true_input(seed)
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
              given.step_size)
    section = {n.phrase: n.section for n in rd.note_spans}
    inputs = {n.phrase: n.input_section for n in rd.note_spans}
    assert section[7] == section[16] and inputs[7] != inputs[16]
    pairs = [m for m in motif_pairs(rd) if section[m.phrases[0]] == section[m.phrases[1]] == section[7]
             and inputs[m.phrases[0]] != inputs[m.phrases[1]]]

    report = run(given)

    assert pairs and all(m.same_section for m in pairs)
    assert max(abs(m.d_steps) for m in pairs) < 0.011 + 1e-3, [m.d_steps for m in pairs]
    assert not any(e.startswith("motif: ") for c in report.phrases for e in c.errors), failing(report)


def test_a_motif_fault_across_two_merged_input_sections_is_caught(seed=197):
    """The same hymn with one use of a motif in p16 (input section 2) moved a level: its other use in p8 sits in
    input section 1, merged with it, so the pair is compared and the fault is a `motif:` error in both phrases."""
    given = true_input(seed)
    hymn = parse_hymn(given.string.text)
    rd = draw(hymn, given.pitch_track, given.syllable_times, given.pulse_unit, given.step_size)
    inputs = {n.phrase: n.input_section for n in rd.note_spans}
    pair = next(m for m in motif_pairs(rd) if m.phrases == (8, 16))
    assert inputs[8] != inputs[16] and pair.same_section
    phrase = hymn.phrases[16]
    i, item = next((i, x) for i, x in enumerate(phrase.items) if isinstance(x, Motif) and x.label == pair.label)
    items = phrase.items[:i] + (replace(item, shift=item.shift + 1),) + phrase.items[i + 1:]
    faulty = to_string(replace(hymn, phrases=hymn.phrases[:16] + (replace(phrase, items=items),) + hymn.phrases[17:]))
    assert faulty

    report = run(given.model_copy(update={"string": faulty}))

    for index in pair.phrases:
        assert any(e.startswith("motif: ") and str(pair.label) in e for e in report.phrases[index].errors), \
            report.phrases[index]


@pytest.mark.parametrize("track", ["exact", "node"])
def test_a_fast_motif_copy_sung_late_agrees_with_its_uses_in_the_section_before(track, seed=2078):
    """Held-out 2078 (true step and pulse): motif 3 in p1, p2 and p6 (input step section 0) and its copy #3+1 in p11
    (input section 1, the same 104 cents, so merged). The copy's four beads last 0.25 half notes each and were sung
    0.29 half notes later than drawn (the long note before them held 15% longer), so frame by frame the copy sat
    0.86 (exact track) to 1.00 (pitch node's track) steps from its other uses, and the correct string failed in p1, p2,
    p6 and p11. Its level and cents were right."""
    given = true_input(seed) if track == "exact" else true_input(seed, pitch_track=node_track(seed))
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
              given.step_size)
    copy = next(m for m in rd.motif_spans if m.label == 3 and m.shift == 1)
    assert (copy.start_level, copy.expected_level, rd.note_spans[copy.first_note].input_section) == (1, 1, 1)
    pairs = [m for m in motif_pairs(rd) if m.label == 3 and 10 in m.phrases]
    assert len(pairs) == 3 and all(m.same_section for m in pairs)

    report = run(given)

    assert max(abs(m.d_steps) for m in pairs) < config.MOTIF_STEPS / 2, [m.d_steps for m in pairs]
    assert failing(report) == set()


def test_a_motif_use_the_tracker_misses_is_not_placed(seed=404):
    """Dev 404 (confirm half), the pitch node's track: motif 1's one-note use in p9 has one voiced frame of 42. With
    the time tolerance it was first placed through the note before it, 1.80 steps from its uses in p7 and p11, on a
    correct string; it has too few frames of its own to be placed, as before."""
    given = true_input(seed, pitch_track=node_track(seed))
    rd = draw(parse_hymn(given.string.text), given.pitch_track, given.syllable_times, given.pulse_unit,
              given.step_size)
    assert not any(m.label == 1 and 8 in m.phrases for m in motif_pairs(rd))

    assert failing(run(given)) == set()


def planted_move(seed: int, phrase: int, delta: int):
    """The evaluation's first planted top-level move fault at the phrase, changed by `delta` levels."""
    hymn = parse_hymn(step_test_settings(seed)[0].text)
    return next(f for f in plant(hymn, "step1", seed, FAULTS_PER_KIND)
                if f.site == phrase and f.info == {"where": "top", "delta": delta})


@pytest.mark.parametrize("seed, phrase", [(435, 0), (506, 3)])
def test_a_wrong_move_in_a_one_phrase_chain_sung_with_vibrato_fails_its_run(seed, phrase):
    """Dev 435 p1 and 506 p4 (confirm half), each a chain of its own, with a move one level wrong (10.7 and 11.5 half
    notes of line). Fitted frame by frame, the vibrato's swing drew the offset toward the smaller part of the phrase,
    which sat 0.6-0.7 steps off, and the swing broke its run; fitted on the notes' centres, it sits a step off and
    the run rule fails it."""
    given = true_input(seed)
    fault = planted_move(seed, phrase, 1)

    report = run(given.model_copy(update={"string": to_string(fault.hymn)}))

    assert failing(run(given)) == set()
    assert any(e.startswith("pitch: ") and "in a row" in e for e in report.phrases[phrase].errors), \
        report.phrases[phrase]


def test_a_phrase_snapped_because_of_a_fault_moves_no_other_phrases_line():
    """Dev 586 (confirm half): a move one level low in p3 made p3 fail, so it took the next section's step (113
    cents, its own is 134). Drawn as a path through p3, the line of p4-p6 moved with it and absorbed the fault; drawn
    at its section's own constant, p3 moves nothing else and p4-p6 fail."""
    given = true_input(586)
    fault = planted_move(586, 2, -1)

    report = run(given.model_copy(update={"string": to_string(fault.hymn)}))

    assert SNAPPED in report.phrases[2].caveats
    assert {"p4", "p5", "p6"} <= {c.phrase_id for c in report.phrases if not c.passed}
