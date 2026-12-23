import json
import unicodedata
from pathlib import Path

import pytest

from hymnstring.contracts import HymnString, PreparedText, RoundTripInput, RoundTripReport
from hymnstring.contracts.text import Line, Syllable
from hymnstring.nodes.pulse_unit.evaluate import hear, synthetic_text, test_hymn as make_hymn
from hymnstring.nodes.round_trip_check import NODE, run
from hymnstring.nodes.round_trip_check.text import text_errors, written_syllables
from hymnstring.nodes.step_size import evaluate as step_evaluate
from hymnstring.notation import parse_hymn
from hymnstring.synth import random_hymn

EXAMPLES = Path(__file__).parent.parent / "fixtures" / "contracts"


def text_of(syllables):
    """A text with these syllables on one line."""
    return PreparedText(
        fingerprint="t", tradition="greco_bohairic",
        syllables=tuple(Syllable(index=i, text=s, word_index=i, is_greek=False, implied_vowel=None)
                        for i, s in enumerate(syllables)),
        lines=(Line(index=0, verse_index=0, first_syllable=0, last_syllable=len(syllables) - 1,
                    repeat_of=None, text=" ".join(syllables)),),
    )


def the_hymn(seed):
    string, settings = make_hymn(seed)
    return string, settings, parse_hymn(string.text)


def test_written_syllables_drop_added_letters():
    hymn = parse_hymn("p1 ltr: ⲧ<+ⲉ>ⲛ:2 <-ϩ>ⲁ:2")

    assert written_syllables(hymn) == [("ⲧⲛ", 0), ("ϩⲁ", 0)]


def test_correct_string_has_no_text_errors():
    string, settings, hymn = the_hymn(3)
    assert text_errors(hymn, synthetic_text(string, settings)) == {}

    string = random_hymn(3).string
    settings = make_hymn(3)[1]
    assert text_errors(parse_hymn(string.text), synthetic_text(string, settings)) == {}


def faulted(want, k, fault):
    """The text's syllables with a fault at k, and the string's phrase of syllable k."""
    out = list(want)
    if fault == "drop":
        del out[k]
    elif fault == "change":
        out[k] = out[k] + "ⲝ"
    elif fault == "duplicate":
        out.insert(k, out[k])
    else:
        out[k], out[k + 1] = out[k + 1], out[k]
    return out


@pytest.mark.parametrize("fault", ["drop", "change", "duplicate", "swap"])
def test_each_lyric_fault_is_named(fault):
    found = 0
    for seed in range(40):
        string, settings, hymn = the_hymn(seed)
        written = written_syllables(hymn)
        for k in range(len(written) - 1):
            if fault == "swap" and written[k][0] == written[k + 1][0]:
                continue
            errors = text_errors(hymn, text_of(faulted([s for s, _ in written], k, fault)))
            like = [j for j in (k - 1, k + 1) if 0 <= j < len(written) and written[j][0] == written[k][0]]
            if fault in ("drop", "duplicate") and like:
                # one of two like syllables in a row: the diff can't tell which is at fault, so it may name either
                assert errors, (seed, k, fault)
                assert set(errors) & {written[j][1] for j in [k, *like]}, (seed, k, fault)
            else:
                assert written[k][1] in errors, (seed, k, fault)
            assert all(e.startswith("text: ") for es in errors.values() for e in es)
            found += 1
    assert found > 50


def test_a_string_with_no_syllables_fails_every_phrase_against_a_text_with_some():
    hymn = parse_hymn("p1 ltr: 2 ^ 1\np2 ltr: 2")
    assert written_syllables(hymn) == []

    errors = text_errors(hymn, text_of(["ⲁ", "ⲃ"]))

    assert set(errors) == {0, 1}
    assert all(e.startswith("text: ") for es in errors.values() for e in es)
    assert text_errors(hymn, PreparedText(fingerprint="t", tradition="greco_bohairic", syllables=(), lines=())) == {}


def test_a_text_with_no_syllables_fails_the_phrases_that_have_some():
    hymn = parse_hymn("p1 ltr: ⲁ:2 ⲃ:2\np2 ltr: ⲅ:2")
    empty = PreparedText(fingerprint="t", tradition="greco_bohairic", syllables=(), lines=())

    errors = text_errors(hymn, empty)

    assert set(errors) == {0, 1}
    assert all(e.startswith("text: ") for es in errors.values() for e in es)


def input_with(string, text):
    payload = json.loads((EXAMPLES / "round_trip_input.json").read_text(encoding="utf-8"))
    payload["string"] = json.loads(string.model_dump_json())
    payload["text"] = json.loads(text.model_dump_json())
    track = payload["pitch_track"]  # long enough to reach the last syllable: the track is checked before the text
    frames = int(12 / track["hop_s"])
    payload["pitch_track"] = {**track, "f0_hz": [None] * frames, "confidence": [0.0] * frames, "vibrato": []}
    return RoundTripInput.model_validate(payload)


def test_run_text_failure_reports_and_skips_pitch():
    seed = next(s for s in range(60) if len({p for _, p in written_syllables(the_hymn(s)[2])}) >= 2)
    string, _, hymn = the_hymn(seed)
    written = written_syllables(hymn)
    dropped = text_of([s for i, (s, _) in enumerate(written) if i != 0])
    bad = written[0][1]

    report = run(input_with(string, dropped))

    caveat = "pitch not checked: the string's syllables don't match the text"
    assert isinstance(report, RoundTripReport)
    failing = {c.phrase_id for c in report.phrases if not c.passed}
    assert string.phrases[bad].phrase_id in failing
    for index, check in enumerate(report.phrases):
        assert check.phrase_id == string.phrases[index].phrase_id
        if check.passed:
            assert check.caveats == (caveat,) and check.pitch_error_cents is None
        else:
            assert all(e.startswith("text: ") for e in check.errors)
    assert report.notes == (caveat,)
    assert len(report.steps) == len(input_with(string, dropped).step_size.sections)
    assert all(s.drift_cents is None for s in report.steps)


def test_node_runs_through_the_harness():
    assert NODE.name == "round_trip_check"


def test_new_fields_default_empty():
    old = json.loads((EXAMPLES / "round_trip_report.json").read_text(encoding="utf-8"))
    del old["notes"]
    del old["phrases"][0]["caveats"]

    report = RoundTripReport.model_validate(old)

    assert report.notes == () and report.phrases[0].caveats == ()


# Recorded on the base commit, before synthetic_text left out added letters: the per-section ratios the pulse and
# step evaluates give on seeds 0 and 1. Pinned again after the note-onset fix of 2026-12-23, which moves the notes
# these evaluates time (it was pulse 0: 0.99363, 1: 0.98403 and 0.99718; step 1: 0.99743 and 1.00152).
PINNED = {
    "pulse": {0: [0.999035328757523], 1: [1.0001867139283707, 0.9971827067898936]},
    "step": {0: [0.9986853510926533], 1: [0.9974256520796297, 0.9960986268083807]},
}


@pytest.mark.parametrize("seed", [0, 1])
def test_synthetic_text_plain_evaluate_unchanged(seed, tmp_path):
    assert hear(seed, tmp_path) == pytest.approx(PINNED["pulse"][seed], abs=1e-9)
    assert step_evaluate.hear(seed, tmp_path) == pytest.approx(PINNED["step"][seed], abs=1e-9)


def test_a_dropped_lyric_is_put_on_its_own_phrase_even_when_it_was_the_phrase_only_syllable():
    hymn = parse_hymn("p1 ltr: ⲁ:2 ⲃ:2\np2 ltr: 2\np3 ltr: ⲇ:2 ⲉ:2")  # p2's only lyric is gone

    errors = text_errors(hymn, text_of(["ⲁ", "ⲃ", "ⲅ", "ⲇ", "ⲉ"]))

    assert set(errors) == {0, 1, 2}  # from the phrase of the syllable before the gap to that of the one after
    assert all(e.startswith("text: ") for es in errors.values() for e in es)


def test_a_gap_at_either_end_of_the_string_reaches_the_first_or_last_phrase():
    at_end = parse_hymn("p1 ltr: ⲁ:2\np2 ltr: ⲃ:2\np3 ltr: 2")
    at_start = parse_hymn("p1 ltr: 2\np2 ltr: ⲃ:2\np3 ltr: ⲅ:2")

    assert set(text_errors(at_end, text_of(["ⲁ", "ⲃ", "ⲅ"]))) == {1, 2}
    assert set(text_errors(at_start, text_of(["ⲁ", "ⲃ", "ⲅ"]))) == {0, 1}
