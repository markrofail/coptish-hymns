"""The interpreter's try loop: parse, syllable and round-trip checks, retries, fallback, and the writers."""

import json
import hashlib

import pytest

from hymnstring.contracts import HymnString
from hymnstring.contracts.judgement import PhraseCheck, PhraseString, RoundTripReport
from hymnstring.llm import Recorder
from hymnstring.nodes.hazzat_interpreter import loop
from hymnstring.nodes.hazzat_interpreter.baseline import baseline_phrase
from hymnstring.nodes.hazzat_interpreter.evidence import hymn_evidence
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter, clean_notation, interpret
from hymnstring.nodes.hazzat_interpreter.prompt import SCHEMA, SYSTEM, PhraseRequest, user_message
from tests.interpreter_helpers import FakeWriter, given
from tests.miner_helpers import hymn_string

TRUE = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]


def true_answers(lines):
    return {f"p{n}": [text] for n, text in enumerate(lines, 1)}


def test_correct_answers_take_one_try_each():
    data = given(TRUE)
    interp = interpret(data, FakeWriter(true_answers(TRUE)))
    assert [len(r.tries) for r in interp.phrases] == [1, 1]
    assert all(r.passed and r.parsed and not r.kept for r in interp.phrases)
    assert interp.string == hymn_string(TRUE)


def test_parse_failure_is_retried_within_the_budget():
    lines = ["ⲁ:2 ^ ⲉ:2"]
    data = given(lines)
    writer = FakeWriter({"p1": ["2 ^", lines[0]]})
    interp = interpret(data, writer)
    result = interp.phrases[0]
    assert len(result.tries) == 2
    assert result.tries[0].parsed is False and result.tries[0].errors
    assert writer.requests[1].tries == (result.tries[0],)
    assert result.passed


def test_round_trip_failure_is_sent_back_with_errors():
    lines = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]
    data = given(lines)
    writer = FakeWriter({"p1": [lines[0]], "p2": ["v ⲟ:4 ^3 2", lines[1]]})
    interp = interpret(data, writer)
    first = interp.phrases[1].tries[0]
    assert first.parsed and not first.passed
    assert first.errors[0].startswith("pitch:")
    assert first.errors[0] in user_message(writer.requests[2])
    assert interp.phrases[1].passed


def test_three_failures_keep_the_last_parsed_try():
    lines = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]
    data = given(lines)
    wrong1, wrong2 = "v ⲟ:4 ^3 2", "v ⲟ:4 ^4 2"
    interp = interpret(data, FakeWriter({"p1": [lines[0]], "p2": [wrong1, "x(", wrong2]}))
    result = interp.phrases[1]
    assert len(result.tries) == 3
    assert result.notation == "v ⲟ:4 ^4 2"
    assert result.parsed and not result.passed
    assert interp.string.phrases[1].notation == "v ⲟ:4 ^4 2"


def test_no_parse_in_three_tries_falls_back_to_the_baseline():
    lines = ["ⲁ:2 ^ ⲉ:2"]
    data = given(lines)
    writer = FakeWriter({"p1": ["x(", "y(", "z("]})
    interp = interpret(data, writer)
    result = interp.phrases[0]
    assert len(writer.requests) == 3
    assert not result.parsed and not result.passed
    assert result.notation == baseline_phrase(hymn_evidence(data)[0])
    assert isinstance(interp.string, HymnString)
    assert interp.string.phrases[0].notation == result.notation


def test_wrong_syllables_fail_before_the_round_trip(monkeypatch):
    lines = ["ⲁ:2 ^ ⲉ:2"]
    data = given(lines)
    calls = []
    real = loop._round_trip
    monkeypatch.setattr(loop, "_round_trip", lambda *a: calls.append(1) or real(*a))
    expected = hymn_evidence(data)[0].syllables[1].lyric
    interp = interpret(data, FakeWriter({"p1": ["ⲁ:2 ^ ⲓ:2", lines[0]]}))
    first = interp.phrases[0].tries[0]
    assert not first.parsed
    assert any(expected in error for error in first.errors)
    assert len(calls) == 1  # only the second try reached the check


def test_wrong_red_letter_is_a_try_error():
    from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
    from hymnstring.contracts.text import LetterFlag
    data = given(["ⲁ:2 ^ ⲉ:2"])
    # give the second syllable an added letter, as the sounds would
    text = data.text.syllables[1].text
    sound = data.sounds.syllables[1].model_copy(update={"added": (LetterFlag(position=len(text), letter="ⲁ"),)})
    data = data.model_copy(update={"sounds": data.sounds.model_copy(update={
        "syllables": (data.sounds.syllables[0], sound)})})
    expected = lyric_form(text, sound)
    assert "<+" in expected
    interp = interpret(data, FakeWriter({"p1": [f"ⲁ:2 ^ {text}:2", f"ⲁ:2 ^ {expected}:2"]}), max_tries=2)
    assert any(f"`{text}`" in error for error in interp.phrases[0].tries[0].errors)
    assert any(expected in error for error in interp.phrases[0].tries[0].errors)
    assert interp.phrases[0].tries[0].parsed is False


def test_split_red_letters_pass():
    from hymnstring.contracts.text import LetterFlag
    data = given(["ⲁ:2 ^ ⲉ:2"])
    text = data.text.syllables[0].text
    sound = data.sounds.syllables[0].model_copy(update={"silent": (LetterFlag(position=0, letter=text),)})
    data = data.model_copy(update={"sounds": data.sounds.model_copy(update={
        "syllables": (sound, data.sounds.syllables[1])})})
    interp = interpret(data, FakeWriter({"p1": [f"<-{text}>:2 ^ ⲉ:2"]}), max_tries=1)
    assert interp.phrases[0].parsed


def test_answer_is_cleaned():
    assert clean_notation("```\np2 ltr: ⲁ:2 ^ 1\n```", "p2") == "ⲁ:2 ^ 1"
    assert clean_notation("`p2 rtl:  ⲁ:2   ^ 1`", "p2") == "ⲁ:2 ^ 1"
    with pytest.raises(ValueError):
        clean_notation("1\n2", "p2")


def test_aliases_become_canonical():
    lines = ["ⲁ:2 ^ ⲉ:2"]
    data = given(lines)
    interp = interpret(data, FakeWriter({"p1": ["ⲁ:2 ↑ ⲉ:2"]}))
    assert len(interp.phrases[0].tries) == 1
    assert interp.phrases[0].notation == "ⲁ:2 ^ ⲉ:2"


def test_motif_shape_conflict_is_a_try_error():
    lines = ["#1[ⲁ:2 ^ 1] ⲉ:2", "v ⲟ:4 ^ 2"]
    data = given(lines)
    # p2 reuses the motif with another shape
    writer = FakeWriter({"p1": [lines[0]], "p2": ["#1[ⲟ:2 v 1] 2", lines[1]]})
    interp = interpret(data, writer, max_tries=2)
    assert interp.phrases[1].tries[0].errors
    assert not interp.phrases[1].tries[0].passed


def test_last_try_passed_phrases_are_kept():
    data = given(TRUE)
    report = RoundTripReport(steps=(), phrases=(
        PhraseCheck(phrase_id="p1", passed=True, pitch_error_cents=0.0, errors=()),
        PhraseCheck(phrase_id="p2", passed=False, pitch_error_cents=None, errors=("pitch: x",)),
    ))
    data = data.model_copy(update={"last_try": hymn_string(TRUE), "last_report": report})
    writer = FakeWriter({"p2": [TRUE[1]]})
    interp = interpret(data, writer)
    assert [r.phrase_id for r in interp.phrases] == ["p1", "p2"]
    assert interp.phrases[0].kept and interp.phrases[0].tries == ()
    assert [r.evidence.phrase_id for r in writer.requests] == ["p2"]
    first = writer.requests[0].tries[0]
    assert first.notation == TRUE[1] and first.errors == ("pitch: x",)
    assert interp.phrases[1].passed and len(interp.phrases[1].tries) == 1  # the context does not count
    assert interp.string == hymn_string(TRUE)


def test_baseline_runs_one_try():
    data = given(TRUE)
    interp = interpret(data, BaselineWriter(), max_tries=1)
    assert [len(r.tries) for r in interp.phrases] == [1, 1]


def test_claude_writer_passes_no_check():
    seen = {}

    class Fake:
        def ask_json(self, name, system, user, schema, check=None):
            seen.update(name=name, system=system, schema=schema, check=check)
            return {"notation": "ⲁ:2", "reason": "r"}

    data = given(TRUE)
    request = PhraseRequest(hymn_evidence(data)[0], (), (), ())
    assert ClaudeWriter(Fake()).write(request) == "ⲁ:2"
    assert seen["name"] == "interpreter" and seen["system"] is SYSTEM
    assert seen["schema"] is SCHEMA and seen["check"] is None


class Answers:
    """A recorder whose answers are given in order, as parsed JSON."""

    def __init__(self, answers):
        self.answers = list(answers)

    def ask_json(self, name, system, user, schema, check=None):
        return self.answers.pop(0)


@pytest.mark.parametrize("bad", [{"reason": "r"}, {"notation": None, "reason": "r"}, {"notation": 7, "reason": "r"},
                                 {"notation": ["ⲁ:2"], "reason": "r"}, ["ⲁ:2"], "ⲁ:2"])
def test_an_answer_with_no_notation_string_is_an_ordinary_failed_try(bad):
    """D7: a recorded answer with a missing or non-string notation is refused like any bad answer, not a crash that
    every replay would repeat."""
    lines = ["ⲁ:2 ^ ⲉ:2"]
    data = given(lines)
    interp = interpret(data, ClaudeWriter(Answers([bad, {"notation": lines[0], "reason": "r"}])))
    result = interp.phrases[0]
    assert len(result.tries) == 2
    assert result.tries[0].notation == "" and not result.tries[0].parsed and result.tries[0].errors
    assert result.passed and result.notation == lines[0]


def test_claude_writer_replays_a_recording(tmp_path):
    data = given(TRUE)
    request = PhraseRequest(hymn_evidence(data)[0], (), (), ())
    user = user_message(request)
    recorder = Recorder(tmp_path, mode="replay")
    key = recorder.key(SYSTEM, user, SCHEMA)
    body = {"key": key, "response": {"text": json.dumps({"notation": TRUE[0], "reason": "r"}, ensure_ascii=False)}}
    (tmp_path / f"interpreter-{key[:16]}.json").write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    assert ClaudeWriter(recorder).write(request) == TRUE[0]


def test_round_trip_runs_on_the_hymn_so_far(monkeypatch):
    data = given(TRUE)
    seen = []
    real = loop._round_trip

    def spy(string, k, d):
        seen.append((len(string.phrases), k))
        return real(string, k, d)

    monkeypatch.setattr(loop, "_round_trip", spy)
    interpret(data, FakeWriter(true_answers(TRUE)))
    assert seen == [(1, 0), (2, 1)]


def test_interpret_with_a_breath_at_a_syllable_start_is_valid():
    from hymnstring.contracts.base import TimeSpan
    data = given(["ⲁ:2 ⲉ:2 ⲟ:2"])
    s1 = data.syllable_times.syllables[1]
    data = data.model_copy(update={"note_starts": data.note_starts.model_copy(
        update={"breaths": (TimeSpan(start_s=s1.start_s, end_s=s1.start_s + 0.2),)})})
    interp = interpret(data, BaselineWriter(), 1)
    assert [p.notation for p in interp.string.phrases] == ["ⲁ:2 .1 ⲉ:1 ⲟ:2"]


def test_interpret_with_a_note_before_its_phrase_window_is_valid():
    from hymnstring.nodes.round_trip_check.text import text_errors
    data = given(["ⲁ:2 ⲉ:2", "ⲟ:2 ⲁ:2"])
    notes = list(data.note_starts.notes)
    first = [i for i, n in enumerate(notes) if n.cause == "syllable_start"]
    third = first[2]
    notes[third] = notes[third].model_copy(update={"start_s": notes[third].start_s - 0.1})
    data = data.model_copy(update={"note_starts": data.note_starts.model_copy(update={"notes": tuple(notes)})})
    interp = interpret(data, BaselineWriter(), 1)
    from hymnstring.notation import parse_hymn
    hymn = parse_hymn("\n".join(f"{p.phrase_id} {p.direction}: {p.notation}" for p in interp.string.phrases))
    assert text_errors(hymn, data.text) == {}


LINES = ["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"]
FIX = "v ⲟ:4 ^3 2"  # parses, and fails the round trip on this audio


def _with_fix(data, after=FIX, reviewer=None):
    from hymnstring.contracts import LibraryEntry, ReviewRecord
    from hymnstring.library import STAND_IN
    fix = ReviewRecord(format_version=1, fingerprint="f", phrase_id="p2", before=LINES[1], after=after,
                       comment="", reviewer=reviewer or STAND_IN, caused_by=None)
    return data.model_copy(update={"library": LibraryEntry(fingerprint="f", strings=(), corrections=(fix,))})


def test_a_try_that_follows_a_saved_fix_is_kept_though_it_fails():
    writer = FakeWriter({"p1": [LINES[0]], "p2": [FIX]})
    interp = interpret(_with_fix(given(LINES)), writer)
    result = interp.phrases[1]
    assert len(result.tries) == 1 and result.parsed and not result.passed
    assert interp.string.phrases[1].notation == FIX
    assert "stand-in correction (not a cantor): v ⲟ:4 ^ 2 → v ⲟ:4 ^3 2" in user_message(writer.requests[1])


def test_a_failing_try_that_differs_from_the_fix_is_retried():
    other = "v ⲟ:4 ^4 2"
    interp = interpret(_with_fix(given(LINES)), FakeWriter({"p1": [LINES[0]], "p2": [other, other, other]}))
    assert len(interp.phrases[1].tries) == 3


def test_a_cantor_fix_is_kept_the_same_way():
    interp = interpret(_with_fix(given(LINES), reviewer="cantor"), FakeWriter({"p1": [LINES[0]], "p2": [FIX]}))
    assert len(interp.phrases[1].tries) == 1


def test_follows_fix_compares_tokens_and_survives_a_motif_reference():
    from hymnstring.nodes.hazzat_interpreter.loop import follows_fix
    assert follows_fix("p2", "v ⲟ:4 ^3 2", (FIX,)) and not follows_fix("p2", "v ⲟ:4 ^ 2", (FIX,))
    assert not follows_fix("p2", "#1", (FIX,)) and not follows_fix("p2", FIX, ())
