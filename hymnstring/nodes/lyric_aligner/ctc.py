"""CTC forced alignment in numpy: the best path through the emissions."""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np


class AlignError(ValueError):
    """The recording and the text can't be aligned."""


def frames_needed(targets: Sequence[int]) -> int:
    """The fewest frames that hold the targets: one each, plus a blank between equal neighbours."""
    tgt = [int(x) for x in targets]
    return len(tgt) + sum(a == b for a, b in zip(tgt, tgt[1:]))


def cells_needed(frames: int, targets: Sequence[int]) -> int:
    """The cells of back-pointers the aligner holds: frames times path states (a blank around each target)."""
    return frames * (2 * len(targets) + 1)


def force_align(
    log_probs: np.ndarray,
    targets: Sequence[int],
    blank: int = 0,
    max_cells: int = 1_000_000_000,
) -> np.ndarray:
    """Return, per frame, the index into `targets` emitted there, or -1 for blank.

    The path maximises the summed log-probability over all CTC paths that
    collapse to `targets`.
    """
    lp = np.asarray(log_probs)
    if lp.ndim != 2:
        raise AlignError(f"log_probs must be [T, V]; got shape {lp.shape}")
    n_frames, vocab = lp.shape
    tgt = [int(x) for x in targets]
    if not tgt:
        raise AlignError("the text has no tokens to align")
    for x in tgt:
        if x == blank or not 0 <= x < vocab:
            raise AlignError(f"target {x} is the blank or outside [0, {vocab})")
    n_tok = len(tgt)
    needed = frames_needed(tgt)
    if n_frames < needed:
        raise AlignError(f"the text needs {needed} frames; the audio has {n_frames}")
    n_states = 2 * n_tok + 1
    cells = cells_needed(n_frames, tgt)
    if cells > max_cells:
        raise AlignError(
            f"the recording is too long to align in one pass: "
            f"{n_frames} frames by {n_states} states is {cells:,} cells, over the limit of {max_cells:,}"
        )

    lp = lp.astype(np.float64, copy=False)
    labels = np.full(n_states, blank, dtype=np.int64)
    labels[1::2] = tgt
    # A skip from s-2 to s is allowed onto a token whose predecessor differs.
    can_skip = np.zeros(n_states, dtype=bool)
    for i in range(1, n_tok):
        if tgt[i] != tgt[i - 1]:
            can_skip[2 * i + 1] = True

    neg = -np.inf
    score = np.full(n_states, neg)
    score[0] = lp[0, blank]
    score[1] = lp[0, tgt[0]]
    back = np.zeros((n_frames, n_states), dtype=np.int8)
    for t in range(1, n_frames):
        stay = score
        step = np.concatenate(([neg], score[:-1]))
        skip = np.concatenate(([neg, neg], score[:-2]))
        skip = np.where(can_skip, skip, neg)
        cand = np.stack((stay, step, skip))
        pick = cand.argmax(axis=0)
        back[t] = pick
        score = cand[pick, np.arange(n_states)] + lp[t, labels]

    state = n_states - 1
    if n_states > 1 and score[n_states - 2] > score[state]:
        state = n_states - 2
    if not np.isfinite(score[state]):
        raise AlignError("no CTC path fits the text into the recording")
    out = np.empty(n_frames, dtype=np.int64)
    for t in range(n_frames - 1, -1, -1):
        out[t] = (state - 1) // 2 if state % 2 else -1
        state -= int(back[t, state])
    return out
