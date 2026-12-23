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


def _fast(number, start, length, **kw):
    from hymnstring.nodes.hazzat_interpreter.evidence import Candidate
    base = dict(number=number, kind="note", start_hn=start, length_hn=length, syllable=None, lyric=None, steps=0.0,
                move_steps=None, glide_ms=None, vibrato_steps=None, cause="onset", confidence=1.0)
    return Candidate(**{**base, **kw})


def _evidence(candidates, index=0, count=1, syllable_end=4.0):
    from hymnstring.nodes.hazzat_interpreter.evidence import SyllableView
    (ev,) = hymn_evidence(given(["ⲁ:2"]))
    view = SyllableView(0, "ⲁ", "ⲁ", "a", 0.0, syllable_end, ())
    return replace(ev, index=index, phrase_count=count, syllables=(view,), candidates=tuple(candidates))


def test_the_last_note_of_the_hymn_is_clipped_at_its_syllable():
    note = _fast(1, 0.0, 9.0, syllable=0, lyric="ⲁ")  # runs on to the recording's end
    assert baseline_phrase(_evidence([note], index=3, count=4)) == "ⲁ:4"
    assert baseline_phrase(_evidence([note], index=2, count=4)) == "ⲁ:9"  # not the last phrase: left alone


def test_a_note_inside_its_syllable_is_not_clipped():
    note = _fast(1, 0.0, 3.0, syllable=0, lyric="ⲁ")
    assert baseline_phrase(_evidence([note], index=3, count=4)) == "ⲁ:3"


def _run(lengths):
    start, out = 0.0, [_fast(1, 0.0, lengths[0], syllable=0, lyric="ⲁ")]
    for n, length in enumerate(lengths[1:], 2):
        start += lengths[n - 2]
        out.append(_fast(n, start, length))
    return out


def test_a_fast_run_splits_where_the_bead_length_changes(monkeypatch):
    from hymnstring.nodes.hazzat_interpreter import config
    monkeypatch.setattr(config, "SPLIT_BEAD_TOL", 0.15)
    out = baseline_phrase(_evidence(_run([0.5, 0.5, 0.25, 0.25]), syllable_end=9.0))
    assert out.count(">") == 2, out
    assert out.startswith(">1{ⲁ:* *}")


def test_a_fast_run_with_near_equal_beads_stays_one_group(monkeypatch):
    from hymnstring.nodes.hazzat_interpreter import config
    monkeypatch.setattr(config, "SPLIT_BEAD_TOL", 0.15)
    out = baseline_phrase(_evidence(_run([0.5, 0.45, 0.55, 0.5]), syllable_end=9.0))
    assert out.count(">") == 1, out
    monkeypatch.setattr(config, "SPLIT_BEAD_TOL", None)
    assert baseline_phrase(_evidence(_run([0.5, 0.5, 0.25, 0.25]), syllable_end=9.0)).count(">") == 1


def test_a_move_with_no_glide_or_expect_is_a_slope_in_the_baseline():
    cands = [_fast(1, 0.0, 2.0, lyric="ⲁ", syllable=0), _fast(2, 2.0, 2.0, move_steps=1.0, glide_ms=None, expect_ms=None)]
    out = baseline_phrase(_evidence(cands))
    assert "!" not in out and "^" in out


def test_a_syllable_with_no_candidate_gets_a_placeholder():
    (ev,) = hymn_evidence(given(["ⲁ:2 ⲉ:2 ⲟ:2"]))
    out = baseline_phrase(replace(ev, candidates=tuple(c for c in ev.candidates if c.syllable != 1)))
    hymn = parse_hymn(f"p1 ltr: {out}")
    assert validate(hymn) == []
    lyrics = ["".join(part.text for part in n.lyric.parts) for n in hymn.phrases[0].items
              if hasattr(n, "lyric") and n.lyric is not None]
    assert lyrics == ["ⲁ", "ⲉ", "ⲟ"]
    assert "ⲉ:1" in out


def test_a_missing_last_syllable_goes_at_the_end():
    (ev,) = hymn_evidence(given(["ⲁ:2 ⲉ:2 ⲟ:2"]))
    out = baseline_phrase(replace(ev, candidates=tuple(c for c in ev.candidates if c.syllable != 2)))
    assert validate(parse_hymn(f"p1 ltr: {out}")) == []
    assert out.endswith("ⲟ:1")


def test_placeholders_change_nothing_when_every_syllable_has_a_note():
    pinned = {
        "ⲁ:2 ^ ⲉ:2 v 1 .2 ⲟ:4": "ⲁ:2 ^ ⲉ:2 v 1 .2 ⲟ:4",
        "ⲁ:2 ^2 ~2 !v 2": "ⲁ:2 ^2 ~2 !v 2",
        "ⲁ:1 1 ^ ⲉ:2": "ⲁ:1 1 ^ ⲉ:2",
    }
    for text, want in pinned.items():
        (ev,) = hymn_evidence(given([text]))
        assert baseline_phrase(ev) == want
