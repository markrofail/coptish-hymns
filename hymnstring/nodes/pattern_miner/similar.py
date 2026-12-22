"""Matching note ranges: which stretches of notes repeat, exactly or with one or two edits.

Notes agree when their lengths (log2 half notes) are close and the intervals into them (in yardsticks) are
close. A repeat is a run of agreeing pairs along one diagonal of the note-by-note table; runs are joined across
one mismatched pair, a merge or a split. Pitch is never compared as an absolute value."""

from dataclasses import dataclass

import numpy as np

from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import Features

# (da, db) from the last pair of one run to the first pair of the next: one mismatched pair, a merge, a split
_JOINS = ((2, 2), (3, 2), (2, 3))


@dataclass(frozen=True)
class Match:
    """Two note ranges [start, end) with a[0] < b[0], their aligned agreeing pairs in order, and the edit count."""

    a: tuple[int, int]
    b: tuple[int, int]
    pairs: tuple[tuple[int, int], ...]
    edits: int


def _agree(di, li, dj, lj, pitch_tol, length_tol):
    length_ok = np.abs(li[:, None] - lj[None, :]) <= length_tol
    pitch = (np.abs(di[:, None] - dj[None, :]) <= pitch_tol) | np.isnan(di)[:, None] | np.isnan(dj)[None, :]
    return length_ok & pitch, length_ok


def agreement(f: Features, pitch_tol: float, length_tol: float) -> tuple[np.ndarray, np.ndarray]:
    """(strict, length_ok), both N x N. Unknown pitch (NaN) agrees on pitch; length is always compared (D10)."""
    return _agree(f.d, f.l, f.d, f.l, pitch_tol, length_tol)


@dataclass(frozen=True)
class _Runs:
    i: list[int]
    j: list[int]
    n: list[int]
    start: dict[tuple[int, int], int]


def _runs(strict: np.ndarray, k_min: int, k_max: int, index: bool = True) -> _Runs:
    """Maximal stretches of strict pairs along each diagonal j - i = k, k_min <= k <= k_max."""
    ri, rj, rn = [], [], []
    for k in range(k_min, k_max + 1):
        s = np.diagonal(strict, k)
        if not len(s) or not s.any():
            continue
        e = np.diff(np.concatenate(([0], s.view(np.int8), [0])))
        st = np.flatnonzero(e == 1)
        en = np.flatnonzero(e == -1)
        r0, c0 = max(0, -k), max(0, k)
        ri += (st + r0).tolist()
        rj += (st + c0).tolist()
        rn += (en - st).tolist()
    return _Runs(ri, rj, rn, {(a, b): x for x, (a, b) in enumerate(zip(ri, rj))} if index else {})


def _paths(runs: _Runs, max_edits: int):
    """Every chain of runs linked by at most max_edits joins, as lists of run indices."""

    def walk(path):
        yield path
        if len(path) <= max_edits:
            r = path[-1]
            ei, ej = runs.i[r] + runs.n[r] - 1, runs.j[r] + runs.n[r] - 1
            for da, db in _JOINS:
                nxt = runs.start.get((ei + da, ej + db))
                if nxt is not None:
                    yield from walk(path + [nxt])

    for r in range(len(runs.i)):
        yield from walk([r])


# `_long_paths`' bound (a chain spans at least min_notes notes) relies on near matches being no shorter than exact ones.
assert config.MIN_NEAR >= config.MIN_NOTES


def _long_paths(runs: _Runs, length_ok: np.ndarray, min_notes: int, max_edits: int):
    """Like _paths, but only the chains that can pass find_matches' size test, found without building a _Chain:
    the first pair is at least min_notes up the table, and both occurrences span at least min_notes notes."""
    if not runs.i:
        return
    ri, rj = np.array(runs.i), np.array(runs.j)
    ext = np.zeros(len(ri), dtype=bool)
    ok = (ri >= 1) & (rj >= 1)
    ext[ok] = length_ok[ri[ok] - 1, rj[ok] - 1]
    ni = np.array(runs.n)
    end_i, end_j = ri + ni - 1, rj + ni - 1
    # successors by each kind of join, found for every run at once
    order = np.argsort(ri * (len(length_ok) + 4) + rj)
    keys = (ri * (len(length_ok) + 4) + rj)[order]
    succ = []
    for da, db in _JOINS:
        q = (end_i + da) * (len(length_ok) + 4) + end_j + db
        pos = np.minimum(np.searchsorted(keys, q), len(keys) - 1)
        hit = keys[pos] == q
        succ.append(np.where(hit, order[pos], -1))
    # an upper bound on how far a chain from each run can reach, over at most max_edits joins
    reach_i, reach_j = end_i.copy(), end_j.copy()
    for _ in range(max_edits):
        ni_, nj_ = reach_i.copy(), reach_j.copy()
        for sc in succ:
            has = sc >= 0
            ni_[has] = np.maximum(ni_[has], reach_i[sc[has]])
            nj_[has] = np.maximum(nj_[has], reach_j[sc[has]])
        reach_i, reach_j = ni_, nj_
    lo_i = ri - ext
    lo_j = rj - ext
    starts = np.flatnonzero(
        (rj - ri >= min_notes) & (reach_i - lo_i + 1 >= min_notes) & (reach_j - lo_j + 1 >= min_notes)
    )
    lo_i, lo_j = lo_i.tolist(), lo_j.tolist()
    succ = [sc.tolist() for sc in succ]

    def walk(path, fi, fj):
        r = path[-1]
        ei, ej = runs.i[r] + runs.n[r] - 1, runs.j[r] + runs.n[r] - 1
        if ei - fi + 1 >= min_notes and ej - fj + 1 >= min_notes:
            yield path
        if len(path) <= max_edits:
            for sc in succ:
                if sc[r] >= 0:
                    yield from walk(path + [sc[r]], fi, fj)

    for r in starts.tolist():
        yield from walk([r], lo_i[r], lo_j[r])


@dataclass
class _Chain:
    path: list[int]
    ext: bool
    first: tuple[int, int]
    last: tuple[int, int]

    @property
    def joins(self) -> int:
        return len(self.path) - 1


def _chain(runs: _Runs, length_ok: np.ndarray, path: list[int]) -> _Chain:
    r0, r1 = path[0], path[-1]
    i0, j0 = runs.i[r0], runs.j[r0]
    ext = i0 >= 1 and j0 >= 1 and bool(length_ok[i0 - 1, j0 - 1])  # D4: one step back, length only
    first = (i0 - 1, j0 - 1) if ext else (i0, j0)
    last = (runs.i[r1] + runs.n[r1] - 1, runs.j[r1] + runs.n[r1] - 1)
    return _Chain(path, ext, first, last)


def _compared(runs: _Runs, c: _Chain) -> tuple[np.ndarray, np.ndarray]:
    """Index arrays of the pairs whose intervals are compared (every pair of the runs, not the extension)."""
    ii = np.concatenate([np.arange(runs.i[r], runs.i[r] + runs.n[r]) for r in c.path])
    jj = np.concatenate([np.arange(runs.j[r], runs.j[r] + runs.n[r]) for r in c.path])
    return ii, jj


def _evidence(d, ii, jj, pitch_tol, min_notes) -> bool:
    """Enough known intervals on both sides, and a move in each occurrence (D9, D10)."""
    di, dj = d[ii], d[jj]
    # one unpitched note costs two intervals, so it breaks repeats shorter than MIN_NOTES+2
    known = int((~np.isnan(di) & ~np.isnan(dj)).sum())
    return (
        known >= min_notes - 1
        and bool((np.abs(di[~np.isnan(di)]) > pitch_tol).any())
        and bool((np.abs(dj[~np.isnan(dj)]) > pitch_tol).any())
    )


def _pairs(runs: _Runs, c: _Chain) -> tuple[tuple[int, int], ...]:
    ii, jj = _compared(runs, c)
    out = list(zip(ii.tolist(), jj.tolist()))
    return ((c.first,) if c.ext else ()) + tuple(out)


def find_matches(
    f: Features, pitch_tol: float, length_tol: float, min_notes: int, min_near: int, max_edits: int
) -> list[Match]:
    """Every exact or near repeat that isn't inside a bigger one, sorted by (a, b)."""
    n = len(f.d)
    if n < 2 * min_notes:
        return []
    strict, length_ok = agreement(f, pitch_tol, length_tol)
    runs = _runs(strict, 1, n - 1, index=False)
    best: dict[tuple, tuple[int, _Chain]] = {}
    for path in _long_paths(runs, length_ok, min_notes, max_edits):
        c = _chain(runs, length_ok, path)
        need = min_near if c.joins else min_notes
        na, nb = c.last[0] - c.first[0] + 1, c.last[1] - c.first[1] + 1
        if na < need or nb < need or c.first[1] - c.first[0] < min_notes:
            continue
        ii, jj = _compared(runs, c)
        if not _evidence(f.d, ii, jj, pitch_tol, min_notes):
            continue
        key = (c.first[0], c.last[0] + 1, c.first[1], c.last[1] + 1)
        score = (len(ii), -c.joins)
        if key not in best or score > best[key][0]:
            best[key] = (score, c)
    keys = sorted(best)
    if not keys:
        return []
    arr = np.array(keys)
    keep = []
    for k, (a0, a1, b0, b1) in enumerate(keys):
        inside = (arr[:, 0] <= a0) & (arr[:, 1] >= a1) & (arr[:, 2] <= b0) & (arr[:, 3] >= b1)
        inside[k] = False
        if not inside.any():
            keep.append(k)
    out = []
    for k in keep:
        a0, a1, b0, b1 = keys[k]
        c = best[keys[k]][1]
        out.append(Match((a0, a1), (b0, b1), _pairs(runs, c), c.joins))
    return out


def compare_ranges(
    f: Features,
    a: tuple[int, int],
    b: tuple[int, int],
    pitch_tol: float,
    length_tol: float,
    min_notes: int,
    max_edits: int,
) -> Match | None:
    """Compare two given ranges: the best chain inside them (most pairs, fewest joins, earliest), with unaligned
    notes at the ends counted as edits. None if too many edits, too few notes or no evidence."""
    if a[0] > b[0]:
        a, b = b, a
    na, nb = a[1] - a[0], b[1] - b[0]
    if na < min_notes or nb < min_notes:
        return None
    strict, length_ok = _agree(
        f.d[a[0] : a[1]], f.l[a[0] : a[1]], f.d[b[0] : b[1]], f.l[b[0] : b[1]], pitch_tol, length_tol
    )
    runs = _runs(strict, -(na - 1), nb - 1)
    top = None
    for path in _paths(runs, max_edits):
        c = _chain(runs, length_ok, path)
        pairs = sum(runs.n[r] for r in path) + c.ext
        key = (-pairs, c.joins, c.first)
        if top is None or key < top[0]:
            top = (key, c)
    if top is None:
        return None
    c = top[1]
    ii, jj = _compared(runs, c)
    ii, jj = ii + a[0], jj + b[0]
    edits = (
        c.joins
        + max(c.first[0], c.first[1])
        + max(na - 1 - c.last[0], nb - 1 - c.last[1])
    )
    if edits > max_edits or not _evidence(f.d, ii, jj, pitch_tol, min_notes):
        return None
    pairs = ((c.first[0] + a[0], c.first[1] + b[0]),) if c.ext else ()
    pairs += tuple(zip(ii.tolist(), jj.tolist()))
    return Match(a, b, pairs, edits)


def occurrences(m: Match) -> tuple[tuple[int, int], ...]:
    """The copies a match stands for: its two ranges, or for an overlapping (periodic) match the tiled copies."""
    if m.a[1] <= m.b[0]:
        return (m.a, m.b)
    delta = m.b[0] - m.a[0]
    count = (m.b[1] - m.a[0]) // delta
    copies = [(m.a[0] + k * delta, m.a[0] + (k + 1) * delta) for k in range(count)]
    copies[-1] = (copies[-1][0], m.b[1])
    return tuple(copies)
