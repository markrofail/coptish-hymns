"""Claude's pronunciation exceptions, against a fake recorder that returns literal answers."""

import json
from pathlib import Path

import pytest

from hymnstring.contracts import HymnText
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.pronounce import INVENTORY, word_sounds
from hymnstring.pronounce.agent import PROMPT, SCHEMA, Correction, Word, exceptions, words_of
from hymnstring.text import prepare

JINKIM_MARK = "\u0300"


class Fake:
    """Stands in for Recorder: returns one literal answer and keeps the request."""

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def ask_json(self, name, system, user, schema):
        self.calls.append((name, system, user, schema))
        return self.answer


def word(index, syllables, greek=None):
    greek = greek or (False,) * len(syllables)
    return Word(index, syllables, greek, word_sounds(syllables, greek))


WORDS = (word(0, ("ⲁ", "ⲃⲣⲁ", "ⲁⲙ")), word(1, ("ⲡⲉⲛ", "ⲛⲟⲩϯ")))


def entry(syllable, position, letter):
    return {"syllable": syllable, "position": position, "letter": letter}


def answer(**fields):
    base = {"index": 0, "sounds": [["a"], ["b", "r", "a"], ["a", "m"]], "silent": [], "added": [], "reason": "a name"}
    return {"corrections": [{**base, **fields}]}


def run(*corrections_fields, words=WORDS):
    fake = Fake({"corrections": [c for fields in corrections_fields for c in answer(**fields)["corrections"]]})
    return exceptions(words, fake)


def test_a_clean_answer_applies():
    got = run(dict(silent=[entry(1, 0, "ⲃ")], added=[entry(2, 2, "ⲉ")]))
    assert got == (
        Correction(0, (("a",), ("b", "r", "a"), ("a", "m")), ((1, 0, "ⲃ"),), ((2, 2, "ⲉ"),), "a name"),
    )


def test_an_empty_answer_gives_no_corrections():
    assert exceptions(WORDS, Fake({"corrections": []})) == ()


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
    ],
)
def test_each_refused_shape_raises_naming_the_word(fields, problem):
    with pytest.raises(LLMError) as error:
        run(fields)
    assert problem in str(error.value)
    assert "ⲁⲃⲣⲁⲁⲙ" in str(error.value)


@pytest.mark.parametrize("index", [2, -1])
def test_an_unknown_index_is_named(index):
    with pytest.raises(LLMError, match=f"index {index}"):
        run(dict(index=index))


def test_a_duplicate_index_is_named():
    with pytest.raises(LLMError, match="index 0"):
        run(dict(), dict())


def test_a_silent_position_counts_combining_marks():
    marked = word(0, ("ⲉ̀ⲡ", "ⲙⲁ"))
    ok = run(dict(sounds=[["e", "p"], ["m", "a"]], silent=[entry(0, 1, "̀")]), words=(marked,))
    assert ok[0].silent == ((0, 1, "̀"),)


def test_an_added_position_may_be_the_end():
    got = run(dict(added=[entry(0, 1, "ⲉ"), entry(0, 0, "ⳁ")]))
    assert got[0].added == ((0, 1, "ⲉ"), (0, 0, "ⳁ"))
    run(dict(added=[entry(0, 1, "ϣ")]))  # U+03E3


def test_a_correction_equal_to_the_table_is_dropped():
    table = [list(s) for s in WORDS[0].sounds]
    assert run(dict(sounds=table)) == ()
    assert len(run(dict(sounds=table, silent=[entry(1, 0, "ⲃ")]))) == 1



def test_the_request_lists_every_word_in_order_with_table_sounds():
    fake = Fake({"corrections": []})
    exceptions(WORDS, fake)
    ((name, system, user, schema),) = fake.calls
    assert name == "pronunciation"
    assert schema == SCHEMA
    sent = json.loads(user)
    assert [w["index"] for w in sent] == [0, 1]
    assert sent[0] == {
        "index": 0,
        "syllables": ["ⲁ", "ⲃⲣⲁ", "ⲁⲙ"],
        "greek": [False, False, False],
        "sounds": [list(s) for s in WORDS[0].sounds],
    }
    assert user == json.dumps(sent, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def test_the_system_prompt_is_exactly_prompt_md():
    fake = Fake({"corrections": []})
    exceptions(WORDS, fake)
    text = (Path(__file__).parent.parent / "hymnstring" / "pronounce" / "prompt.md").read_text("utf-8")
    assert fake.calls[0][1] == text == PROMPT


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
    sound = SCHEMA["properties"]["corrections"]["items"]["properties"]["sounds"]["items"]["items"]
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
    from pronounce_helpers import FIFTY_LINES, RECORDED

    words = words_of(FIFTY_LINES)
    got = exceptions(words, Recorder(RECORDED, mode="replay"))

    emmanuel = ("ⲛ" + JINKIM_MARK, "Ⲉⲙ", "ⲙⲁ", "ⲛⲟⲩ", "ⲏⲗ")
    assert len(got) == 1
    assert words[got[0].index].syllables == emmanuel
    assert got[0].sounds == (("e", "n"), ("e", "m"), ("m", "a"), ("n", "u"), ("i", "l"))
    assert got[0].silent == () and got[0].added == ()
    assert got[0].reason
