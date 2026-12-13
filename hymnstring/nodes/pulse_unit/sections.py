"""Cut a hymn into sections of steady pace, using prefix sums of the duration table."""

from collections.abc import Sequence

import numpy as np

from hymnstring.nodes.pulse_unit import config


def _best(c: np.ndarray, i: int, j: int) -> float:
    """Best log-likelihood of durations [i, j) over all units."""
    return float((c[j] - c[i]).max())


def _gain(c: np.ndarray, i: int, k: int, j: int) -> float:
    """Gain from fitting [i, k) and [k, j) apart rather than together."""
    return _best(c, i, k) + _best(c, k, j) - _best(c, i, j)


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
    """Merge the adjacent pair with the smallest gain while that gain is under cut_gain."""
    while len(bounds) > 2:
        gains = [_gain(c, bounds[m], bounds[m + 1], bounds[m + 2]) for m in range(len(bounds) - 2)]
        m = int(np.argmin(gains))
        if gains[m] >= cut_gain:
            break
        del bounds[m + 1]
    return bounds


def _inner(c: np.ndarray, i: int, j: int, min_notes: int, inner_gain: float) -> list[int]:
    """Cuts inside [i, j) where a change of pace gains more than inner_gain."""
    if j - i < 2 * min_notes:
        return []
    ks = np.arange(i + min_notes, j - min_notes + 1)
    left = (c[ks] - c[i]).max(axis=1)
    right = (c[j][None, :] - c[ks]).max(axis=1)
    gains = left + right - _best(c, i, j)
    top = int(np.argmax(gains))
    if gains[top] <= inner_gain:
        return []
    k = int(ks[top])
    return _inner(c, i, k, min_notes, inner_gain) + [k] + _inner(c, k, j, min_notes, inner_gain)


def cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float]) -> list[int]:
    """Indices into starts where new sections begin, sorted, not counting 0."""
    min_notes = config.MIN_NOTES
    n = len(starts)
    if n < 2 * min_notes:
        return []
    c = np.vstack([np.zeros((1, rows.shape[1])), np.cumsum(rows, axis=0)])
    snapped = np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")
    inner_cuts = sorted({int(k) for k in snapped if 0 < k < n})
    bounds = [0, *inner_cuts, n]
    bounds = _enforce_min(c, bounds, min_notes)
    bounds = _merge_same_pace(c, bounds, config.CUT_GAIN)
    out: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        out.append(a)
        out.extend(_inner(c, a, b, min_notes, config.INNER_GAIN))
    return [k for k in out if k > 0]
