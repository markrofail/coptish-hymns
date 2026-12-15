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


def _best_split(c: np.ndarray, i: int, j: int, min_notes: int) -> tuple[float, int]:
    """The cut of [i, j) with the most gain per note, and that gain; (0, 0) if no cut is possible."""
    if j - i < 2 * min_notes:
        return 0.0, 0
    ks = np.arange(i + min_notes, j - min_notes + 1)
    left = (c[ks] - c[i]).max(axis=1)
    right = (c[j][None, :] - c[ks]).max(axis=1)
    gains = (left + right - _best(c, i, j)) / (j - i)
    top = int(np.argmax(gains))
    return float(gains[top]), int(ks[top])


def _inner(c: np.ndarray, i: int, j: int, min_notes: int, inner_gain: float, max_cuts: int) -> list[int]:
    """Up to max_cuts cuts inside [i, j), best first, each where a change of pace gains at least
    inner_gain per note of the piece it cuts."""
    pieces = [(i, j)]
    cuts: list[int] = []
    while len(cuts) < max_cuts:
        found = [(*_best_split(c, a, b, min_notes), a, b) for a, b in pieces]
        gain, k, a, b = max(found)
        if gain < inner_gain or k == 0:
            break
        cuts.append(k)
        pieces.remove((a, b))
        pieces += [(a, k), (k, b)]
    return sorted(cuts)


def cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float]) -> list[int]:
    """Indices into starts where new sections begin, sorted, not counting 0.

    `rows` is the duration table at config.SIG_CUT. Candidates are merged away when they gain too
    little per note; each surviving section may then take up to config.MAX_INNER_CUTS inner cuts."""
    min_notes = config.MIN_NOTES
    n = len(starts)
    if n < 2 * min_notes:
        return []
    c = np.vstack([np.zeros((1, rows.shape[1])), np.cumsum(rows, axis=0)])
    snapped = np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")
    inner_cuts = sorted({int(k) for k in snapped if 0 < k < n})
    bounds = [0, *inner_cuts, n]
    bounds = _enforce_min(c, bounds, min_notes)
    bounds = _merge_same_pace(c, bounds, config.CUT_GAIN_PER_NOTE)
    out: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        out.append(a)
        out.extend(_inner(c, a, b, min_notes, config.INNER_GAIN_PER_NOTE, config.MAX_INNER_CUTS))
    return [k for k in out if k > 0]
