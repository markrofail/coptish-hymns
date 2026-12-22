"""The shared change-point helpers, and the pulse's sections unchanged by moving them there."""

from collections.abc import Sequence

import numpy as np
import pytest

from hymnstring.nodes.cuts import best_split, inner_cuts, prefix
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.sections import cut
from hymnstring.nodes.pulse_unit.unit import table

# A frozen copy of pulse_unit.sections as it was before the move (commit a956ef6), to compare against.


def _old_best(c, i, j):
    return float((c[j] - c[i]).max())


def _old_gain(c, i, k, j):
    return _old_best(c, i, k) + _old_best(c, k, j) - _old_best(c, i, j)


def _old_enforce_min(c, bounds, min_notes):
    while len(bounds) > 2:
        sizes = np.diff(bounds)
        s = int(np.argmin(sizes))
        if sizes[s] >= min_notes:
            break
        if s == 0:
            drop = 1
        elif s == len(sizes) - 1:
            drop = s
        else:
            drop = s if sizes[s - 1] <= sizes[s + 1] else s + 1
        del bounds[drop]
    return bounds


def _old_merge_same_pace(c, bounds, cut_gain):
    while len(bounds) > 2:
        gains = [_old_gain(c, bounds[m], bounds[m + 1], bounds[m + 2]) / (bounds[m + 2] - bounds[m])
                 for m in range(len(bounds) - 2)]
        m = int(np.argmin(gains))
        if gains[m] >= cut_gain:
            break
        del bounds[m + 1]
    return bounds


def _old_best_split(c, i, j, min_notes):
    if j - i < 2 * min_notes:
        return 0.0, 0
    ks = np.arange(i + min_notes, j - min_notes + 1)
    left = (c[ks] - c[i]).max(axis=1)
    right = (c[j][None, :] - c[ks]).max(axis=1)
    gains = (left + right - _old_best(c, i, j)) / (j - i)
    top = int(np.argmax(gains))
    return float(gains[top]), int(ks[top])


def _old_inner(c, i, j, min_notes, inner_gain, max_cuts):
    pieces = [(i, j)]
    cuts: list[int] = []
    while len(cuts) < max_cuts:
        found = [(*_old_best_split(c, a, b, min_notes), a, b) for a, b in pieces]
        gain, k, a, b = max(found)
        if gain < inner_gain or k == 0:
            break
        cuts.append(k)
        pieces.remove((a, b))
        pieces += [(a, k), (k, b)]
    return sorted(cuts)


def _old_cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float]) -> list[int]:
    min_notes = config.MIN_NOTES
    n = len(starts)
    if n < 2 * min_notes:
        return []
    c = np.vstack([np.zeros((1, rows.shape[1])), np.cumsum(rows, axis=0)])
    snapped = np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")
    inner_cuts_ = sorted({int(k) for k in snapped if 0 < k < n})
    bounds = [0, *inner_cuts_, n]
    bounds = _old_enforce_min(c, bounds, min_notes)
    bounds = _old_merge_same_pace(c, bounds, config.CUT_GAIN_PER_NOTE)
    out: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        out.append(a)
        out.extend(_old_inner(c, a, b, min_notes, config.INNER_GAIN_PER_NOTE, config.MAX_INNER_CUTS))
    return [k for k in out if k > 0]


MIX = [1] * 6 + [2] * 6 + [3] * 3 + [4] * 3 + [1 / 3] * 3


def _random_table(seed: int):
    """2 to 5 stretches of 20 to 120 durations at random units, with candidate cuts at most stretch
    starts and at a few random places."""
    rng = np.random.default_rng(seed)
    parts, firsts = [], []
    for _ in range(int(rng.integers(2, 6))):
        n = int(rng.integers(20, 121))
        firsts.append(sum(len(p) for p in parts))
        parts.append(rng.choice(MIX, size=n) * rng.uniform(0.15, 0.5) * rng.uniform(0.9, 1.1, size=n))
    d = np.concatenate(parts)
    starts = np.concatenate([[0.0], np.cumsum(d)[:-1]])
    picks = [k for k in firsts[1:] if rng.random() < 0.8] + list(rng.integers(1, len(d), size=2))
    return starts, table(d, config.SIG_CUT), [float(starts[k]) for k in picks]


@pytest.mark.parametrize("max_inner", [1, 2])
def test_pulse_sections_unchanged_by_the_move(monkeypatch, max_inner):
    monkeypatch.setattr(config, "MAX_INNER_CUTS", max_inner)
    # the copy predates INNER_MIN_NOTES (the pulse fix), when inner cuts needed only MIN_NOTES a side
    monkeypatch.setattr(config, "INNER_MIN_NOTES", config.MIN_NOTES)
    cut_any = 0
    for seed in range(20):
        starts, rows, candidates = _random_table(seed)
        got = cut(starts, rows, candidates)
        assert got == _old_cut(starts, rows, candidates), seed
        cut_any += bool(got)
    assert cut_any >= 10  # the comparison is not vacuous


def test_prefix_is_a_zero_row_then_cumulative_sums():
    rows = np.arange(6.0).reshape(3, 2)
    assert prefix(rows).tolist() == [[0, 0], [0, 1], [2, 4], [6, 9]]


def test_best_split_too_short_and_inner_cuts_off():
    c = prefix(np.zeros((9, 3)))
    assert best_split(c, 0, 9, 5) == (0.0, 0)
    assert inner_cuts(c, 0, 9, 1, 0.0, 0) == []
