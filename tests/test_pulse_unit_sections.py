import time

import numpy as np
import pytest

from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.sections import cut
from hymnstring.nodes.pulse_unit.unit import table

MIX = [1] * 6 + [2] * 6 + [3] * 3 + [4] * 3 + [1 / 3] * 3


def _verse(rng, unit, n=80, wobble=0.10):
    m = rng.choice(MIX, size=n)
    return m * unit * rng.uniform(1 - wobble, 1 + wobble, size=n)


def _run(d, candidates):
    """Cut as the node does, on the duration table at SIG_CUT."""
    d = np.asarray(d)
    assert (d > 0).all()
    starts = np.concatenate([[0.0], np.cumsum(d)[:-1]])
    return starts, cut(starts, table(d, config.SIG_CUT), candidates(starts) if callable(candidates) else candidates)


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
    rows = table(d, config.SIG_CUT)
    cands = list(starts[::50][1:])
    t = time.perf_counter()
    got = cut(starts, rows, cands)
    assert time.perf_counter() - t < 5
    assert len(got) >= 3


def test_merge_uses_gain_per_note():
    rng = np.random.default_rng(11)
    d = np.concatenate([_verse(rng, 0.30, 60), _verse(rng, 0.30, 30)])
    assert _run(d, lambda s: [s[60]])[1] == []


def test_inner_cut_at_real_pace_change():
    rng = np.random.default_rng(12)
    d = np.concatenate([_verse(rng, 0.2, 50, 0.05), _verse(rng, 0.4, 50, 0.05)])
    got = _run(d, [])[1]
    assert len(got) == 1 and abs(got[0] - 50) <= 3


def test_no_inner_cut_on_one_pace():
    rng = np.random.default_rng(13)
    assert _run(_verse(rng, 0.30, 150, 0.15), [])[1] == []


def test_at_most_one_inner_cut():
    rng = np.random.default_rng(14)
    d = np.concatenate([_verse(rng, u, 60, 0.05) for u in (0.2, 0.35, 0.6)])
    assert len(_run(d, [])[1]) + 1 <= 2


def test_more_inner_cuts_when_allowed(monkeypatch):
    monkeypatch.setattr(config, "MAX_INNER_CUTS", 2)
    rng = np.random.default_rng(14)
    d = np.concatenate([_verse(rng, u, 60, 0.05) for u in (0.2, 0.35, 0.6)])
    assert len(_run(d, [])[1]) == 2


def _case(name):
    from tests import pulse_unit_cases as cases

    return np.array(getattr(cases, name)) * cases.UNITS[name]


@pytest.mark.parametrize("name", ["TRIPLET_RUN", "HALVES_RUN"])
def test_no_inner_cut_at_a_run_of_fast_notes(name):
    """A run of 2/3 or 1/2 notes sits on the same comb as the rest: a change of length mix, not of pace. Only the
    length prior favours a cut there, over a piece of 22 to 25 notes."""
    assert _run(_case(name), [])[1] == []


@pytest.mark.parametrize("name", ["SHORT_SPLITS_LATE", "SHORT_SPLITS_EARLY"])
def test_no_inner_cut_from_a_few_spurious_short_notes(name):
    assert _run(_case(name), [])[1] == []


def test_an_inner_cut_leaves_inner_min_notes_on_each_side(monkeypatch):
    """A real change of pace 26 notes in: with INNER_MIN_NOTES (30) the cut can't come before note 30; with only
    MIN_NOTES a side, as before the pulse fix, it falls within 3 notes of the change."""
    for seed in range(5):
        rng = np.random.default_rng(15 + seed)
        d = np.concatenate([_verse(rng, 0.25, 26, 0.05), _verse(rng, 0.45, 80, 0.05)])
        got = _run(d, [])[1]
        assert all(config.INNER_MIN_NOTES <= k <= len(d) - config.INNER_MIN_NOTES for k in got), (seed, got)
        with monkeypatch.context() as m:
            m.setattr(config, "INNER_MIN_NOTES", config.MIN_NOTES)
            old = _run(d, [])[1]
        assert len(old) == 1 and abs(old[0] - 26) <= 3, (seed, old)
