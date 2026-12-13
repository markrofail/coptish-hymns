import itertools
import random

import pytest

from hymnstring.contracts.audio import NoteStart, NoteStarts
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets.evaluate import (
    MatchScore,
    inside,
    match_pairs,
    recall_by_cause,
    score_breaths,
    score_notes,
)


def _brute(truth, got, tol):
    best = 0
    for k in range(min(len(truth), len(got)) + 1):
        for ti in itertools.combinations(range(len(truth)), k):
            for gi in itertools.permutations(range(len(got)), k):
                if all(abs(truth[a] - got[b]) <= tol + 1e-9 for a, b in zip(ti, gi)):
                    best = max(best, k)
    return best


def test_match_is_maximum():
    rng = random.Random(0)
    for _ in range(300):
        truth = sorted(rng.randrange(0, 41) / 100 for _ in range(rng.randint(0, 6)))
        got = sorted(rng.randrange(0, 41) / 100 for _ in range(rng.randint(0, 6)))
        pairs = match_pairs(truth, got)
        assert len(pairs) == _brute(truth, got, 0.05)
        assert len({t for t, _ in pairs}) == len(pairs) == len({g for _, g in pairs})
        assert all(abs(truth[t] - got[g]) <= 0.05 + 1e-9 for t, g in pairs)


def test_tolerance_is_inclusive():
    assert match_pairs([1.0], [1.05]) == [(0, 0)]
    assert match_pairs([1.0], [1.0501]) == []


def test_unsorted_raises():
    with pytest.raises(ValueError):
        match_pairs([2.0, 1.0], [1.0])
    with pytest.raises(ValueError):
        match_pairs([1.0], [2.0, 1.0])


def test_scores():
    s = MatchScore(4, 5, 3)
    assert s.precision == pytest.approx(0.6)
    assert s.recall == pytest.approx(0.75)
    assert s.f1 == pytest.approx(2 / 3)
    assert MatchScore(3, 0, 0).f1 == 0.0
    assert MatchScore(4, 5, 3) + MatchScore(1, 2, 1) == MatchScore(5, 7, 4)


def _notes(*items):
    return NoteStarts(
        notes=tuple(NoteStart(start_s=t, syllable_index=i, cause=c, confidence=1.0)
                    for i, (t, c) in enumerate(items)),
        breaths=(),
    )


def test_score_notes_inside_only():
    truth = _notes((0.0, "syllable_start"), (1.0, "pitch_change"))
    got = _notes((0.0, "syllable_start"), (1.01, "pitch_change"), (2.0, "resung"))
    assert inside(got) == [1.01, 2.0]
    assert score_notes(truth, got) == MatchScore(1, 2, 1)
    assert score_notes(truth, got, inside_only=False) == MatchScore(2, 3, 2)


def test_recall_by_cause():
    truth = _notes((0.0, "syllable_start"), (1.0, "pitch_change"), (2.0, "resung"),
                   (3.0, "pitch_change"))
    got = _notes((1.02, "pitch_change"), (2.5, "resung"), (3.0, "pitch_change"))
    assert recall_by_cause(truth, got) == {"pitch_change": (2, 2), "resung": (0, 1)}


def _spans(*pairs):
    return [TimeSpan(start_s=a, end_s=b) for a, b in pairs]


def test_score_breaths():
    truth = _spans((1.0, 1.8), (2.0, 2.8))
    assert score_breaths(truth, _spans((1.2, 2.0), (2.1, 2.9))) == MatchScore(2, 2, 2)
    assert score_breaths(truth, _spans((1.6, 2.4), (2.6, 3.4))).matched == 0
    assert score_breaths(_spans((1.0, 1.5)), _spans((1.0, 1.5), (1.05, 1.5))).matched == 1
