"""Claude's pronunciation exceptions, against a fake recorder that returns literal answers."""

import hashlib
import json
import time
from pathlib import Path

import pytest

from hymnstring.contracts import HymnText
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.pronounce import INVENTORY, word_sounds
from pronounce_helpers import FIFTY_LINES, JINKIM, RECORDED
from hymnstring.pronounce.agent import PROMPT, SCHEMA, Correction, Word, _request, exceptions, words_of
from hymnstring.text import prepare


class Fake:
    """Stands in for Recorder: answers per user message and keeps every call."""

    def __init__(self, answers=None, slow=None, fail=None):
        self.answers = answers or {}
        self.slow = slow  # a user message to answer late
        self.fail = fail  # a user message whose request raises
        self.calls = []

    def ask_json(self, name, system, user, schema, check=None):
        if user == self.slow:
            time.sleep(0.2)
        self.calls.append((name, system, user, schema))  # in order of finishing
        if user == self.fail:
            raise LLMError("boom")
        got = self.answers.get(user, {"corrections": []})
        if check:
            check(got)
        return got


def word(index, syllables, greek=None):
    greek = greek or (False,) * len(syllables)
    return Word(index, syllables, greek, word_sounds(syllables, greek))


WORDS = (word(0, ("ⲁ", "ⲃⲣⲁ", "ⲁⲙ")), word(1, ("ⲡⲉⲛ", "ⲛⲟⲩϯ")))


def entry(syllable, position, letter):
    return {"syllable": syllable, "position": position, "letter": letter}


def answer(**fields):
    base = {"sounds": [["a"], ["b", "r", "a"], ["a", "m"]], "silent": [], "added": [], "reason": "a name"}
    return {"corrections": [{**base, **fields}]}


def run(fields, words=WORDS, which=0):
    """Answer the one word `which` with a correction built from `fields`; the others get none."""
    fake = Fake({_request(words[which]): answer(**fields)})
    return exceptions(words, fake)


def test_a_clean_answer_applies():
    got = run(dict(silent=[entry(1, 0, "ⲃ")], added=[entry(2, 2, "ⲉ")]))
    assert got == (
        Correction(0, (("a",), ("b", "r", "a"), ("a", "m")), ((1, 0, "ⲃ"),), ((2, 2, "ⲉ"),), "a name"),
    )


def test_an_empty_answer_gives_no_corrections():
    assert exceptions(WORDS, Fake()) == ()


@pytest.mark.parametrize(
    "fields, problem",
    [
        (dict(sounds=[["a"], ["b"]]), "syllable"),
        (dict(sounds=[["a"], ["q"], ["a"]]), "'q'"),
        (dict(silent=[entry(1, 4, "ⲁ")]), "position"),
        (dict(silent=[entry(1, 0, "ⲁ")]), "letter"),
        (dict(silent=[entry(3, 0, "ⲃ")]), "syllable"),
        (dict(added=[entry(1, 4, "ⲁ")]), "position"),
        (dict(added=[entry(1, 0, "a")]), "letter"),
        (dict(added=[entry(1, 0, "ⲁⲃ")]), "letter"),
        (dict(added=[entry(7, 0, "ⲁ")]), "syllable"),
        (dict(reason=""), "reason"),
        (dict(reason="  "), "reason"),
        (dict(sounds=[["a"], [], ["a", "m"]]), "syllable 1 has no sounds"),
        (dict(silent=[entry(1, 0, "\u0300")]), "letter"),
        (dict(added=[entry(1, 0, ".")]), "letter"),
        (dict(added=[entry(1, 0, "\u0300")]), "letter"),
    ],
)
def test_each_refused_shape_raises_naming_the_word(fields, problem):
    with pytest.raises(LLMError) as error:
        run(fields)
    assert problem in str(error.value)
    assert "ⲁⲃⲣⲁⲁⲙ" in str(error.value)


def test_two_corrections_for_one_word_raise_naming_the_word():
    both = {"corrections": answer()["corrections"] * 2}
    with pytest.raises(LLMError) as error:
        exceptions(WORDS, Fake({_request(WORDS[0]): both}))
    assert "ⲁⲃⲣⲁⲁⲙ" in str(error.value)
    assert "2 corrections" in str(error.value)


def test_a_silent_position_counts_combining_marks():
    marked = word(0, ("ⲉ̀ⲡ", "ⲙⲁ"))
    ok = run(dict(sounds=[["e", "p"], ["m", "a"]], silent=[entry(0, 2, "ⲡ")]), words=(marked,))
    assert ok[0].silent == ((0, 2, "ⲡ"),)
    with pytest.raises(LLMError, match="letter"):  # a mark is not a letter, though it has a position
        run(dict(sounds=[["e", "p"], ["m", "a"]], silent=[entry(0, 1, "\u0300")]), words=(marked,))


def test_an_added_position_may_be_the_end():
    got = run(dict(added=[entry(0, 1, "ⲉ"), entry(0, 0, "ⳁ")]))
    assert got[0].added == ((0, 1, "ⲉ"), (0, 0, "ⳁ"))
    run(dict(added=[entry(0, 1, "ϣ")]))  # U+03E3


def test_a_correction_equal_to_the_table_is_dropped():
    table = [list(s) for s in WORDS[0].sounds]
    assert run(dict(sounds=table)) == ()
    assert len(run(dict(sounds=table, silent=[entry(1, 0, "ⲃ")]))) == 1


def test_the_correction_carries_the_words_index():
    (got,) = run(dict(sounds=[["e", "n"], ["n", "o", "u", "t", "i"]], reason="x"), which=1)
    assert got.index == 1



def test_one_request_per_word_with_table_sounds_and_no_index():
    fake = Fake()
    exceptions(WORDS, fake)
    assert {call[0] for call in fake.calls} == {"pronunciation"}
    assert all(call[3] == SCHEMA for call in fake.calls)
    assert len(fake.calls) == 2
    users = {call[2] for call in fake.calls}
    assert '{"greek":[false,false,false],"sounds":[["a"],["v","r","a"],["a","m"]],"syllables":["ⲁ","ⲃⲣⲁ","ⲁⲙ"]}' in users
    assert users == {
        json.dumps(
            {"syllables": list(w.syllables), "greek": list(w.greek), "sounds": [list(x) for x in w.sounds]},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        for w in WORDS
    }
    assert all("index" not in json.loads(u) for u in users)


def test_the_same_word_in_two_texts_gives_the_identical_request():
    one = words_of(text_with("ⲡⲓ ⲡⲉⲛⲛⲟⲩϯ"))
    other = words_of(text_with("ⲁⲗⲏ", "ⲁⲗⲏ ⲡⲓ ⲡⲓ ⲡⲉⲛⲛⲟⲩϯ"))
    shared = ("ⲡⲉⲛ", "ⲛⲟⲩ", "ϯ")
    mine = next(w for w in one if w.syllables == shared)
    yours = next(w for w in other if w.syllables == shared)
    assert mine.index != yours.index
    assert _request(mine) == _request(yours)
    fakes = (Fake(), Fake())
    exceptions(one, fakes[0])
    exceptions(other, fakes[1])
    assert sorted(c[2] for c in fakes[0].calls) == sorted(_request(w) for w in one)
    assert sorted(c[2] for c in fakes[1].calls) == sorted(_request(w) for w in other)
    assert [c[2] for c in fakes[0].calls].count(_request(mine)) == 1
    assert [c[2] for c in fakes[1].calls].count(_request(yours)) == 1


def test_results_come_back_in_word_order_though_the_first_word_answers_last():
    fix = lambda w, reason: {"corrections": [{**answer()["corrections"][0], "sounds": [list(s) for s in w.sounds], "silent": [entry(0, 0, w.syllables[0][0])], "reason": reason}]}
    fake = Fake(
        {_request(WORDS[0]): fix(WORDS[0], "first"), _request(WORDS[1]): fix(WORDS[1], "second")},
        slow=_request(WORDS[0]),
    )
    got = exceptions(WORDS, fake)
    assert [(c.index, c.reason) for c in got] == [(0, "first"), (1, "second")]
    assert fake.calls[0][2] == _request(WORDS[1])  # the second word's request finished first


def test_an_error_from_one_words_request_propagates():
    with pytest.raises(LLMError, match="boom"):
        exceptions(WORDS, Fake(fail=_request(WORDS[1])))


def test_the_system_prompt_is_exactly_prompt_md():
    fake = Fake()
    exceptions(WORDS, fake)
    assert {c[1] for c in fake.calls} == {PROMPT}
    text = (Path(__file__).parent.parent / "hymnstring" / "pronounce" / "prompt.md").read_text("utf-8")
    assert text == PROMPT


def test_the_prompt_carries_rules_1_to_18_and_the_key_instructions():
    for part in ("Greco-Bohairic", "Coptic Orthodox Church", "1. Sounds are IPA", "18. The romanised form", "confident"):
        assert part in PROMPT
    assert "19." not in PROMPT and "20." not in PROMPT
    assert "not a red letter" in PROMPT


def test_the_schema_stays_inside_structured_outputs():
    def check(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False
                assert sorted(node["required"]) == sorted(node["properties"])
            for value in node.values():
                check(value)
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(SCHEMA)
    item = SCHEMA["properties"]["corrections"]["items"]
    assert "index" not in item["properties"]
    sound = item["properties"]["sounds"]["items"]["items"]
    assert set(sound["enum"]) == INVENTORY


def text_with(*lines):
    return prepare(HymnText(text="\n".join(lines), tradition="greco_bohairic"))


def test_words_of_gives_each_distinct_word_once_in_order():
    words = words_of(text_with("ⲡⲉⲛⲛⲟⲩϯ ⲡⲓ ⲡⲉⲛⲛⲟⲩϯ", "ⲡⲓ Ⲡⲓ"))
    assert [w.index for w in words] == [0, 1, 2]
    assert [w.syllables for w in words] == [("ⲡⲉⲛ", "ⲛⲟⲩ", "ϯ"), ("ⲡⲓ",), ("Ⲡⲓ",)]
    assert words[0].sounds == word_sounds(("ⲡⲉⲛ", "ⲛⲟⲩ", "ϯ"), (False,) * 3)


def test_the_same_letters_with_a_different_greek_flag_are_different_words():
    a = Word(0, ("ⲁⲙ",), (False,), (("a", "m"),))
    assert a != Word(0, ("ⲁⲙ",), (True,), (("a", "m"),))


def test_a_miss_in_replay_names_the_file(tmp_path):
    with pytest.raises(ReplayMiss, match="pronunciation-"):
        exceptions(WORDS, Recorder(tmp_path, mode="replay"))


def test_the_recorded_answer_replays():
    words = words_of(FIFTY_LINES)
    got = exceptions(words, Recorder(RECORDED, mode="replay"))

    emmanuel = ("ⲛ" + JINKIM, "Ⲉⲙ", "ⲙⲁ", "ⲛⲟⲩ", "ⲏⲗ")
    assert len(got) == 1
    assert words[got[0].index].syllables == emmanuel
    assert got[0].sounds == (("e", "n"), ("e", "m"), ("m", "a"), ("n", "u"), ("i", "l"))
    assert got[0].silent == () and got[0].added == ()
    assert got[0].reason


CASED = (word(0, ("Ⲭⲉ", "ⲣⲉ"), (True, True)), word(1, ("ⲭⲉ", "ⲣⲉ"), (True, True)))


def test_a_word_and_its_capitalised_form_send_the_identical_lowercase_request():
    upper, lower = CASED
    assert _request(upper) == _request(lower)
    assert "Ⲭ" not in _request(upper) and '"ⲭⲉ"' in _request(upper)
    assert '"greek":[true,true]' in _request(upper)
    fake = Fake()
    exceptions(CASED, fake)
    assert [c[2] for c in fake.calls] == [_request(lower)]  # asked once


def test_the_lowercase_request_keeps_the_jinkim_and_leaves_lowercase_words_unchanged():
    marked = word(0, ("Ⲛ" + JINKIM, "ⲑⲟⲕ"))
    assert json.loads(_request(marked))["syllables"] == ["ⲛ" + JINKIM, "ⲑⲟⲕ"]
    assert json.loads(_request(WORDS[0]))["syllables"] == list(WORDS[0].syllables)


def test_a_correction_for_a_capitalised_word_applies_to_both_case_variants():
    upper, lower = CASED
    fields = dict(sounds=[["ʃ", "e"], ["r", "e"]], silent=[entry(0, 0, "ⲭ")], added=[])
    fake = Fake({_request(upper): answer(**fields)})
    got = exceptions(CASED, fake)
    assert [(c.index, c.sounds) for c in got] == [(0, (("ʃ", "e"), ("r", "e"))), (1, (("ʃ", "e"), ("r", "e")))]
    # each carries the letter as written in its own word
    assert got[0].silent == ((0, 0, "Ⲭ"),)
    assert got[1].silent == ((0, 0, "ⲭ"),)


def test_a_silent_letter_given_in_lowercase_for_a_capital_is_accepted_and_the_flag_keeps_the_capital():
    (got,) = run(dict(sounds=[["e"], ["r", "e"]], silent=[entry(0, 0, "ⲉ")]), words=(word(0, ("Ⲉ", "ⲣⲉ")),))
    assert got.silent == ((0, 0, "Ⲉ"),)
    (got,) = run(dict(sounds=[["e"], ["r", "e"]], silent=[entry(0, 0, "Ⲉ")]), words=(word(0, ("ⲉ", "ⲣⲉ")),))
    assert got.silent == ((0, 0, "ⲉ"),)
    with pytest.raises(LLMError, match="letter"):
        run(dict(sounds=[["e"], ["r", "e"]], silent=[entry(0, 0, "ⲣ")]), words=(word(0, ("Ⲉ", "ⲣⲉ")),))


def test_words_of_still_keeps_case_variants_apart():
    words = words_of(text_with("Ⲭⲉⲣⲉ ⲭⲉⲣⲉ"))
    assert [w.syllables for w in words] == [("Ⲭⲉ", "ⲣⲉ"), ("ⲭⲉ", "ⲣⲉ")]
    assert [w.index for w in words] == [0, 1]


class Mute:
    """A recorder that raises a given error for every request."""

    def __init__(self, error):
        self.error = error

    def ask_json(self, name, system, user, schema, check=None):
        raise self.error


@pytest.mark.parametrize(
    "error", [LLMError("the call ended with stop_reason refusal"), LLMError("the answer is not valid JSON"), ReplayMiss("no recording x in /store")]
)
def test_every_error_for_a_word_names_the_word_and_keeps_its_type(error):
    with pytest.raises(type(error)) as caught:
        exceptions(WORDS[:1], Mute(error))
    assert "ⲁⲃⲣⲁⲁⲙ" in str(caught.value)
    assert str(error) in str(caught.value)


def test_the_first_error_in_word_order_is_raised_after_every_request_finishes():
    class Both(Fake):
        def ask_json(self, name, system, user, schema, check=None):
            if user == _request(WORDS[0]):
                time.sleep(0.2)
                raise LLMError("late")
            return super().ask_json(name, system, user, schema, check)

    fake = Both(fail=_request(WORDS[1]))
    with pytest.raises(LLMError, match="late") as caught:
        exceptions(WORDS, fake)
    assert "ⲁⲃⲣⲁⲁⲙ" in str(caught.value)
    assert [c[2] for c in fake.calls] == [_request(WORDS[1])]  # the other request had finished first


def test_a_replay_miss_names_the_word_and_the_store(tmp_path):
    with pytest.raises(ReplayMiss) as caught:
        exceptions(WORDS[:1], Recorder(tmp_path, mode="replay"))
    assert "ⲁⲃⲣⲁⲁⲙ" in str(caught.value) and str(tmp_path) in str(caught.value)
