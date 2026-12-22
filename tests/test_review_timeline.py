from hymnstring.contracts.audio import SyllableTime, SyllableTimes
from hymnstring.contracts.base import TimeSpan
from hymnstring.notation import parse_hymn
from hymnstring.review.timeline import Timeline, build_timeline

TWO_PHRASES = "p1 ltr: a:2 ^ b:2\np2 ltr: c:2 ^ d:2 ^ e:2"


def times(*spans, catch_all=()):
    return SyllableTimes(
        syllables=tuple(
            SyllableTime(start_s=s, end_s=e, syllable_index=i, confidence=0.9)
            for i, (s, e) in enumerate(spans)
        ),
        catch_all=tuple(TimeSpan(start_s=s, end_s=e) for s, e in catch_all),
    )


FIVE = times((1, 2), (2, 3), (4, 5), (5, 6), (6, 7.5))


def test_phrase_windows_start_at_their_first_syllable():
    line = build_timeline(parse_hymn(TWO_PHRASES), FIVE)

    assert [(p.phrase_id, p.start_s, p.end_s) for p in line.phrases] == [
        ("p1", 1, 4),
        ("p2", 4, 7.5),
    ]
    assert [(s.index, s.start_s, s.end_s) for s in line.syllables][2] == (2, 4, 5)
    assert line.warnings == ()


def test_a_phrase_without_syllables_has_no_window():
    hymn = parse_hymn("p1 ltr: a:2\np2 ltr: 2 ^ 2\np3 ltr: b:2")
    line = build_timeline(hymn, times((1, 2), (3, 4)))

    assert [(p.phrase_id, p.start_s, p.end_s) for p in line.phrases] == [
        ("p1", 1, 3),
        ("p3", 3, 4),
    ]


def test_extra_times_warn_and_are_dropped():
    line = build_timeline(parse_hymn("p1 ltr: a:2 ^ b:2"), times((1, 2), (2, 3), (3, 4)))

    assert [s.index for s in line.syllables] == [0, 1]
    (warning,) = line.warnings
    assert "3" in warning and "2" in warning


def test_missing_times_warn_and_leave_syllables_unlit():
    line = build_timeline(parse_hymn(TWO_PHRASES), times((1, 2), (2, 3)))

    assert [s.index for s in line.syllables] == [0, 1]
    assert [p.phrase_id for p in line.phrases] == ["p1"]
    assert line.phrases[0].end_s == 3
    (warning,) = line.warnings
    assert "5" in warning and "2" in warning


def test_catch_all_passes_through():
    line = build_timeline(parse_hymn(TWO_PHRASES), times(*[(1, 2)] * 0, catch_all=[(0, 1)]))
    assert [(w.start_s, w.end_s) for w in line.catch_all] == [(0, 1)]


def test_no_times_gives_an_empty_timeline():
    line = build_timeline(parse_hymn(TWO_PHRASES), None)

    assert line == Timeline(syllables=(), phrases=(), catch_all=(), warnings=())
    assert line.to_json() == {"syllables": [], "phrases": [], "catch_all": [], "warnings": []}


def test_to_json_is_plain_lists_and_numbers():
    data = build_timeline(parse_hymn(TWO_PHRASES), FIVE).to_json()

    assert data["phrases"][0] == {"phrase_id": "p1", "start_s": 1, "end_s": 4}
    assert data["syllables"][0] == {"index": 0, "start_s": 1, "end_s": 2}
    assert isinstance(data["syllables"], list)
