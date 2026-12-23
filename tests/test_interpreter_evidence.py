import re

import pytest

from hymnstring.contracts.audio import NoteStart, NoteStarts, PitchTrack, PulseUnit, StepSize
from hymnstring.contracts.base import TimeSpan
from hymnstring.contracts.judgement import Pattern, Patterns
from hymnstring.harness import ContractError
from hymnstring.nodes.hazzat_interpreter.evidence import evidence_text, hymn_evidence, phrase_windows
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
from tests.interpreter_helpers import given


def test_windows_follow_text_lines():
    data = given(["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 .2"])
    first, second = phrase_windows(data)
    assert (first.phrase_id, second.phrase_id) == ("p1", "p2")
    start_o = data.syllable_times.syllables[2].start_s
    assert first.start_s == pytest.approx(0.0)
    assert first.end_s == pytest.approx(start_o)
    assert second.start_s == pytest.approx(start_o)
    assert second.end_s >= len(data.pitch_track.f0_hz) * data.pitch_track.hop_s - 1e-6


def test_candidates_match_notes_on_true_inputs():
    (ev,) = hymn_evidence(given(["ⲁ:2 ^ 1 ^2 ⲉ:2 2 v ~2 .2 ⲟ:1"]))
    cands = ev.candidates
    assert [c.kind for c in cands] == ["note"] * 5 + ["pause", "note"]
    assert [round(c.length_hn) for c in cands] == [2, 1, 2, 2, 2, 2, 1]
    notes = [c for c in cands if c.kind == "note"]
    for c, want in zip(notes, [0, 1, 3, 3, 2, 2]):
        assert c.steps == pytest.approx(want, abs=0.15)
    assert cands[3].cause == "resung"
    assert cands[4].vibrato_steps == pytest.approx(100 / 150, abs=0.1)
    assert [c.lyric is not None for c in cands] == [True, False, True, False, False, False, True]
    assert cands[5].cause == "breath"


def test_glide_tells_slope_from_corner():
    (ev,) = hymn_evidence(given(["ⲁ:2 ^ 2 !^ 2"], slope_s=0.12))
    first, second = ev.candidates[1], ev.candidates[2]
    assert first.glide_ms >= 40
    assert second.glide_ms <= 10


def test_contour_samples_every_quarter_half_note():
    (ev,) = hymn_evidence(given(["ⲁ:4 !^ ⲉ:2"]))
    contour = ev.syllables[0].contour
    assert len(contour) == 16
    assert all(v == pytest.approx(0.0, abs=0.15) for v in contour)


def test_join_reports_the_move_between_phrases():
    ev = hymn_evidence(given(["ⲁ:2 ^ 2", "v2 ⲉ:2"]))
    assert ev[0].join_steps is None
    assert ev[1].join_steps == pytest.approx(-2.0, abs=0.15)
    assert ev[1].join_gap_hn == pytest.approx(0.0, abs=0.1)


def test_syllable_without_a_note_start_gets_a_candidate():
    data = given(["ⲁ:2 ^ ⲉ:2 2"])
    kept = tuple(n for n in data.note_starts.notes if n.syllable_index != 1)
    data = data.model_copy(update={"note_starts": NoteStarts(notes=kept, breaths=data.note_starts.breaths)})
    (ev,) = hymn_evidence(data)
    added = [c for c in ev.candidates if c.cause == "added"]
    assert len(added) == 1
    assert added[0].confidence == 0
    assert added[0].start_hn == pytest.approx(ev.syllables[1].start_hn, abs=0.01)
    assert added[0].lyric == lyric_form(data.text.syllables[1].text, data.sounds.syllables[1])


def test_unvoiced_phrase_has_no_steps():
    data = given(["ⲁ:2 ^ 2 ⲉ:2"])
    track = PitchTrack(hop_s=data.pitch_track.hop_s, f0_hz=(None,) * len(data.pitch_track.f0_hz),
                       confidence=data.pitch_track.confidence, vibrato=())
    (ev,) = hymn_evidence(data.model_copy(update={"pitch_track": track}))
    assert all(c.steps is None and c.move_steps is None for c in ev.candidates)
    assert all(v is None for s in ev.syllables for v in s.contour)
    assert "steps" in evidence_text(ev)


def test_patterns_are_named_by_phrase_and_candidate():
    data = given(["ⲁ:2 ^ 2 v 2", "v2 ⲉ:2 ^ 2 v 2"])
    first, second = hymn_evidence(data)

    def span(ev, a, b):
        x, y = ev.candidates[a], ev.candidates[b]
        return TimeSpan(start_s=ev.start_s + x.start_hn * ev.half_note_s,
                        end_s=ev.start_s + (y.start_hn + y.length_hn) * ev.half_note_s)

    pattern = Pattern(pattern_id="x", kind="exact", seed="audio", score=0.9,
                      occurrences=(span(first, 0, 1), span(second, 0, 1)))
    both = hymn_evidence(data.model_copy(update={"patterns": Patterns(patterns=(pattern,))}))
    for ev in both:
        assert ev.patterns == ("pattern x (exact, audio, score 0.90): p1 n1–n2; p2 n1–n2",)


def no_step(data):
    sections = tuple(s.model_copy(update={"step_cents": None, "confidence": 0.0}) for s in data.step_size.sections)
    return data.model_copy(update={"step_size": StepSize(sections=sections)})


def test_no_step_anywhere_uses_a_rough_step_from_the_hymns_own_moves():
    """Fresh hymn 5732: too few moves for the step node, so no section has a step. The evidence is still built, in
    steps of a rough fit to the hymn's own moves between held notes, and says so. It used to raise."""
    data = given(["ⲁ:2 ^ 2 ^ 2 v2 ⲉ:2", "^ ⲟ:2 v 2"], step_cents=180.0)
    measured = hymn_evidence(data)
    rough = hymn_evidence(no_step(data))
    assert all(ev.step_rough for ev in rough) and not any(ev.step_rough for ev in measured)
    assert [ev.step_cents for ev in rough] == pytest.approx([180.0, 180.0], rel=0.03)
    for a, b in zip(measured, rough):
        assert [c.steps is None for c in a.candidates] == [c.steps is None for c in b.candidates]
        assert [c.steps for c in b.candidates if c.steps is not None] == pytest.approx(
            [c.steps for c in a.candidates if c.steps is not None], abs=0.1)
    assert rough[1].join_steps == pytest.approx(1.0, abs=0.15)
    text = evidence_text(rough[0])
    assert ("Step: the step node measured none in this hymn; one step here was estimated from the whole hymn's "
            "moves and may be off by a factor of 2, so prefer one level for ordinary moves.") in text
    assert not re.search(r"(?i)\b(hz|cents?|bpm|semitones?)\b", text)
    assert "Step:" not in evidence_text(measured[0])


def test_no_step_and_no_move_is_still_a_contract_error():
    """A hymn sung on one level has no move to fit a rough step from, and nothing can put it in steps."""
    with pytest.raises(ContractError, match="no move"):
        hymn_evidence(no_step(given(["ⲁ:2 2 ⲉ:2"])))


def test_missing_syllable_time_is_a_contract_error():
    data = given(["ⲁ:2 ^ ⲉ:2 2"])
    times = data.syllable_times.model_copy(update={"syllables": data.syllable_times.syllables[:1]})
    with pytest.raises(ContractError, match="syllable 1"):
        hymn_evidence(data.model_copy(update={"syllable_times": times}))


def test_evidence_text_is_relative_and_stable():
    data = given(["ⲁ:2 ^ ⲉ:2 ~2", "v2 ⲟ:2"])
    found = hymn_evidence(data)
    for ev in found:
        text = evidence_text(ev)
        assert "half notes" in text and "steps" in text
        assert not re.search(r"(?i)\b(hz|cents?|bpm|semitones?)\b", text)
        assert not re.search(r"\b[A-G][#b]?\d\b", text)
        assert text == evidence_text(ev)
    texts = " ".join(evidence_text(ev) for ev in found)
    for syllable, sound in zip(data.text.syllables, data.sounds.syllables):
        assert lyric_form(syllable.text, sound) in texts
    assert [evidence_text(e) for e in found] == [evidence_text(e) for e in hymn_evidence(data)]


def test_text_with_a_pattern_line_is_still_relative():
    data = given(["ⲁ:2 ^ 2 v 2", "v2 ⲉ:2 ^ 2 v 2"])
    first, second = hymn_evidence(data)
    pattern = Pattern(pattern_id="x", kind="near", seed="text", score=0.5, occurrences=(
        TimeSpan(start_s=first.start_s, end_s=first.start_s + 1.0),
        TimeSpan(start_s=second.start_s, end_s=second.start_s + 1.0)))
    for ev in hymn_evidence(data.model_copy(update={"patterns": Patterns(patterns=(pattern,))})):
        text = evidence_text(ev)
        assert "pattern x (near, text, score 0.50)" in text
        assert not re.search(r"(?i)\b(hz|cents?|bpm|semitones?)\b", text)
        assert not re.search(r"\b[A-G][#b]?\d\b", text)


def _shift_note(data, syllable, by):
    notes = tuple(n.model_copy(update={"start_s": n.start_s + by}) if n.syllable_index == syllable else n
                  for n in data.note_starts.notes)
    return data.model_copy(update={"note_starts": NoteStarts(notes=notes, breaths=data.note_starts.breaths)})


def test_note_start_a_little_early_stays_in_its_own_phrase():
    data = given(["ⲁ:2 ^ 2", "v2 ⲉ:2"])
    base = hymn_evidence(data)
    first, second = hymn_evidence(_shift_note(data, 1, -0.02))
    assert len(first.candidates) == len(base[0].candidates)
    assert [c.cause for c in second.candidates] == [c.cause for c in base[1].candidates]
    assert "added" not in [c.cause for c in second.candidates]
    assert second.candidates[0].lyric == base[1].candidates[0].lyric
    assert second.candidates[0].start_hn >= 0


def test_note_start_a_little_late_stays_in_its_own_phrase():
    data = given(["ⲁ:2 ^ 2 ⲉ:2", "v2 ⲟ:2"])
    first, second = hymn_evidence(_shift_note(data, 2, 0.02))
    assert "added" not in [c.cause for c in second.candidates]
    assert [c.lyric is not None for c in second.candidates] == [True]
    assert len(first.candidates) == 3


def _blank(data, start_s, end_s):
    hop = data.pitch_track.hop_s
    f0 = tuple(None if start_s - 1e-9 <= i * hop < end_s - 1e-9 else v for i, v in enumerate(data.pitch_track.f0_hz))
    return data.model_copy(update={"pitch_track": PitchTrack(
        hop_s=hop, f0_hz=f0, confidence=data.pitch_track.confidence, vibrato=())})


def test_join_is_none_when_this_phrases_first_note_is_unpitched():
    data = given(["ⲁ:2 ^ 2", "v2 ⲉ:2 ^ 2"])
    second = data.syllable_times.syllables[1]
    ev = hymn_evidence(_blank(data, second.start_s, second.start_s + 0.6))[1]
    assert ev.candidates[0].steps is None and ev.candidates[1].steps is not None
    assert (ev.join_steps, ev.join_glide_ms, ev.join_gap_hn) == (None, None, None)
    assert "none measured" in evidence_text(ev)


def test_join_is_none_when_the_previous_last_note_is_unpitched():
    data = given(["ⲁ:2 ^ 2", "v2 ⲉ:2"])
    second = data.syllable_times.syllables[1]
    ev = hymn_evidence(_blank(data, second.start_s - 0.6, second.start_s))[1]
    assert (ev.join_steps, ev.join_glide_ms, ev.join_gap_hn) == (None, None, None)


def test_no_pulse_section_is_a_contract_error():
    data = given(["ⲁ:2 ^ 2"])
    empty = PulseUnit.model_construct(source="note_durations", sections=())
    with pytest.raises(ContractError, match="pulse"):
        hymn_evidence(data.model_copy(update={"pulse_unit": empty}))


def test_pause_never_overlaps_the_next_note():
    data = given(["ⲁ:2 .2 ⲉ:2"])
    breath = data.note_starts.breaths[0]
    longer = breath.model_copy(update={"end_s": breath.end_s + 0.3})
    data = data.model_copy(update={"note_starts": NoteStarts(notes=data.note_starts.notes, breaths=(longer,))})
    (ev,) = hymn_evidence(data)
    for a, b in zip(ev.candidates, ev.candidates[1:]):
        assert a.start_hn + a.length_hn <= b.start_hn + 1e-6


def test_glide_after_a_vibrato_note_tells_abrupt_from_slope():
    from hymnstring.nodes.hazzat_interpreter import config

    (abrupt,) = hymn_evidence(given(["ⲁ:2 ^2 ~2 !v 2"]))
    (slope,) = hymn_evidence(given(["ⲁ:2 ^2 ~2 v 2"], slope_s=0.12))
    assert abrupt.candidates[2].glide_ms < config.ABRUPT_MS
    assert slope.candidates[2].glide_ms >= 40
    (into,) = hymn_evidence(given(["ⲁ:2 ^2 2 !v ~2"]))
    assert into.candidates[2].glide_ms < config.ABRUPT_MS


def _cand(number, *, kind="note", at=0.0, length=2.0, move=None, glide=None, vibrato=None):
    from hymnstring.nodes.hazzat_interpreter.evidence import Candidate
    return Candidate(number, kind, at, length, None, None, None if kind == "pause" else 1.0, move, glide, vibrato,
                     "syllable_start", 1.0)


def test_slope_glide_uses_only_the_moves_the_hymn_specifies():
    from hymnstring.nodes.hazzat_interpreter.evidence import hymn_slope_glide
    row = [
        _cand(1), _cand(2, move=1.0, glide=40), _cand(3, move=-1.0, glide=60),
        _cand(4, move=1.0, glide=500, vibrato=1.0),   # vibrato on the move: out
        _cand(5, move=1.0, glide=300),                # follows a vibrato note: out
        _cand(6, move=0.4, glide=900),                # under 0.5 steps: out
        _cand(7, move=1.0, glide=None),               # null glide: out
        _cand(8, move=1.0, glide=80),
        _cand(9, kind="pause"), _cand(10, move=1.0, glide=700),  # straight after a pause: out
    ]
    # kept: 40, 60, 80 -> the 75th percentile (linear) is 70
    assert hymn_slope_glide([row]) == 70
    assert hymn_slope_glide([row, [_cand(1), _cand(2, move=1.0, glide=100)]]) == 85  # 75th percentile of 40, 60, 80, 100: not rounded to 10 ms
    # 75th percentile of 13, 22, 35, 42 is 36.75: whole ms, so 37
    odd = [_cand(1), *(_cand(n, move=1.0, glide=g) for n, g in enumerate((13, 22, 35, 42), 2))]
    g = hymn_slope_glide([odd])
    assert g == 37 and isinstance(g, int)


def test_slope_glide_is_none_without_a_specified_move():
    from hymnstring.nodes.hazzat_interpreter.evidence import hymn_slope_glide
    assert hymn_slope_glide([[_cand(1), _cand(2, move=0.2, glide=50), _cand(3, move=1.0, glide=None)]]) is None
    assert hymn_slope_glide([]) is None


def test_expect_is_the_slope_glide_capped_by_a_quarter_of_the_source():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_expect
    row = [_cand(1, length=2.0), _cand(2, length=0.5, move=1.0, glide=10), _cand(3, length=1.0, move=1.0, glide=10)]
    out = add_expect(row, 0.3, 60)
    assert out[0].expect_ms is None
    assert out[1].expect_ms == 60            # source 2.0 hn = 600 ms; a quarter is 150
    assert out[2].expect_ms == 38            # source 0.5 hn = 150 ms; a quarter is 37.5
    assert [c.expect_ms for c in add_expect(row, 0.3, None)] == [None, None, None]


def test_expect_is_left_off_a_move_after_a_pause_or_without_a_glide():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_expect
    row = [_cand(1), _cand(2, kind="pause"), _cand(3, move=1.0, glide=10), _cand(4, move=1.0, glide=None)]
    assert [c.expect_ms for c in add_expect(row, 0.3, 60)] == [None] * 4


def test_vibrato_hidden_glide_is_none_and_prints_a_dash():
    from hymnstring.nodes.hazzat_interpreter.evidence import _Raw, _glide_ms
    data = given(["ⲁ:2 ^ ~2"])
    a = _Raw("note", 0.0, 0.6, 0, "x", 1.0, cents=0.0, vibrato_cents=150.0)
    b = _Raw("note", 0.6, 1.2, 1, "x", 1.0, cents=150.0, vibrato_cents=150.0)
    assert _glide_ms(data, a, b, 150.0) is None  # the vibrato bands cover the whole 1-step move
    from dataclasses import replace
    (ev,) = hymn_evidence(data)
    shown = replace(ev, candidates=(replace(ev.candidates[0], glide_ms=None, move_steps=1.0, expect_ms=None),))
    assert "move 1.0 glide - " in evidence_text(shown)


def test_hymn_evidence_carries_the_slope_glide_and_prints_it():
    found = hymn_evidence(given(["ⲁ:2 ^ 2 ^ 2 v 2", "v2 ⲉ:2 ^ 2"], slope_s=0.12))
    glides = {ev.slope_glide_ms for ev in found}
    assert len(glides) == 1
    (g,) = glides
    assert isinstance(g, int) and 30 <= g <= 130  # slope_s 0.12 makes the middle half of a slide 60 ms
    for ev in found:
        assert f"Slope glide in this hymn: about {g} ms." in evidence_text(ev)
    moved = [c for ev in found for c in ev.candidates if c.glide_ms is not None]
    assert moved and all(c.expect_ms is not None and c.expect_ms <= g for c in moved)
    assert f"glide {moved[0].glide_ms} (expect {moved[0].expect_ms})" in evidence_text(found[0])


def test_no_measured_slope_prints_none_measured():
    (ev,) = hymn_evidence(given(["ⲁ:2 2"]))
    assert ev.slope_glide_ms is None
    assert "Slope glide in this hymn: none measured." in evidence_text(ev)


def test_evidence_text_with_expect_is_deterministic():
    data = given(["ⲁ:2 ^ 2 !^ 2", "v2 ⲉ:2 ~2"], slope_s=0.12)
    assert [evidence_text(e) for e in hymn_evidence(data)] == [evidence_text(e) for e in hymn_evidence(data)]


def test_join_carries_an_expect_value_like_a_candidate():
    found = hymn_evidence(given(["ⲁ:2 ^ 2 ^ 2 v 2", "v2 ⲉ:2 ^ 2"], slope_s=0.12))
    first, second = found
    assert first.join_expect_ms is None
    g = second.slope_glide_ms
    last = [c for c in first.candidates if c.kind == "note"][-1]
    want = round(min(g, last.length_hn * first.half_note_s * 1000 / 4))
    assert second.join_expect_ms == want
    assert f"glide {second.join_glide_ms} (expect {want}), gap" in evidence_text(second)


def test_join_without_a_measured_glide_prints_a_dash_and_no_expect():
    (ev,) = hymn_evidence(given(["ⲁ:2 2"]))
    assert ev.join_expect_ms is None
    assert "none measured" in evidence_text(ev)


# ---- R2: each candidate's own contour, voiced end and syllable gap ----

def _view(index, start, length, contour):
    from hymnstring.nodes.hazzat_interpreter.evidence import SyllableView
    return SyllableView(index, "x", "x", "x", start, length, tuple(contour))


def _row(*specs):
    """Note candidates from (at, length) pairs, numbered from 1."""
    return tuple(_cand(i, at=at, length=length) for i, (at, length) in enumerate(specs, 1))







def test_voiced_to_appears_when_the_contour_turns_unvoiced_before_the_end():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    (c,) = add_annotations(_row((0.0, 2.0)), (_view(0, 0.0, 2.0, [2.0] * 4 + [None] * 4),))
    assert c.voiced_to_hn == pytest.approx(1.0)
    assert "voiced to 1.0, then ·" in _text_with(c)


def test_voiced_to_is_absent_when_voiced_to_the_end_or_never_voiced_or_unvoiced_in_the_middle():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    for contour in ([2.0] * 8, [None] * 8, [2.0, 2.0, None, None, 2.0, 2.0, 2.0, 2.0]):
        (c,) = add_annotations(_row((0.0, 2.0)), (_view(0, 0.0, 2.0, contour),))
        assert c.voiced_to_hn is None
        assert "voiced to" not in _text_with(c)


def test_voiced_to_is_in_phrase_half_notes():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    (c,) = add_annotations(_row((3.0, 2.0)), (_view(0, 3.0, 2.0, [2.0] * 2 + [None] * 6),))
    assert c.voiced_to_hn == pytest.approx(3.5)


def test_unsung_gap_marks_the_candidate_carrying_the_syllable_end():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    row = _row((3.0, 2.0), (5.0, 4.0))
    out = add_annotations(row, (_view(14, 3.0, 2.0, [1.0] * 8), _view(15, 9.0, 1.0, [1.0] * 4)))
    assert out[0].gap == (14, 5.0, 9.0)
    assert out[1].gap is None
    assert "s14 ends at 5.0; nothing sung until 9.0" in _text_with(out[0])
    assert "nothing sung" not in _text_with(out[1])


def test_unsung_gap_threshold_is_half_a_half_note():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    row = _row((0.0, 4.0))
    exactly = add_annotations(row, (_view(0, 0.0, 2.0, [1.0] * 8), _view(1, 2.5, 1.0, [1.0] * 4)))
    over = add_annotations(row, (_view(0, 0.0, 2.0, [1.0] * 8), _view(1, 2.6, 1.0, [1.0] * 4)))
    assert exactly[0].gap is None
    assert over[0].gap == (0, 2.0, 2.6)


def test_annotations_never_add_to_the_candidate_list():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    row = _row((0.0, 2.0), (2.0, 2.0))
    out = add_annotations(row, (_view(0, 0.0, 4.0, [1.0] * 4 + [None] * 12),))
    assert [(c.number, c.start_hn, c.length_hn) for c in out] == [(c.number, c.start_hn, c.length_hn) for c in row]


def _text_with(candidate):
    """The evidence text of a phrase holding just this candidate."""
    from dataclasses import replace
    (ev,) = hymn_evidence(given(["ⲁ:2 ^ 2"]))
    return evidence_text(replace(ev, candidates=(candidate,)))



def test_a_clean_phrase_has_no_annotations():
    text = evidence_text(hymn_evidence(given(["ⲁ:2 ^ 2 ⲉ:2 v 2"]))[0])
    for word in ("voiced to", "nothing sung"):
        assert word not in text


def test_annotated_text_is_deterministic():
    data = given(["ⲁ:2 ^ 2"])
    kept = tuple(n for n in data.note_starts.notes if n.start_s < 0.1)
    data = data.model_copy(update={"note_starts": NoteStarts(notes=kept, breaths=())})
    assert evidence_text(hymn_evidence(data)[0]) == evidence_text(hymn_evidence(data)[0])



def test_voiced_to_needs_an_unvoiced_tail_of_half_a_half_note():
    from hymnstring.nodes.hazzat_interpreter.evidence import add_annotations
    one = add_annotations(_row((0.0, 2.0)), (_view(0, 0.0, 2.0, [2.0] * 7 + [None]),))[0]
    two = add_annotations(_row((0.0, 2.0)), (_view(0, 0.0, 2.0, [2.0] * 6 + [None] * 2),))[0]
    assert one.voiced_to_hn is None
    assert two.voiced_to_hn == pytest.approx(1.5)


def test_contour_inside_is_not_an_annotation():
    from dataclasses import fields
    from hymnstring.nodes.hazzat_interpreter.evidence import Candidate
    assert not {"levels_inside", "splits_hn"} & {f.name for f in fields(Candidate)}
    data = given(["ⲁ:2 ^ 2"])
    kept = tuple(n for n in data.note_starts.notes if n.start_s < 0.1)
    data = data.model_copy(update={"note_starts": NoteStarts(notes=kept, breaths=())})
    assert "contour inside" not in evidence_text(hymn_evidence(data)[0])


# --- glide time to better than the pitch track's 10 ms hop ---

STEP = 150.0  # cents


def _track(slide_start_s, slide_s, *, n=60, hop=0.01, unvoiced=(), rise=STEP):
    """A track at `hop` that holds 0 cents, rises linearly over slide_s from slide_start_s, then holds `rise`."""
    from types import SimpleNamespace

    f0 = []
    for i in range(n):
        along = min(1.0, max(0.0, (i * hop - slide_start_s) / slide_s)) if slide_s > 0 else float(i * hop >= slide_start_s)
        f0.append(None if i in unvoiced else 2 ** ((200 + along * rise) / 1200) * 100.0)
    return SimpleNamespace(pitch_track=SimpleNamespace(hop_s=hop, f0_hz=f0))


def _notes(cut_s, *, end_s=0.5, rise=STEP, a_vibrato=None, b_vibrato=None):
    from hymnstring.nodes.hazzat_interpreter.evidence import _Raw

    base = 1200 * __import__("math").log2(100.0 * 2 ** (200 / 1200))
    a = _Raw("note", 0.0, cut_s, 0, "onset", 1.0, cents=base, vibrato_cents=a_vibrato)
    b = _Raw("note", cut_s, end_s, 1, "onset", 1.0, cents=base + rise, vibrato_cents=b_vibrato)
    return a, b


@pytest.mark.parametrize("slide_ms", [25, 40, 60])
@pytest.mark.parametrize("phase_ms", [0, 3, 5, 7])
def test_glide_time_of_a_slide_is_measured_between_frames(slide_ms, phase_ms):
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    start = 0.2 + phase_ms / 1000
    data = _track(start, slide_ms / 1000)
    a, b = _notes(start + slide_ms / 1000)
    # the glide is the time spent in the middle half of the move: half the slide's own time (12.5, 20 and 30 ms
    # read 12 to 14, 19 and 29 to 30 at these phases)
    assert _glide_ms(data, a, b, STEP) == pytest.approx(slide_ms / 2, abs=2)


@pytest.mark.parametrize("phase_ms", [0, 2, 5, 8])
def test_glide_time_of_a_step_is_under_ten_ms(phase_ms):
    from hymnstring.nodes.hazzat_interpreter import config
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    cut = 0.2 + phase_ms / 1000
    data = _track(cut, 0.0)
    a, b = _notes(cut)
    glide = _glide_ms(data, a, b, STEP)
    assert glide < 10
    assert glide < config.ABRUPT_MS


def test_glide_time_is_not_a_multiple_of_the_hop():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    data = _track(0.2, 0.025)
    a, b = _notes(0.225)
    glide = _glide_ms(data, a, b, STEP)
    assert glide % 10 != 0 and glide == pytest.approx(12.5, abs=2)


def test_glide_time_survives_an_unvoiced_frame_inside_the_move():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    data = _track(0.2, 0.06, unvoiced={22})
    a, b = _notes(0.26)
    glide = _glide_ms(data, a, b, STEP)
    assert glide is not None and 0 < glide <= 30


def test_glide_at_the_start_and_end_of_the_track():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    early = _track(0.0, 0.04, n=30)  # the slide starts on the first frame
    a, b = _notes(0.04, end_s=0.3)
    assert _glide_ms(early, a, b, STEP) == pytest.approx(20, abs=2)
    late = _track(0.2, 0.04, n=28)  # the slide ends at 0.24 s and the track's last frame is at 0.27 s, 30 ms later
    a, b = _notes(0.24, end_s=0.27)
    assert _glide_ms(late, a, b, STEP) == pytest.approx(20, abs=2)


def test_glide_with_one_frame_for_each_note():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    data = _track(0.0, 0.0, n=2)  # frame 0 at the first pitch, frame 1 at the second
    a, b = _notes(0.01, end_s=0.02)
    assert _glide_ms(data, a, b, STEP) < 10
    one = _track(0.0, 0.0, n=1)
    assert _glide_ms(one, a, b, STEP) == 0


def test_glide_is_none_when_the_notes_are_the_same_pitch_or_unpitched():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    data = _track(0.2, 0.04)
    a, b = _notes(0.24, rise=20.0)
    assert _glide_ms(data, a, b, STEP) is None
    a, b = _notes(0.24)
    a.cents = None
    assert _glide_ms(data, a, b, STEP) is None


def test_glide_is_none_when_vibrato_covers_the_whole_move():
    from hymnstring.nodes.hazzat_interpreter.evidence import _glide_ms

    data = _track(0.2, 0.04, rise=STEP)
    a, b = _notes(0.24, a_vibrato=2 * STEP, b_vibrato=2 * STEP)
    assert _glide_ms(data, a, b, STEP) is None
