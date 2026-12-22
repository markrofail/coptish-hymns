"""Cut a hymn into sections of steady pace, using prefix sums of the duration table."""

from collections.abc import Sequence

import numpy as np

from hymnstring.nodes.cuts import best, inner_cuts, prefix
from hymnstring.nodes.pulse_unit import config


def _gain(c: np.ndarray, i: int, k: int, j: int) -> float:
    """Gain from fitting [i, k) and [k, j) apart rather than together."""
    return best(c, i, k) + best(c, k, j) - best(c, i, j)


def _enforce_min(c: np.ndarray, bounds: list[int], min_notes: int) -> list[int]:
    """Merge the shortest too-short segment into its shorter neighbour until none is short."""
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


def _merge_same_pace(c: np.ndarray, bounds: list[int], cut_gain: float) -> list[int]:
    """Merge the adjacent pair with the smallest gain per note while that is under cut_gain."""
    while len(bounds) > 2:
        gains = [
            _gain(c, bounds[m], bounds[m + 1], bounds[m + 2]) / (bounds[m + 2] - bounds[m])
            for m in range(len(bounds) - 2)
        ]
        m = int(np.argmin(gains))
        if gains[m] >= cut_gain:
            break
        del bounds[m + 1]
    return bounds


def _paced(cf: np.ndarray, a: int, ks: list[int], b: int) -> list[int]:
    """The inner cuts ks of [a, b) that still gain config.INNER_FLAT_GAIN_PER_NOTE per note of their piece
    with a flat length prior (cf: prefix sums of that table)."""
    edges = [a, *ks, b]
    return [k for i, k, j in zip(edges[:-2], edges[1:-1], edges[2:])
            if _gain(cf, i, k, j) / (j - i) >= config.INNER_FLAT_GAIN_PER_NOTE]


def cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float],
        flat: np.ndarray | None = None) -> list[int]:
    """Indices into starts where new sections begin, sorted, not counting 0.

    `rows` is the duration table at config.SIG_CUT. Candidates are merged away when they gain too
    little per note; each surviving section may then take up to config.MAX_INNER_CUTS inner cuts.
    `flat` is the same table with a flat length prior. When it is given, an inner cut is kept only if it
    gains enough with it too: a run of fast notes fits the same comb as the notes around it, and only the
    length prior, which finds fast notes unlikely, makes it look like a change of pace."""
    min_notes = config.MIN_NOTES
    n = len(starts)
    if n < 2 * min_notes:
        return []
    c = prefix(rows)
    cf = None if flat is None else prefix(flat)
    snapped = np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")
    bounds = [0, *sorted({int(k) for k in snapped if 0 < k < n}), n]
    bounds = _enforce_min(c, bounds, min_notes)
    bounds = _merge_same_pace(c, bounds, config.CUT_GAIN_PER_NOTE)
    out: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        out.append(a)
        ks = inner_cuts(c, a, b, min_notes, config.INNER_GAIN_PER_NOTE, config.MAX_INNER_CUTS)
        out.extend(ks if cf is None else _paced(cf, a, ks, b))
    return [k for k in out if k > 0]
