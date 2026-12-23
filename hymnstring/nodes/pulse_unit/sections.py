"""Cut a hymn into sections of steady pace, using prefix sums of the duration table."""

from collections.abc import Sequence

import numpy as np

from hymnstring.nodes.cuts import best, inner_cuts, prefix
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.unit import table, units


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


def merge_octaves(d: np.ndarray, rows: np.ndarray, firsts: list[int], keep: set[int]) -> list[int]:
    """`firsts` without the cuts that split one pace into pieces an octave apart.

    `rows` is the duration table at config.SIG, as sections are fitted; cuts in `keep` (the verse starts and long
    pauses) are left alone, so only inner cuts can go. A cut goes when the units its two pieces fit are within
    config.OCTAVE_TOLERANCE of 2:1, the faster piece's durations, scored with a flat length prior, fit best near
    twice its unit better than best near its own unit by at least config.OCTAVE_EVIDENCE per note ("near" is within
    half of config.OCTAVE_TOLERANCE, so both units are refitted alike, not one fitted and one fixed), and the two
    pieces fitted together land within config.OCTAVE_TOLERANCE of the slower piece's unit. Such a split rests on the
    length prior alone, which finds a run of fast notes unlikely, against the evidence of the durations. The cut
    with the most evidence goes first, then the rest are judged again, until none qualifies."""
    if all(k in keep for k in firsts):
        return list(firsts)
    grid = units()
    step = np.log(grid[1] / grid[0])
    shift = int(round(np.log(2) / step))
    tolerance = np.log(1 + config.OCTAVE_TOLERANCE)
    near = int(round(np.log(1 + config.OCTAVE_TOLERANCE / 2) / step))
    c = prefix(rows)
    flat = prefix(table(d, prior=np.ones(len(config.LENGTHS))))
    edges = [0, *firsts, len(d)]
    while True:
        found = []
        for m in range(1, len(edges) - 1):
            a, k, b = edges[m - 1], edges[m], edges[m + 1]
            # `keep` holds every candidate as `cut` snaps them, including any that `cut` merged away, so an inner
            # cut that lands on one of those indices is kept too (rare, and harmless: it stays as `cut` made it)
            if k in keep:
                continue
            left, right = int(np.argmax(c[k] - c[a])), int(np.argmax(c[b] - c[k]))
            (i, j, fast), slow = ((a, k, left), right) if left < right else ((k, b, right), left)
            if fast + shift >= len(grid) or abs(np.log(grid[slow] / grid[fast] / 2)) > tolerance:
                continue
            ll = flat[j] - flat[i]
            evidence = (ll[fast + shift - near : fast + shift + near + 1].max()
                        - ll[max(0, fast - near) : fast + near + 1].max()) / (j - i)
            joined = int(np.argmax(c[b] - c[a]))
            if evidence >= config.OCTAVE_EVIDENCE and abs(np.log(grid[joined] / grid[slow])) <= tolerance:
                found.append((evidence, m))
        if not found:
            return edges[1:-1]
        del edges[max(found)[1]]
