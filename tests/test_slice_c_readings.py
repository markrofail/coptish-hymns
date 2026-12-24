"""Slice C stand-in readings (D9, D10): the reader file, its checks, and the converters to and from notation."""

import copy
import json
from fractions import Fraction

import pytest

from hymnstring.contracts import HymnText, Sounds
from hymnstring.contracts.text import LetterFlag, SyllableSound
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
from hymnstring.notation import FlatNote, FlatPause, flatten, parse_line, validate_phrase, write_line
from hymnstring.slice_c.standin.readings import (
    STAND_IN,
    ReadingError,
    chain_reading,
    events_to_notation,
    read_reading,
    syllable_tokens,
    tokens_of,
)
from hymnstring.text import prepare
from tests.slice_c_helpers import ROOT

TEXT = prepare(HymnText.model_validate_json((ROOT / "fixtures/slice_a/hymn_text.json").read_text(encoding="utf-8")))
ROMAN = "abcdefghijkl"


def _sounds() -> Sounds:
    """Syllable 1 (ⲗⲏ) has a silent first letter; syllable 2 (ⲗⲟⲩ) has an added ⲉ at its end."""
    rows = []
    for s, syllable in enumerate(TEXT.syllables):
        silent = (LetterFlag(position=0, letter="ⲗ"),) if s == 1 else ()
        added = (LetterFlag(position=len(syllable.text), letter="ⲉ"),) if s == 2 else ()
        rows.append(SyllableSound(syllable_index=s, sounds=(ROMAN[s],), romanised=ROMAN[s], silent=silent, added=added))
    return Sounds(tradition=TEXT.tradition, syllables=tuple(rows))


SOUNDS = _sounds()


def ly(s: int) -> str:
    return lyric_form(TEXT.syllables[s].text, SOUNDS.syllables[s]) + ":"


def good_phrase() -> dict:
    return {"phrase_id": "p1", "sure": True, "note": "", "groups": {"1": 1}, "events": [
        {"start_s": 1.0, "kind": "note", "syllable": 0, "level": 0, "length": 2},
        {"start_s": 1.6, "kind": "vibrato", "syllable": 1, "level": 1, "length": 2},
        {"start_s": 2.2, "kind": "pause", "length": 1},
        {"start_s": 2.5, "kind": "note", "syllable": 2, "level": 3, "length": 2, "abrupt": True},
        {"start_s": 3.1, "kind": "note", "level": 3, "length": 1},
        {"start_s": 3.4, "kind": "note", "level": 3, "length": 1, "abrupt": True},
        {"start_s": 3.7, "kind": "fast", "syllable": 3, "level": 2, "group": 1},
        {"start_s": 3.85, "kind": "fast", "syllable": 4, "level": 2, "group": 1}]}


def good_file(phrase: dict | None = None) -> dict:
    return {"reader": "A", "verses": [{"verse": 0, "half_note_s": 0.30, "step_cents": 150.0}],
            "phrases": [phrase or good_phrase()]}


def load(tmp_path, *files: dict):
    paths = []
    for n, data in enumerate(files):
        path = tmp_path / f"part{n}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        paths.append(path)
    return read_reading(paths, TEXT)


def test_stand_in_label():
    assert STAND_IN == "stand-in (Claude readers A, B and C), not a cantor"


def test_events_to_notation_round_trips_the_reading(tmp_path):
    reading = load(tmp_path, good_file()).phrases["p1"]
    assert (reading.half_note_s, reading.step_cents, reading.groups) == (0.30, 150.0, {1: 1})
    notation = events_to_notation(reading, TEXT, SOUNDS)
    assert notation == f"{ly(0)}2 ^ {ly(1)}~2 .1 !^2 {ly(2)}2 1 ! 1 v >1{{{ly(3)}* {ly(4)}*}}"
    phrase = parse_line(f"p1 ltr: {notation}")
    assert validate_phrase(phrase) == []
    assert write_line(phrase) == f"p1 ltr: {notation}"
    flat = flatten(phrase.items).events
    assert [type(e) for e in flat] == [FlatNote, FlatNote, FlatPause, FlatNote, FlatNote, FlatNote, FlatNote, FlatNote]
    expected = [(0, "note", 2, False), (1, "vibrato", 2, False), None, (3, "note", 2, True), (3, "note", 1, False),
                (3, "note", 1, True), (2, "fast", Fraction(1, 2), False), (2, "fast", Fraction(1, 2), False)]
    for event, want in zip(flat, expected):
        if want is None:
            assert isinstance(event, FlatPause) and event.length == 1
            continue
        level, kind, length, abrupt = want
        assert (event.level, event.kind, event.length) == (level, kind, length)
        assert (event.move is not None and event.move.abrupt) == abrupt
    assert [flat[i].level - flat[i - 1].level for i in (1, 3, 4, 5, 6, 7)] == [1, 2, 0, 0, -1, 0]
    assert [e.lyric is not None for e in flat if isinstance(e, FlatNote)] == [True, True, True, False, False, True, True]


def test_notation_writes_red_and_gray_letters_from_sounds(tmp_path):
    notation = events_to_notation(load(tmp_path, good_file()).phrases["p1"], TEXT, SOUNDS)
    assert "<-ⲗ>" in notation and "<+ⲉ>" in notation
    assert ly(1) in notation and ly(2) in notation
    assert "<-" in ly(1) and "<+" in ly(2)


def _mutated(change) -> dict:
    data = good_file()
    change(data["phrases"][0])
    return data


def _events(phrase) -> list:
    return phrase["events"]


def _skipped(p):
    p["events"][3]["syllable"] = 3
    p["events"][6]["syllable"] = 4
    del p["events"][7]


def _out_of_order(p):
    p["events"][1]["syllable"], p["events"][3]["syllable"] = 2, 1


def _pause_first(p):
    p["events"].insert(0, {"start_s": 0.5, "kind": "pause", "length": 1})


def _times(p):
    p["events"][3]["start_s"] = 2.2


def _no_group(p):
    del p["events"][6]["group"]


def _split_group(p):
    p["groups"] = {"1": 1, "2": 1}
    p["events"].insert(7, {"start_s": 3.8, "kind": "note", "level": 2, "length": 1})
    p["events"][8]["group"] = 1
    p["events"][8]["start_s"] = 3.9
    p["events"][6]["group"] = 1


def _zero_length(p):
    p["events"][0]["length"] = 0


def _unknown_phrase(p):
    p["phrase_id"] = "p9"


@pytest.mark.parametrize("change,phrase", [
    (_skipped, "p1"), (_out_of_order, "p1"), (_pause_first, "p1"), (_times, "p1"), (_no_group, "p1"),
    (_split_group, "p1"), (_zero_length, "p1"), (_unknown_phrase, "p9")])
def test_bad_readings_are_refused(tmp_path, change, phrase):
    with pytest.raises(ReadingError) as error:
        load(tmp_path, _mutated(change))
    assert phrase in str(error.value) and "part0.json" in str(error.value)


def test_bad_reading_names_the_event(tmp_path):
    with pytest.raises(ReadingError, match=r"phrase p1, event 3"):
        load(tmp_path, _mutated(_times))


def test_a_verse_with_no_unit_is_refused(tmp_path):
    data = good_file()
    data["verses"] = [{"verse": 5, "half_note_s": 0.3, "step_cents": 150.0}]
    with pytest.raises(ReadingError, match="p1.*verse 0"):
        load(tmp_path, data)


def test_a_phrase_in_two_parts_is_refused(tmp_path):
    with pytest.raises(ReadingError, match="p1"):
        load(tmp_path, good_file(), good_file())


def test_other_bad_fields_are_refused(tmp_path):
    for change in (lambda p: p["events"][0].update(level=None), lambda p: p["events"][2].update(level=1),
                   lambda p: p["events"][6].update(length=1), lambda p: p["groups"].update({"1": 0}),
                   lambda p: p["events"][0].update(level=1.5)):
        with pytest.raises(ReadingError, match="p1"):
            load(tmp_path, _mutated(change))
    data = good_file()
    data["reader"] = ""
    with pytest.raises(ReadingError):
        load(tmp_path, data)
    data = good_file()
    data["verses"][0]["step_cents"] = 0
    with pytest.raises(ReadingError, match="p1"):
        load(tmp_path, data)


def test_two_parts_merge(tmp_path):
    second = copy.deepcopy(good_phrase())
    second["phrase_id"] = "p2"
    for event in second["events"]:
        if event.get("syllable") is not None:
            event["syllable"] += 5
    second["events"] = [e for e in second["events"] if e.get("syllable") is None or e["syllable"] <= 9]
    second["events"] = second["events"][:6] + [
        {"start_s": 3.7, "kind": "fast", "syllable": 8, "level": 2, "group": 1},
        {"start_s": 3.85, "kind": "fast", "syllable": 9, "level": 2, "group": 1}]
    second["events"] += [{"start_s": 4.0, "kind": "note", "syllable": 10, "level": 2, "length": 2},
                         {"start_s": 4.5, "kind": "note", "syllable": 11, "level": 1, "length": 2}]
    both = load(tmp_path, good_file(), good_file(second))
    assert set(both.phrases) == {"p1", "p2"} and both.reader == "A"


CHAINS = [
    f"#1[{ly(0)}2 ^ 1 v 1] ^ {ly(1)}2 .2 v {ly(2)}2",
    f"^ {ly(0)}2 (1 ^ 1)x3^ v {ly(1)}2",
    f"{ly(0)}2 ^ >2{{{ly(1)}* ^ {ly(2)}* v *}} {ly(3)}2",
    f"{ly(0)}2 ! {ly(1)}2 !v2 {ly(2)}~2 .1 .1 {ly(3)}2",
    f"{ly(0)}2 >1{{{ly(1)}* ^ *}} >1{{* v *}} {ly(2)}2",
    f"2 ^ {ly(0)}2 1 {ly(1)}2",
]


@pytest.mark.parametrize("notation", CHAINS)
def test_chain_reading_keeps_tokens(notation):
    reading = chain_reading(notation, "p1", TEXT)
    assert reading.half_note_s is None and reading.step_cents is None
    assert all(e.start_s is None for e in reading.events)
    again = events_to_notation(reading, TEXT, SOUNDS)
    assert tokens_of(again) == tokens_of(notation)
    assert write_line(parse_line(f"p1 ltr: {again}")) == f"p1 ltr: {again}"


@pytest.mark.parametrize("notation", CHAINS)
def test_syllable_tokens_split_the_phrase_tokens(notation):
    split = syllable_tokens(notation, 0)
    assert tuple(t for _, tokens in split for t in tokens) == tokens_of(notation)
    assert [s for s, _ in split] == sorted({s for s, _ in split})


def test_syllable_tokens_ownership():
    n = two = Fraction(2)
    split = dict(syllable_tokens(f"{ly(0)}2 ^ {ly(1)}2 .2 v {ly(2)}2", 5))
    assert split == {5: (("note", n),), 6: (("move", False, 1), ("note", two), ("pause", two)),
                     7: (("move", False, -1), ("note", two))}
    # a leading note with no lyric belongs to the first syllable, like the lyric after it
    assert syllable_tokens(f"2 ^ {ly(0)}2", 3) == ((3, (("note", two), ("move", False, 1), ("note", two))),)
    # a re-sung note after a lyric stays with that syllable
    assert [s for s, _ in syllable_tokens(f"{ly(0)}2 ^ 1", 0)] == [0]


@pytest.mark.parametrize("change, where", [
    (lambda d: d["phrases"][0]["events"].__setitem__(2, 5), "event 2"),
    (lambda d: d["phrases"].__setitem__(0, "p1"), "phrase"),
    (lambda d: d["phrases"][0].__setitem__("groups", [1]), "groups"),
    (lambda d: d.__setitem__("verses", [3]), "verses"),
])
def test_a_wrong_kind_of_entry_is_a_reading_error_not_a_crash(tmp_path, change, where):
    data = good_file()
    change(data)
    with pytest.raises(ReadingError, match=where) as caught:
        load(tmp_path, data)
    assert "part0.json" in str(caught.value)
