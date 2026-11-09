import hashlib
import json
import unicodedata
from pathlib import Path

import pytest

from hymnstring.contracts import HymnText, PreparedText
from hymnstring.text import TextError, prepare

HYMN = "Ⲁⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ\nⲛⲓⲁⲩⲗⲏⲟⲩ\n\n+ Ⲁⲙⲏⲛ ⲁ̅ⲗ̅.\nⲀⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ"
FIXTURES = Path(__file__).parent.parent / "fixtures" / "contracts"


def prepared(text, tradition="greco_bohairic"):
    return prepare(HymnText(text=text, tradition=tradition))


def test_a_two_stanza_hymn_field_by_field():
    result = prepared(HYMN)

    texts = ["Ⲁ", "ⲙⲏⲛ", "ⲡ̀", "ϭⲟⲓⲥ", "ⲛⲓ", "ⲁⲩ", "ⲗⲏ", "ⲟⲩ", "Ⲁ", "ⲙⲏⲛ", "ⲁⲗ", "ⲗⲏ", "ⲗⲟⲩ", "ⲓ", "ⲁ", "Ⲁ", "ⲙⲏⲛ", "ⲡ̀", "ϭⲟⲓⲥ"]
    words = [0, 0, 1, 1, 2, 2, 2, 2, 3, 3, 4, 4, 4, 4, 4, 5, 5, 6, 6]
    greek = [True, True, False, False, False, True, True, True, True, True, True, True, True, True, True, True, True, False, False]
    vowels = [None, None, "ⲉ"] + [None] * 14 + ["ⲉ", None]
    assert [s.index for s in result.syllables] == list(range(19))
    assert [s.text for s in result.syllables] == texts
    assert [s.word_index for s in result.syllables] == words
    assert [s.is_greek for s in result.syllables] == greek
    assert [s.implied_vowel for s in result.syllables] == vowels
    spans = [(0, 3), (4, 7), (8, 14), (15, 18)]
    assert [(l.first_syllable, l.last_syllable) for l in result.lines] == spans
    assert [l.index for l in result.lines] == [0, 1, 2, 3]
    assert [l.verse_index for l in result.lines] == [0, 0, 1, 1]
    assert [l.repeat_of for l in result.lines] == [None, None, None, 0]
    assert [l.text for l in result.lines] == ["Ⲁⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ", "ⲛⲓⲁⲩⲗⲏⲟⲩ", "+ Ⲁⲙⲏⲛ ⲁ̅ⲗ̅.", "Ⲁⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ"]
    assert result.tradition == "greco_bohairic"
    PreparedText.model_validate(result.model_dump())


def test_a_line_repeats_an_earlier_one_after_abbreviations_are_expanded():
    result = prepared("Ⲁⲙⲏⲛ ⲁ̅ⲗ̅.\n+ Ⲁⲙⲏⲛ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ:")

    assert [l.repeat_of for l in result.lines] == [None, 0]


def test_a_line_that_only_partly_matches_repeats_nothing():
    result = prepared("Ⲁⲙⲏⲛ\nⲀⲙⲏⲛ ⲁⲙⲏⲛ")

    assert [l.repeat_of for l in result.lines] == [None, None]


def test_the_fingerprint_is_the_digest_of_the_words():
    words = "ⲁⲙⲏⲛ ⲡϭⲟⲓⲥ\nⲛⲓⲁⲩⲗⲏⲟⲩ\nⲁⲙⲏⲛ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ\nⲁⲙⲏⲛ ⲡϭⲟⲓⲥ"
    expected = "sha256:" + hashlib.sha256(words.encode("utf-8")).hexdigest()

    assert prepared(HYMN).fingerprint == expected


def test_the_fingerprint_ignores_normal_form_and_punctuation():
    plain = prepared("Ⲁⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ").fingerprint

    assert prepared(unicodedata.normalize("NFD", "Ⲁⲙⲏⲛ ⲡ̀ϭⲟⲓⲥ")).fingerprint == plain
    assert prepared("+ Ⲁⲙⲏⲛ, ⲡ̀ϭⲟⲓⲥ:").fingerprint == plain


def test_an_old_bohairic_hymn_is_refused():
    with pytest.raises(TextError, match="Greco-Bohairic"):
        prepared("Ⲁⲙⲏⲛ", tradition="old_bohairic")


def test_a_word_with_nothing_to_sing_names_its_line_and_word():
    with pytest.raises(TextError, match=r"line 3.*ⲛⲧ"):
        prepared("Ⲁⲙⲏⲛ\n\nⲛⲧ")


@pytest.mark.parametrize("text", ["+", ":", "\n+\n:\n"])
def test_a_text_with_no_words_is_refused(text):
    with pytest.raises(TextError, match="the text has no words"):
        prepared(text)


def test_a_line_that_differs_in_one_letter_is_not_a_repeat():
    assert [l.repeat_of for l in prepared("ⲁⲙⲏⲛ\nⲁⲙⲏⲓ").lines] == [None, None]


def test_a_syllable_holding_letters_of_the_prefix_and_the_stem_is_greek():
    # rule 24, last sentence: ⲡⲉⲛ + ⲁⲅⲁⲑⲟⲥ, and the stem starts inside the syllable ⲛⲁ
    result = prepared("ⲡⲉⲛⲁⲅⲁⲑⲟⲥ")

    assert [s.text for s in result.syllables] == ["ⲡⲉ", "ⲛⲁ", "ⲅⲁ", "ⲑⲟⲥ"]
    assert [s.is_greek for s in result.syllables] == [False, True, True, True]


@pytest.mark.parametrize("text, line", [("\ufeffⲁⲙⲏⲛ\nⲛⲧ", 2), ("\ufeffⲛⲧ", 1)])
def test_a_syllable_error_after_a_byte_order_mark_names_its_line(text, line):
    with pytest.raises(TextError, match=rf"line {line}\b.*ⲛⲧ"):
        prepared(text)


def test_the_contract_example_still_validates():
    PreparedText.model_validate(json.loads((FIXTURES / "prepared_text.json").read_text(encoding="utf-8")))
    assert prepared(json.loads((FIXTURES / "hymn_text.json").read_text(encoding="utf-8"))["text"]).lines
