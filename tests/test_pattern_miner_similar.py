"""Matching note ranges, on hand-written notes (levels and lengths) with no audio."""

import math

import numpy as np

from hymnstring.nodes.pattern_miner.notes import written_features
from hymnstring.nodes.pattern_miner.similar import (
    Match,
    agreement,
    compare_ranges,
    find_matches,
    occurrences,
)

P_TOL = 0.5
L_TOL = math.log2(1.5)
S = ([0, 1, 2, 1, -1, 0], [2, 1, 1, 2, 1, 4])
# nine notes; note 5 is a re-sung note 4
S9 = ([0, 1, 2, 1, -1, -1, 0, 2, 1], [2, 1, 1, 2, 2, 2, 1, 2, 1])
F1 = ([5, 3, 4], [8, 8, 8])
F2 = ([-3, -2, -4, -2], [8, 8, 8, 8])
F3 = ([6, 8, 6], [8, 8, 8])


def seq(*parts):
    """Features of the parts joined; also the start index of each part."""
    levels, lengths, starts = [], [], []
    for lv, ln in parts:
        starts.append(len(levels))
        levels += list(lv)
        lengths += list(ln)
    return written_features(levels, lengths), starts


def find(f, max_edits=1):
    return find_matches(f, P_TOL, L_TOL, 5, 8, max_edits)


def shifted(part, by):
    return ([x + by for x in part[0]], part[1])


def test_agreement_rules():
    f = written_features([0, 1, 1, 3], [1, 1, 2, 1])
    f.d[3] = np.nan
    strict, ok = agreement(f, P_TOL, L_TOL)
    assert strict.shape == ok.shape == (4, 4)
    assert ok[0, 1] and not ok[1, 2]
    assert strict[0, 3]  # NaN agrees
    assert not strict[1, 2] and ok[0, 3]
    assert (strict == strict.T).all()


def test_exact_repeat_is_one_match():
    f0, _ = seq(F1, F2, F3)
    assert find(f0) == []
    f, st = seq(F1, S, F2, S, F3)
    ms = find(f)
    assert len(ms) == 1
    m = ms[0]
    assert m.a == (st[1], st[1] + 6) and m.b == (st[3], st[3] + 6)
    assert m.edits == 0 and len(m.pairs) == 6
    assert m.pairs[0] == (st[1], st[3])


def test_first_interval_is_not_compared():
    lead_a = ([-2], [8])
    lead_b = ([3], [8])
    f, st = seq(lead_a, shifted(S, 0), F2, lead_b, shifted(S, 0))
    # the first copy is reached from 2 below its first note, the second from 1 above
    f, st = seq(([-2], [8]), S, F2, ([1], [8]), S)
    ms = find(f)
    assert len(ms) == 1
    assert ms[0].a[0] == st[1] and ms[0].b[0] == st[4] and len(ms[0].pairs) == 6


def test_shifted_copy_matches():
    f, st = seq(F1, S, F2, shifted(S, 1), F3)
    ms = find(f)
    assert len(ms) == 1 and ms[0].edits == 0
    assert ms[0].a == (st[1], st[1] + 6) and ms[0].b == (st[3], st[3] + 6)


def variants():
    lv, ln = S9
    dbl = (lv, ln[:4] + [ln[4] * 2] + ln[5:])
    split = (lv[:4] + [lv[4], lv[4]] + lv[5:], ln[:4] + [ln[4] / 2, ln[4] / 2] + ln[5:])
    merge = (lv[:5] + lv[6:], ln[:4] + [ln[4] + ln[5]] + ln[6:])
    lv_mv = lv[:4] + [x + 1 for x in lv[4:]]
    moved = (lv_mv, ln)
    return {"longer": dbl, "split": split, "merge": merge, "move": moved}


def test_one_edit_of_each_kind():
    f0, _ = seq(F1, F2, F3)
    assert find(f0) == []
    for name, copy in variants().items():
        f, st = seq(F1, S9, F2, copy, F3)
        ms = find(f)
        assert len(ms) == 1, name
        m = ms[0]
        assert m.a == (st[1], st[1] + 9), name
        assert m.b == (st[3], st[3] + len(copy[0])), name
        assert m.edits == 1, name


def test_an_edit_needs_eight_notes():
    lv, ln = S
    copy = (lv, ln[:3] + [ln[3] * 2] + ln[4:])
    f, _ = seq(F1, S, F2, copy, F3)
    assert find(f) == []


def test_two_edits_break_it():
    lv, ln = S9
    ln2 = list(ln)
    ln2[2] *= 2
    ln2[6] *= 2
    f, st = seq(F1, S9, F2, (lv, ln2), F3)
    for m in find(f, max_edits=1):
        assert not (m.a[0] <= st[1] and m.a[1] >= st[1] + 9 and m.b[0] <= st[3] and m.b[1] >= st[3] + 9)
    assert find(f, max_edits=1) == []
    assert len(find(f, max_edits=2)) == 1


def test_lookalikes_do_not_match():
    lv, ln = S9
    rev = list(lv)
    mv = np.diff(lv)
    mv[1::2] *= -1
    rev = [lv[0] + int(x) for x in np.concatenate([[0], np.cumsum(mv)])]
    f, _ = seq(F1, S9, F2, (rev, ln), F3)
    assert find(f) == []
    ln_alt = [x * (2 if k % 2 else 0.5) for k, x in enumerate(ln)]
    f, _ = seq(F1, S9, F2, (lv, ln_alt), F3)
    assert find(f) == []
    other = ([0, 1, 2, 1, 3, -2, 0, -1, 4], [2, 1, 1, 2, 2, 2, 1, 2, 1])
    other = (lv[:4] + [3, -2, 0, -1, 4], ln[:4] + [1, 4, 4, 1, 1])
    f, _ = seq(F1, S9, F2, other, F3)
    assert find(f) == []


def test_periodic_run_tiles_into_copies():
    f, st = seq(F1, S, S, S, F2)
    # the same three copies, rising one level per copy
    f, st = seq(F1, S, shifted(S, 1), shifted(S, 2), F2)
    ms = find(f)
    assert len(ms) == 1
    m = ms[0]
    s0 = st[1]
    assert m.a[0] == s0 and m.b[1] == s0 + 18 and m.b[0] - m.a[0] == 6
    assert occurrences(m) == ((s0, s0 + 6), (s0 + 6, s0 + 12), (s0 + 12, s0 + 18))


def test_occurrences_of_separate_copies():
    m = Match(a=(2, 8), b=(20, 26), pairs=(), edits=0)
    assert occurrences(m) == ((2, 8), (20, 26))


def test_recitation_is_not_a_pattern():
    f = written_features([0] * 12, [2] * 12)
    assert find(f) == []


def unpitched(f, k):
    """Features with note k unpitched, as Task 1 gives them: the interval into it and out of it are both NaN."""
    d = f.d.copy()
    d[k] = np.nan
    if k + 1 < len(d):
        d[k + 1] = np.nan
    return type(f)(d=d, l=f.l)


def test_unknown_pitch_agrees_but_needs_evidence():
    s7 = ([0, 1, 2, 1, -1, 0, 2], [2, 1, 1, 2, 1, 4, 2])
    # one unpitched note costs two intervals: a 6-note repeat is lost, a 7-note one is kept
    f, st = seq(F1, S, F2, S, F3)
    assert len(find(f)) == 1
    assert find(unpitched(f, st[3] + 3)) == []
    f, st = seq(F1, s7, F2, s7, F3)
    ms = find(unpitched(f, st[3] + 3))
    assert len(ms) == 1 and ms[0].edits == 0 and len(ms[0].pairs) == 7
    # a note with no pitch at all does not break the length comparison
    none = type(f)(d=np.full(len(f.d), np.nan), l=f.l)
    assert find(none) == []


def reference_matches(f, max_edits):
    """find_matches without the pruning: every chain of runs is built and tested."""
    from hymnstring.nodes.pattern_miner import similar as sim

    n = len(f.d)
    strict, ok = sim.agreement(f, P_TOL, L_TOL)
    runs = sim._runs(strict, 1, n - 1)
    best = {}
    for path in sim._paths(runs, max_edits):
        c = sim._chain(runs, ok, path)
        need = 8 if c.joins else 5
        if c.last[0] - c.first[0] + 1 < need or c.last[1] - c.first[1] + 1 < need or c.first[1] - c.first[0] < 5:
            continue
        ii, jj = sim._compared(runs, c)
        if not sim._evidence(f.d, ii, jj, P_TOL, 5):
            continue
        key = (c.first[0], c.last[0] + 1, c.first[1], c.last[1] + 1)
        score = (len(ii), -c.joins)
        if key not in best or score > best[key][0]:
            best[key] = (score, c)
    keys = sorted(best)
    out = []
    for k in keys:
        if any(o != k and o[0] <= k[0] and o[1] >= k[1] and o[2] <= k[2] and o[3] >= k[3] for o in keys):
            continue
        c = best[k][1]
        out.append(Match((k[0], k[1]), (k[2], k[3]), sim._pairs(runs, c), c.joins))
    return out


def test_pruned_matching_equals_unpruned():
    for seed in (3000, 3001, 3002, 3003):
        rng = np.random.default_rng(seed)
        n = 150
        levels = np.cumsum(rng.integers(-1, 2, n)).tolist()
        lengths = rng.choice([1, 2, 4], n).tolist()
        levels[90:100] = levels[10:20]  # plant a repeat
        lengths[90:100] = lengths[10:20]
        f = written_features(levels, lengths)
        if seed % 2:
            f.d[rng.random(n) < 0.3] = np.nan
        for edits in (0, 1, 2):
            assert find(f, edits) == reference_matches(f, edits), (seed, edits)


def test_compare_ranges_counts_unaligned_ends_as_edits():
    lv, ln = S9
    f, st = seq(S9, F2, ([4], [8]), S9, F3)
    a = (st[0], st[0] + 9)
    b = (st[2], st[3] + 9)
    m = compare_ranges(f, a, b, P_TOL, L_TOL, 5, 2)
    assert m is not None and m.edits == 1 and m.a == a and m.b == b
    assert m.pairs[-1] == (st[0] + 8, st[3] + 8)
    # three differences are too many for max_edits=2
    ln3 = list(ln)
    for k in (2, 4, 6):
        ln3[k] *= 2
    f, st = seq(S9, F2, (lv, ln3), F3)
    a, b = (st[0], st[0] + 9), (st[2], st[2] + 9)
    assert compare_ranges(f, a, b, P_TOL, L_TOL, 5, 2) is None
    f, st = seq(S9, F2, S9, F3)
    a, b = (st[0], st[0] + 9), (st[2], st[2] + 9)
    m = compare_ranges(f, a, b, P_TOL, L_TOL, 5, 2)
    assert m is not None and m.edits == 0 and len(m.pairs) == 9


def test_speed():
    import time

    rng = np.random.default_rng(3000)
    levels = np.cumsum(rng.integers(-1, 2, 1500)).tolist()
    lengths = rng.choice([1, 2, 4], 1500).tolist()
    f = written_features(levels, lengths)
    g = written_features(levels, lengths)
    g.d[rng.random(1500) < 0.3] = np.nan
    for x in (f, g):
        t = time.time()
        find(x)
        assert time.time() - t < 5
