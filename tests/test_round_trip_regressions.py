"""Regression cases for the round-trip check, on the step node's test hymns (`step_size.evaluate.test_settings`), as
in the evaluation. The held-out misses of 2026-12-16 are seeds 1862, 1885, 1886 and 1926 (spent, so usable here);
1, 4, 23, 197, 208 and 209 are dev seeds. Every case runs on the synthesiser's own values, with the pitch node's track
read from the evaluation's cache where the miss needs it (skipped when that cache is absent): no audio model runs."""

import json
from pathlib import Path

import numpy as np
import pytest

from hymnstring.contracts import PitchTrack, RoundTripInput
from hymnstring.contracts.audio import StepSize
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.nodes.round_trip_check import config, run
from hymnstring.nodes.round_trip_check.compare import fails, phrase_stats
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.nodes.step_size.evaluate import test_settings as step_test_settings
from hymnstring.notation import FlatNote, parse_hymn, walk_chains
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
