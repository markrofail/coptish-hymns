"""Text prep against 50 real lines, each word split before any code existed by a subagent reading tasbeha.org's
transliteration of how it is sung. RULES.md was drafted from the same transliterations, so this checks the code
against the rules and the rules against tasbeha.org, not against the cantor."""

import json
from itertools import groupby
from pathlib import Path

import pytest

from hymnstring.contracts import HymnText
from hymnstring.text import prepare

LINES = json.loads((Path(__file__).parent.parent / "fixtures" / "text_prep" / "hand_counts.json").read_text("utf-8"))["lines"]
IDS = [f"{n}-{entry['hymn']}" for n, entry in enumerate(LINES, 1)]


def prepared(entry):
    return prepare(HymnText(text=entry["line"], tradition="greco_bohairic"))


def by_word(result):
    return [list(group) for _, group in groupby(result.syllables, key=lambda s: s.word_index)]


@pytest.mark.parametrize("entry", LINES, ids=IDS)
def test_the_syllable_count_matches_the_hand_count(entry):
    assert len(prepared(entry).syllables) == entry["syllable_count"]


@pytest.mark.parametrize("entry", LINES, ids=IDS)
def test_each_word_splits_as_it_was_split_by_hand(entry):
    words = by_word(prepared(entry))
    assert [[s.text for s in word] for word in words] == [w["syllables"] for w in entry["words"]]


@pytest.mark.parametrize("entry", LINES, ids=IDS)
def test_the_greek_syllables_are_those_marked_by_hand(entry):
    words = by_word(prepared(entry))
    got = [[s.is_greek for s in word] for word in words]
    want = [
        [w["greek_from"] is not None and i >= w["greek_from"] for i in range(len(w["syllables"]))]
        for w in entry["words"]
    ]
    assert got == want


def test_the_fixture_still_holds_50_lines_and_584_syllables():
    assert len(LINES) == 50
    assert sum(entry["syllable_count"] for entry in LINES) == 584
    assert sum(len(w["syllables"]) for entry in LINES for w in entry["words"]) == 584
