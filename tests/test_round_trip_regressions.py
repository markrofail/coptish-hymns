"""Regression cases for the round-trip check, on the step node's test hymns (`step_size.evaluate.test_settings`), as
in the evaluation; 23, 208 and 209 are dev seeds. Every case runs on the synthesiser's own values: no audio model
runs."""

import numpy as np
import pytest

from hymnstring.contracts import RoundTripInput
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.nodes.round_trip_check import config, run
from hymnstring.nodes.round_trip_check.redraw import draw
from hymnstring.nodes.step_size.evaluate import test_settings as step_test_settings
from hymnstring.notation import parse_hymn
from hymnstring.synth import true_values


def true_input(seed: int, **replace_parts) -> RoundTripInput:
    """The check's input from the synthesiser's true values, with its exact pitch track."""
    string, settings = step_test_settings(seed)
    truth = true_values(string, settings)
    parts = dict(string=string, text=synthetic_text(string, settings), pitch_track=truth.pitch_track,
                 pulse_unit=truth.pulse_unit, step_size=truth.step_size, syllable_times=truth.syllable_times)
    return RoundTripInput(**(parts | replace_parts))


def failing(report):
    return {(c.phrase_id, e) for c in report.phrases for e in c.errors}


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
