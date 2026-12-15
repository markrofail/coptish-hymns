"""Change points in a sequence of items, from a table of per-item log-likelihoods over a grid of candidates.

`rows[i, g]` is item i's log-likelihood under candidate g (a pulse unit, a step). A piece of items [i, j) is
fitted by its best candidate; cutting it at k gains the best fits of [i, k) and [k, j) apart, less the best
fit of [i, j) together. Gains are per item of the piece being cut, so a long piece needs no more evidence
per item than a short one."""

import numpy as np


def prefix(rows: np.ndarray) -> np.ndarray:
    """A zero row, then the cumulative sums of rows down axis 0: the sum of rows [i, j) is c[j] - c[i]."""
    return np.vstack([np.zeros((1, rows.shape[1])), np.cumsum(rows, axis=0)])


def best(c: np.ndarray, i: int, j: int) -> float:
    """Best log-likelihood of items [i, j) over all candidates."""
    return float((c[j] - c[i]).max())


def best_split(c: np.ndarray, i: int, j: int, min_items: int) -> tuple[float, int]:
    """The cut of [i, j), leaving at least min_items on each side, with the most gain per item, and that
    gain; (0, 0) if no cut is possible."""
    if j - i < 2 * min_items:
        return 0.0, 0
    ks = np.arange(i + min_items, j - min_items + 1)
    left = (c[ks] - c[i]).max(axis=1)
    right = (c[j][None, :] - c[ks]).max(axis=1)
    gains = (left + right - best(c, i, j)) / (j - i)
    top = int(np.argmax(gains))
    return float(gains[top]), int(ks[top])


def inner_cuts(c: np.ndarray, i: int, j: int, min_items: int, gain_per_item: float, max_cuts: int) -> list[int]:
    """Up to max_cuts cuts inside [i, j), sorted, found best first, each where a change gains at least
    gain_per_item per item of the piece it cuts."""
    pieces = [(i, j)]
    cuts: list[int] = []
    while len(cuts) < max_cuts:
        found = [(*best_split(c, a, b, min_items), a, b) for a, b in pieces]
        gain, k, a, b = max(found)
        if gain < gain_per_item or k == 0:
            break
        cuts.append(k)
        pieces.remove((a, b))
        pieces += [(a, k), (k, b)]
    return sorted(cuts)
