"""pronounce() on a small literal text, replaying a recording written by hand into tmp_path."""

import pytest

from pronounce_helpers import ANSWER, TEXT, record
from hymnstring.contracts import PreparedText, Sounds
from hymnstring.llm import LLMError
from hymnstring.pronounce import PronounceError, pronounce
from hymnstring.pronounce.agent import words_of


@pytest.fixture
def recorder(tmp_path):
    return record(tmp_path)


def test_the_result_is_valid_sounds_in_syllable_order(recorder):
    result = pronounce(TEXT, recorder)

    assert Sounds.model_validate(result.model_dump(mode="json")) == result
    assert [s.syllable_index for s in result.syllables] == list(range(16))
    assert result.tradition == "greco_bohairic"


def test_two_runs_are_byte_identical(recorder):
    first = pronounce(TEXT, recorder).model_dump_json()
    assert pronounce(TEXT, recorder).model_dump_json() == first


def test_every_romanised_form_is_lowercase_letters_and_non_empty(recorder):
    for s in pronounce(TEXT, recorder).syllables:
        assert s.romanised and s.romanised.replace("'", "").isalpha() and s.romanised == s.romanised.lower()


def test_a_corrected_word_carries_claudes_sounds_and_the_rest_the_tables(recorder):
    result = pronounce(TEXT, recorder).syllables
    assert [s.sounds for s in result[2:5]] == [("a",), ("b", "r", "a"), ("a",)]
    table = {w.index: w.sounds for w in words_of(TEXT)}
    assert [s.sounds for s in result[0:2]] == list(table[0])
    assert [s.sounds for s in result[5:9]] == list(table[2]) + list(table[3])


def test_gray_and_red_letters_go_on_the_syllable_they_name(recorder):
    result = pronounce(TEXT, recorder).syllables

    assert [(f.position, f.letter) for f in result[2].added] == [(1, "ⲛ")]
    assert [(f.position, f.letter) for f in result[4].silent] == [(1, "ⲙ")]
    assert all(not s.silent and not s.added for i, s in enumerate(result) if i not in (2, 4, 13, 15))


def test_hand_worked_literal(recorder):
    got = [(s.sounds, s.romanised) for s in pronounce(TEXT, recorder).syllables]

    assert got == [
        (("a",), "a"), (("l", "i"), "li"),  # word 0, rules 3, 15
        (("a",), "a"), (("b", "r", "a"), "bra"), (("a",), "a"),  # word 1, Claude's
        (("e", "n"), "en"), (("θ", "o", "k"), "thok"),  # word 2: jinkim, rule 16; ⲑ rule 10
        (("ʃ", "e"), "she"), (("r", "e"), "re"),  # word 3 Greek: ⲭ before ⲉ is ʃ, rule 11
        (("a",), "a"), (("l", "i"), "li"),  # word 4 repeats word 0
        (("k", "e"), "ke"), (("ʃ", "e"), "she"),  # words 5, 6: ⲭⲉ Coptic, then Greek
        (("a",), "a"), (("b", "r", "a"), "bra"), (("a",), "a"),  # word 7 repeats word 1
    ]


def test_a_repeated_word_gets_the_same_answer_each_time(recorder):
    result = pronounce(TEXT, recorder).syllables
    assert result[0:2] == tuple(
        s.model_copy(update={"syllable_index": i}) for i, s in enumerate(result[9:11])
    )


def test_the_same_letters_with_a_different_greek_flag_are_two_entries_with_their_own_sounds(recorder):
    words = words_of(TEXT)
    assert len(words) == 6  # the repeats of words 0 and 1 are not new entries
    assert (words[4].syllables, words[4].greek) == (("ⲭⲉ",), (False,))
    assert (words[5].syllables, words[5].greek) == (("ⲭⲉ",), (True,))

    result = pronounce(TEXT, recorder).syllables

    # rule 11: ⲭ is k in a Coptic word and ʃ before ⲉ in a Greek one
    assert (result[11].sounds, result[11].romanised) == (("k", "e"), "ke")
    assert (result[12].sounds, result[12].romanised) == (("ʃ", "e"), "she")


def test_a_repeated_corrected_word_gets_the_corrections_and_flags_again(recorder):
    result = pronounce(TEXT, recorder).syllables

    assert [s.sounds for s in result[13:16]] == [("a",), ("b", "r", "a"), ("a",)]
    assert [s.romanised for s in result[13:16]] == ["a", "bra", "a"]
    assert [(f.position, f.letter) for f in result[13].added] == [(1, "ⲛ")]
    assert [(f.position, f.letter) for f in result[15].silent] == [(1, "ⲙ")]
    assert not result[14].silent and not result[14].added
    assert not result[13].silent and not result[15].added


def test_old_bohairic_is_refused(recorder):
    old = PreparedText.model_validate({**TEXT.model_dump(mode="json"), "tradition": "old_bohairic"})
    with pytest.raises(PronounceError, match="old_bohairic"):
        pronounce(old, recorder)


def test_a_bad_answer_is_an_llm_error(tmp_path):
    bad = record(tmp_path, {"corrections": [{**ANSWER["corrections"][0], "index": 9}]})
    with pytest.raises(LLMError):
        pronounce(TEXT, bad)
