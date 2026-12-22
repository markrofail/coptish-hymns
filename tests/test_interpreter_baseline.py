from dataclasses import replace

import pytest

from hymnstring.contracts import HymnString, InterpreterInput
from hymnstring.contracts.judgement import Patterns, PhraseString
from hymnstring.nodes.hazzat_interpreter.baseline import baseline_phrase, level_change
from hymnstring.nodes.hazzat_interpreter.evidence import hymn_evidence
from hymnstring.nodes.hazzat_interpreter.hymns import interpreter_hymn, synthetic_sounds
from hymnstring.nodes.hazzat_interpreter.score import score_phrase
from hymnstring.nodes.round_trip_check.text import text_errors
from hymnstring.notation import parse_hymn, parse_line, validate
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.synth import true_values
from tests.interpreter_helpers import given, true_heard


@pytest.mark.parametrize("steps,want", [(0.4, 0), (0.5, 1), (1.49, 1), (1.5, 2), (2.4, 2), (2.5, 3), (-0.3, 0), (-1.6, -2)])
def test_level_change_rule(steps, want):
    assert level_change(steps) == want


@pytest.mark.parametrize("text", ["ⲁ:2 ^ ⲉ:2 v 1 .2 ⲟ:4", "ⲁ:2 ^2 ~2 !v 2", "ⲁ:1 1 ^ ⲉ:2"])
def test_baseline_reproduces_simple_phrases_on_true_inputs(text):
    (ev,) = hymn_evidence(given([text]))
    written = parse_line("p1 ltr: " + baseline_phrase(ev))
    true = parse_line("p1 ltr: " + text)
    s = score_phrase(written, true)
    assert s.matched == s.slots, baseline_phrase(ev)


def test_baseline_writes_fast_groups_for_short_notes():
    text = "ⲁ:2 >1{* ^ *} 2"
    (ev,) = hymn_evidence(given([text]))
    out = baseline_phrase(ev)
    assert ">1{" in out
    s = score_phrase(parse_line("p1 ltr: " + out), parse_line("p1 ltr: " + text))
    assert s.matched == s.slots, out


def _true_data(seed):
    string, settings = interpreter_hymn(seed)
    truth = true_values(string, settings)
    text = synthetic_text(string, settings)
    h = true_heard(seed)
    return string, text, InterpreterInput(
        text=text, sounds=synthetic_sounds(string, text), pitch_track=h.track, pulse_unit=truth.pulse_unit,
        step_size=truth.step_size, note_starts=h.notes, syllable_times=truth.syllable_times,
        patterns=Patterns(patterns=()), library=None, last_try=None, last_report=None)


@pytest.mark.parametrize("seed", range(4000, 4010))
def test_baseline_is_always_valid(seed):
    _, text, data = _true_data(seed)
    phrases = []
    for ev in hymn_evidence(data):
        out = baseline_phrase(ev)
        parse_line(f"{ev.phrase_id} ltr: {out}")
        phrases.append(PhraseString(phrase_id=ev.phrase_id, direction="ltr", notation=out))
    HymnString(format_version=1, phrases=tuple(phrases))
    hymn = parse_hymn("\n".join(f"{p.phrase_id} ltr: {p.notation}" for p in phrases))
    assert validate(hymn) == []
    assert text_errors(hymn, text) == {}


def _phrase_ok(notation):
    hymn = parse_hymn(f"p1 ltr: {notation}")
    assert validate(hymn) == []


def test_baseline_without_note_candidates_writes_a_note_per_syllable():
    (ev,) = hymn_evidence(given(["ⲁ:2 ^ ⲉ:2 v 1 .2 ⲟ:4"]))
    lyrics = [s.lyric for s in ev.syllables]
    for cands in ((), tuple(c for c in ev.candidates if c.kind == "pause")):
        out = baseline_phrase(replace(ev, candidates=cands))
        assert out == " ".join(f"{lyric}:1" for lyric in lyrics)
        _phrase_ok(out)


def test_baseline_without_candidates_or_syllables_is_one_plain_note():
    (ev,) = hymn_evidence(given(["ⲁ:2"]))
    out = baseline_phrase(replace(ev, candidates=(), syllables=()))
    assert out == "1"
    _phrase_ok(out)
