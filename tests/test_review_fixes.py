import pytest
from pydantic import ValidationError

from hymnstring.contracts.judgement import HymnString, PhraseString, ReviewRecord
from hymnstring.notation import NotationError, parse_hymn
from hymnstring.review.fixes import FixRefused, apply_fix
from tests.review_helpers import ascii_fix_of, fixture_string, fixture_text


def fix(string, after, phrase_id="p1", text=None):
    return apply_fix(string, text or fixture_text(), phrase_id=phrase_id, after=after, comment="c", reviewer="r")


def test_a_valid_fix_is_saved_in_canonical_form():
    string = fixture_string()
    after = ascii_fix_of(string)

    new, record = fix(string, "  " + after + "  ")

    assert new.phrases[0].notation == after
    assert isinstance(new, HymnString)
    assert record.before == string.phrases[0].notation
    assert record.after == after
    assert record.fingerprint == fixture_text().fingerprint
    assert record.format_version == 1
    assert record.caused_by is None
    assert (record.comment, record.reviewer, record.phrase_id) == ("c", "r", "p1")


def test_hazzat_sign_input_is_normalised():
    string = fixture_string()
    ascii_after = ascii_fix_of(string)
    signs = ascii_after.replace("#1[", "①[").replace(" ^ ", " ↑ ").replace(" v ", " ↓ ")
    assert signs != ascii_after

    assert fix(string, signs) == fix(string, ascii_after)


def test_an_unparsable_fix_is_refused_with_the_parsers_message():
    string = fixture_string()
    with pytest.raises(NotationError) as parser_error:
        parse_hymn("p1 ltr: 2 ^ (")
    with pytest.raises(FixRefused) as refused:
        fix(string, "2 ^ (")
    assert str(parser_error.value) in str(refused.value)


def test_an_invalid_fix_is_refused():
    with pytest.raises(FixRefused) as refused:
        fix(fixture_string(), "2 ^")  # ends on a move
    assert "p1" in str(refused.value)


def test_an_unknown_phrase_is_refused():
    with pytest.raises(FixRefused, match="p9"):
        fix(fixture_string(), "2 ^ 2", phrase_id="p9")


def test_an_empty_or_multi_line_fix_is_refused():
    for after in ("", "   ", "2\np2 ltr: 2"):
        with pytest.raises(FixRefused):
            fix(fixture_string(), after)


def test_an_unchanged_fix_is_refused():
    string = fixture_string()
    with pytest.raises(FixRefused, match="change"):
        fix(string, string.phrases[0].notation)
    with pytest.raises(FixRefused, match="change"):
        fix(string, " " + string.phrases[0].notation.replace("#1[", "①[") + " ")


def test_a_rtl_phrase_fix_keeps_its_direction():
    string = HymnString(
        format_version=1,
        phrases=(PhraseString(phrase_id="p1", direction="rtl", notation="2 ^ 2"),),
    )

    new, record = fix(string, "2 ^ 4")

    assert new.phrases[0].direction == "rtl"
    assert new.phrases[0].notation == "2 ^ 4"
    assert record.before == "2 ^ 2" and record.after == "2 ^ 4"


def test_two_fixes_in_a_row_chain_before_and_after():
    string = fixture_string()
    first_after = ascii_fix_of(string)
    second_after = first_after[:-1] + "8"

    once, first = fix(string, first_after)
    twice, second = fix(once, second_after)

    assert second.before == first.after == first_after
    assert twice.phrases[0].notation == second_after


def two_phrases():
    return HymnString(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="#1[2 ^ 1] 2"),
            PhraseString(phrase_id="p2", direction="ltr", notation="v #1[2 ^ 1]"),
        ),
    )


def test_a_motif_copy_is_saved_written_out_in_full():
    # The writer expands `[...]#1`, so the record's sides parse alone and nothing depends on p1.
    new, record = fix(two_phrases(), "v [...]#1 4", phrase_id="p2")

    assert record.after == "v #1[2 ^ 1] 4"
    assert new.phrases[1].notation == "v #1[2 ^ 1] 4"
    assert new.phrases[0] == two_phrases().phrases[0]


def test_a_fix_that_changes_the_shape_of_an_earlier_motif_is_refused():
    with pytest.raises(FixRefused, match="motif_shape"):
        fix(two_phrases(), "v #1[2 ^ 2] 4", phrase_id="p2")


def test_a_phrase_the_record_cannot_hold_alone_is_refused_and_says_why(monkeypatch):
    # ReviewRecord parses its sides alone. No canonical text we found trips it, so force the case.
    def refuse(**_):
        raise ValidationError.from_exception_data("ReviewRecord", [{"type": "value_error", "loc": (), "input": 0, "ctx": {"error": ValueError("x")}}])

    monkeypatch.setattr("hymnstring.review.fixes.ReviewRecord", refuse)
    with pytest.raises(FixRefused, match="cannot be recorded as a fix on its own"):
        fix(two_phrases(), "v #1[2 ^ 1] 4", phrase_id="p2")


def test_coptic_text_survives():
    string = fixture_string()
    _, record = fix(string, ascii_fix_of(string))

    assert "ⲗⲏ" in record.after
    assert ReviewRecord.model_validate_json(record.model_dump_json()) == record


def test_the_guard_message_is_neutral_and_keeps_the_detail(monkeypatch):
    def refuse(**_):
        raise ValidationError.from_exception_data("ReviewRecord", [{"type": "value_error", "loc": (), "input": 0, "ctx": {"error": ValueError("x")}}])

    monkeypatch.setattr("hymnstring.review.fixes.ReviewRecord", refuse)
    with pytest.raises(FixRefused) as refused:
        fix(two_phrases(), "v #1[2 ^ 1] 4", phrase_id="p2")
    message = str(refused.value)
    assert "copies a motif" not in message
    assert "Detail:" in message


def test_a_problem_already_in_an_untouched_line_does_not_block_a_fix():
    broken = HymnString.model_construct(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="2 ^"),  # ends on a move
            PhraseString(phrase_id="p2", direction="ltr", notation="2 ^ 2"),
        ),
    )

    new, record = fix(broken, "2 ^ 4", phrase_id="p2")

    assert record.after == "2 ^ 4"
    assert new.phrases[1].notation == "2 ^ 4"
    assert new.phrases[0].notation == "2 ^"


def test_a_problem_the_fix_introduces_still_blocks_even_when_others_exist():
    broken = HymnString.model_construct(
        format_version=1,
        phrases=(
            PhraseString(phrase_id="p1", direction="ltr", notation="2 ^"),
            PhraseString(phrase_id="p2", direction="ltr", notation="2 ^ 2"),
        ),
    )
    with pytest.raises(FixRefused, match="p2"):
        fix(broken, "2 ^", phrase_id="p2")
