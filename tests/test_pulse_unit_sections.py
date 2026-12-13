import time

import numpy as np

from hymnstring.nodes.pulse_unit.sections import cut
from hymnstring.nodes.pulse_unit.unit import table

MIX = [1] * 6 + [2] * 6 + [3] * 3 + [4] * 3 + [1 / 3] * 3


def _verse(rng, unit, n=80, wobble=0.10):
    m = rng.choice(MIX, size=n)
    return m * unit * rng.uniform(1 - wobble, 1 + wobble, size=n)


def _run(d, candidates):
    d = np.asarray(d)
    assert (d > 0).all()
    starts = np.concatenate([[0.0], np.cumsum(d)[:-1]])
    return starts, cut(starts, table(d), candidates(starts) if callable(candidates) else candidates)


def test_two_verses_different_pace():
    rng = np.random.default_rng(1)
    d = np.concatenate([_verse(rng, 0.25), _verse(rng, 0.40)])
    starts, got = _run(d, lambda s: [s[80]])
    assert got == [80]


def test_two_verses_same_pace():
    rng = np.random.default_rng(2)
    d = np.concatenate([_verse(rng, 0.30), _verse(rng, 0.30)])
    assert _run(d, lambda s: [s[80]])[1] == []


def test_short_stanzas():
    rng = np.random.default_rng(3)
    d = np.concatenate([_verse(rng, 0.30, 20) for _ in range(6)])
    assert _run(d, lambda s: [s[i] for i in range(0, 120, 20)])[1] == []


def test_change_of_pace_inside_verse():
    rng = np.random.default_rng(4)
    d = np.concatenate([_verse(rng, 0.25), _verse(rng, 0.45)])
    got = _run(d, [])[1]
    assert len(got) == 1 and abs(got[0] - 80) <= 5


def test_steady_verse_no_cut():
    for seed in range(20):
        rng = np.random.default_rng(100 + seed)
        d = _verse(rng, 0.30, 200, 0.15)
        assert _run(d, [])[1] == [], seed


def test_too_few():
    rng = np.random.default_rng(5)
    d = np.concatenate([_verse(rng, 0.25, 20), _verse(rng, 0.45, 20)])
    assert _run(d, lambda s: [s[20]])[1] == []


def test_speed():
    rng = np.random.default_rng(6)
    d = np.concatenate([_verse(rng, u, 500) for u in (0.25, 0.4, 0.3, 0.5)])
    starts = np.concatenate([[0.0], np.cumsum(d)[:-1]])
    rows = table(d)
    cands = list(starts[::50][1:])
    t = time.perf_counter()
    got = cut(starts, rows, cands)
    assert time.perf_counter() - t < 5
    assert len(got) >= 3
