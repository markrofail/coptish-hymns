"""pronounce() on a small literal text, replaying a recording written by hand into tmp_path."""

import json

import pytest

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.llm import LLMError, Recorder
from hymnstring.pronounce import PronounceError, pronounce
from hymnstring.pronounce.agent import PROMPT, SCHEMA, _request, words_of

JINKIM = "̀"


def syl(index, text, word, greek=False, implied=None):
    return {"index": index, "text": text, "word_index": word, "is_greek": greek, "implied_vowel": implied}


# Three lines. Words: 0 ⲁ-ⲗⲏ, 1 ⲁ-ⲃⲣⲁ-ⲁⲙ, 2 ⲛ̀-ⲑⲟⲕ (a jinkim), 3 Ⲭⲉ-ⲣⲉ (Greek), 4 ⲁ-ⲗⲏ again.
TEXT = PreparedText.model_validate(
    {
        "fingerprint": "pronounce-test",
        "tradition": "greco_bohairic",
        "syllables": [
            syl(0, "ⲁ", 0), syl(1, "ⲗⲏ", 0),
            syl(2, "ⲁ", 1), syl(3, "ⲃⲣⲁ", 1), syl(4, "ⲁⲙ", 1),
            syl(5, "ⲛ" + JINKIM, 2, implied="e"), syl(6, "ⲑⲟⲕ", 2),
            syl(7, "Ⲭⲉ", 3, greek=True), syl(8, "ⲣⲉ", 3, greek=True),
            syl(9, "ⲁ", 4), syl(10, "ⲗⲏ", 4),
        ],
        "lines": [
            {"index": 0, "verse_index": 0, "text": "ⲁⲗⲏ ⲁⲃⲣⲁⲁⲙ", "first_syllable": 0, "last_syllable": 4, "repeat_of": None},
            {"index": 1, "verse_index": 0, "text": "ⲛ̀ⲑⲟⲕ Ⲭⲉⲣⲉ", "first_syllable": 5, "last_syllable": 8, "repeat_of": None},
            {"index": 2, "verse_index": 0, "text": "ⲁⲗⲏ", "first_syllable": 9, "last_syllable": 10, "repeat_of": None},
        ],
    }
)

# Claude's literal answer: it corrects only word 1 (the name), with a red ⲛ in its first
# syllable and a gray final ⲙ; sounds are its own, not the table's.
ANSWER = {
    "corrections": [
        {
            "index": 1,
            "sounds": [["a"], ["b", "r", "a"], ["a"]],
            "silent": [{"syllable": 2, "position": 1, "letter": "ⲙ"}],
            "added": [{"syllable": 0, "position": 1, "letter": "ⲛ"}],
            "reason": "a name: ⲃ is b",
        }
    ]
}


def record(store, answer=ANSWER, text=TEXT):
    """Write the recording Recorder would have made, exactly as hymnstring/llm/client.py saves one."""
    recorder = Recorder(store, mode="replay")
    user = _request(words_of(text))
    key = recorder.key(PROMPT, user, SCHEMA)
    recording = {
        "key": key,
        "request": recorder._request(PROMPT, user, SCHEMA),
        "response": {"text": json.dumps(answer, ensure_ascii=False), "stop_reason": "end_turn", "model": "hand", "usage": {}},
    }
    store.mkdir(parents=True, exist_ok=True)
    (store / f"pronunciation-{key[:16]}.json").write_text(json.dumps(recording, ensure_ascii=False, indent=2), encoding="utf-8")
    return Recorder(store, mode="replay")


@pytest.fixture
def recorder(tmp_path):
    return record(tmp_path)


def test_the_result_is_valid_sounds_in_syllable_order(recorder):
    result = pronounce(TEXT, recorder)

    assert Sounds.model_validate(result.model_dump(mode="json")) == result
    assert [s.syllable_index for s in result.syllables] == list(range(11))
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
    assert all(not s.silent and not s.added for i, s in enumerate(result) if i not in (2, 4))


def test_hand_worked_literal(recorder):
    got = [(s.sounds, s.romanised) for s in pronounce(TEXT, recorder).syllables]

    assert got == [
        (("a",), "a"), (("l", "i"), "li"),  # word 0, rules 3, 15
        (("a",), "a"), (("b", "r", "a"), "bra"), (("a",), "a"),  # word 1, Claude's
        (("e", "n"), "en"), (("θ", "o", "k"), "thok"),  # word 2: jinkim, rule 16; ⲑ rule 10
        (("ʃ", "e"), "she"), (("r", "e"), "re"),  # word 3 Greek: ⲭ before ⲉ is ʃ, rule 11
        (("a",), "a"), (("l", "i"), "li"),  # word 4 repeats word 0
    ]


def test_a_repeated_word_gets_the_same_answer_each_time(recorder):
    result = pronounce(TEXT, recorder).syllables
    assert result[0:2] == tuple(
        s.model_copy(update={"syllable_index": i}) for i, s in enumerate(result[9:11])
    )


def test_a_greek_flag_keeps_two_otherwise_equal_words_apart():
    words = words_of(TEXT)

    assert len(words) == 4  # the repeat of word 0 is not a new entry
    assert words[3].greek == (True, True)


def test_old_bohairic_is_refused(recorder):
    old = PreparedText.model_validate({**TEXT.model_dump(mode="json"), "tradition": "old_bohairic"})
    with pytest.raises(PronounceError, match="old_bohairic"):
        pronounce(old, recorder)


def test_a_bad_answer_is_an_llm_error(tmp_path):
    bad = record(tmp_path, {"corrections": [{**ANSWER["corrections"][0], "index": 9}]})
    with pytest.raises(LLMError):
        pronounce(TEXT, bad)
