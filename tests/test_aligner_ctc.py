"""The numpy CTC forced aligner: best path, and the errors it owes."""
import itertools

import numpy as np
import pytest

from hymnstring.nodes.lyric_aligner.ctc import AlignError, force_align


def _collapse(labels, blank=0):
    out = []
    prev = None
    for x in labels:
        if x != prev and x != blank:
            out.append(x)
        prev = x
    return out


def _log_softmax(x):
    x = x - x.max(axis=1, keepdims=True)
    return x - np.log(np.exp(x).sum(axis=1, keepdims=True))


def test_matches_brute_force():
    rng = np.random.default_rng(1234)
    for _ in range(200):
        v = int(rng.integers(2, 5))
        n = int(rng.integers(1, 4))
        targets = [int(x) for x in rng.integers(1, v, size=n)] if v > 1 else []
        need = n + sum(a == b for a, b in zip(targets, targets[1:]))
        t = int(rng.integers(need, 8))
        lp = _log_softmax(rng.normal(size=(t, v)))
        best = max(
            (
                sum(lp[i, s] for i, s in enumerate(seq))
                for seq in itertools.product(range(v), repeat=t)
                if _collapse(seq) == targets
            )
        )
        pos = force_align(lp, targets)
        assert len(pos) == t
        labels = [0 if p < 0 else targets[p] for p in pos]
        assert _collapse(labels) == targets
        assert sum(lp[i, s] for i, s in enumerate(labels)) == pytest.approx(best, abs=1e-9)
        seen = [int(p) for p in pos if p >= 0]
        assert sorted(set(seen)) == list(range(n))
        assert seen == sorted(seen)


def test_equal_neighbours_get_a_blank():
    lp = np.log(np.full((3, 3), 1 / 3))
    assert list(force_align(lp, [1, 1])) == [0, -1, 1]
    with pytest.raises(AlignError):
        force_align(lp[:2], [1, 1])


def test_too_short_message():
    lp = np.log(np.full((10, 4), 0.25))
    targets = [1, 2] * 6
    with pytest.raises(AlignError) as e:
        force_align(lp, targets)
    assert "12" in str(e.value) and "10" in str(e.value)


def test_rejects_bad_targets():
    lp = np.log(np.full((5, 4), 0.25))
    for bad in ([], [0], [1, 4], [-1]):
        with pytest.raises(AlignError):
            force_align(lp, bad)


def test_max_cells():
    lp = np.log(np.full((6, 3), 1 / 3))
    targets = [1, 2]  # S = 5, cells = 30
    force_align(lp, targets, max_cells=30)
    with pytest.raises(AlignError) as e:
        force_align(lp, targets, max_cells=29)
    assert "6" in str(e.value) and "5" in str(e.value)


def test_star_absorbs_edges():
    v, star = 29, 28
    lp = np.full((30, v), -10.0)
    lp[:, star] = 0.0
    lp = lp.astype(np.float32)
    lp[10, 1] = 5.0
    lp[11, 1] = 5.0
    lp[12, 2] = 5.0
    lp[13, 3] = 5.0
    lp[14, 3] = 5.0
    lp[10:15, star] = -10.0
    lp = lp - np.log(np.exp(lp).sum(axis=1, keepdims=True))
    pos = force_align(lp, [star, 1, 2, 3, star])
    assert all(p in (-1, 0) for p in pos[:10])
    letters = [i for i, p in enumerate(pos) if p in (1, 2, 3)]
    assert letters and min(letters) >= 10 and max(letters) <= 14
