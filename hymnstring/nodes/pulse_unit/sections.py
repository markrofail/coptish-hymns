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


def cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float]) -> list[int]:
    """Indices into starts where new sections begin, sorted, not counting 0.

    `rows` is the duration table at config.SIG_CUT. Candidates are merged away when they gain too
    little per note; each surviving section may then take up to config.MAX_INNER_CUTS inner cuts, each
    leaving at least config.INNER_MIN_NOTES notes on either side: a run of fast notes, or a few spurious
    splits, can look like a change of pace over twenty-odd notes, and the length prior favours it."""
    min_notes = config.MIN_NOTES
    n = len(starts)
    if n < 2 * min_notes:
        return []
    c = prefix(rows)
    snapped = np.searchsorted(starts, np.asarray(candidates, dtype=np.float64), side="left")
    bounds = [0, *sorted({int(k) for k in snapped if 0 < k < n}), n]
    bounds = _enforce_min(c, bounds, min_notes)
    bounds = _merge_same_pace(c, bounds, config.CUT_GAIN_PER_NOTE)
    out: list[int] = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        out.append(a)
        out.extend(inner_cuts(c, a, b, max(min_notes, config.INNER_MIN_NOTES), config.INNER_GAIN_PER_NOTE,
                              config.MAX_INNER_CUTS))
    return [k for k in out if k > 0]
