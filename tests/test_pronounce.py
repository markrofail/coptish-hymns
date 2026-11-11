"""pronounce() on a small literal text, replaying a recording written by hand into tmp_path."""

import re

import pytest

from pronounce_helpers import ANSWER, FIFTY_LINES, RECORDED, TEXT, record
from hymnstring.contracts import PreparedText, Sounds
from hymnstring.llm import LLMError, Recorder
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
    bad = record(tmp_path, {1: {"corrections": [{**ANSWER[1]["corrections"][0], "reason": ""}]}})
    with pytest.raises(LLMError):
        pronounce(TEXT, bad)


# The recorded answer for the 50 lines makes no correction; the name Emmanuel reads by rule 5.
EMMANUEL = ("ⲛ\u0300", "Ⲉⲙ", "ⲙⲁ", "ⲛⲟⲩ", "ⲏⲗ")


@pytest.fixture(scope="module")
def fifty():
    return pronounce(FIFTY_LINES, Recorder(RECORDED, mode="replay"))


def _words_by_syllable():
    """For each syllable index, its words_of entry, found by syllable texts and Greek flags."""
    table = {(w.syllables, w.greek): w for w in words_of(FIFTY_LINES)}
    members = {}
    for s in FIFTY_LINES.syllables:
        members.setdefault(s.word_index, []).append(s)
    return {
        s.index: (table[(tuple(p.text for p in group), tuple(p.is_greek for p in group))], i)
        for group in members.values()
        for i, s in enumerate(group)
    }


def test_the_fifty_lines_replay_as_valid_sounds_in_order(fifty):
    assert Sounds.model_validate(fifty.model_dump(mode="json")) == fifty
    assert [s.syllable_index for s in fifty.syllables] == list(range(584))


def test_the_fifty_lines_give_byte_identical_runs(fifty):
    again = pronounce(FIFTY_LINES, Recorder(RECORDED, mode="replay"))
    assert again.model_dump_json() == fifty.model_dump_json()


def test_every_romanised_form_of_the_fifty_lines_is_lowercase_letters(fifty):
    assert all(re.fullmatch(r"[a-z']+", s.romanised) for s in fifty.syllables)


def test_every_syllable_of_the_fifty_lines_carries_the_tables_sounds_and_emmanuel_reads_by_rule_5(fifty):
    owner = _words_by_syllable()
    emmanuel_seen = 0
    for s in fifty.syllables:
        w, i = owner[s.syllable_index]
        if w.syllables == EMMANUEL:
            emmanuel_seen += 1
            assert [x for x in s.romanised.split()] == [("en", "em", "ma", "no", "wil")[i]]
        assert s.sounds == w.sounds[i]
    assert emmanuel_seen >= 5 and emmanuel_seen % 5 == 0


def _first_occurrence(result, syllables):
    texts = [s.text for s in FIFTY_LINES.syllables]
    n = len(syllables)
    start = next(k for k in range(len(texts) - n + 1) if tuple(texts[k : k + n]) == syllables)
    return [(s.sounds, s.romanised) for s in result.syllables[start : start + n]]


def test_hand_checked_name_follows_rule_5(fifty):
    assert _first_occurrence(fifty, EMMANUEL) == [
        (("e", "n"), "en"),
        (("e", "m"), "em"),
        (("m", "a"), "ma"),
        (("n", "o"), "no"),
        (("w", "i", "l"), "wil"),
    ]


def test_hand_checked_uncorrected_word(fifty):
    # Rule 5: ⲟⲩ before ⲱ is o, the w opens the next syllable (rule 17); rule 4: ⲓ of ⲱⲓ is j; rule 18: j is y.
    assert _first_occurrence(fifty, ("ⲡⲓ", "ⲟⲩ", "ⲱⲓ", "ⲛⲓ")) == [
        (("p", "i"), "pi"),
        (("o",), "o"),
        (("w", "o", "j"), "woy"),
        (("n", "i"), "ni"),
    ]


def test_a_letter_no_rule_reads_raises_pronounce_error_naming_it_and_the_word(tmp_path):
    odd = PreparedText.model_validate(
        {
            "fingerprint": "odd",
            "tradition": "greco_bohairic",
            "syllables": [
                {"index": 0, "text": "ⲁ", "word_index": 0, "is_greek": False, "implied_vowel": None},
                {"index": 1, "text": "ⲋⲁ", "word_index": 0, "is_greek": False, "implied_vowel": None},
            ],
            "lines": [{"index": 0, "verse_index": 0, "text": "ⲁⲋⲁ", "first_syllable": 0, "last_syllable": 1, "repeat_of": None}],
        }
    )
    with pytest.raises(PronounceError) as error:
        pronounce(odd, Recorder(tmp_path, mode="replay"))
    assert "ⲋ" in str(error.value) and "ⲁⲋⲁ" in str(error.value)
