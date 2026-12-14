"""The step in cents from interval sizes: a maximum-likelihood fit over a log grid of steps."""

from dataclasses import dataclass

import numpy as np

from hymnstring.nodes.step_size import config

_BLOCK = 256  # intervals per block, to bound memory at about _BLOCK x GRID x len(MOVES) floats


def steps() -> np.ndarray:
    """The candidate steps in cents, log-spaced."""
    return np.geomspace(config.STEP_MIN_CENTS, config.STEP_MAX_CENTS, config.GRID)


def table(d: np.ndarray) -> np.ndarray:
    """Log-likelihood of each interval under each candidate step, shape [len(d), GRID]:
    log( RESUNG_SHARE·N(d; 0, SIG) + (1 − RESUNG_SHARE)·Σ_k P_k·N(d; k·s, SIG) + OUTLIER_FLOOR ).

    Each interval is "no move" (a re-sung note) or a whole number of steps, each with a Gaussian whose
    peak is 1. The floor caps what an interval that fits no whole number of steps can cost."""
    d = np.asarray(d, dtype=np.float64)
    prior = np.array(config.MOVE_PRIOR, dtype=np.float64)
    prior /= prior.sum()
    moves = np.array(config.MOVES, dtype=np.float64)[None, None, :]
    grid = steps()[None, :, None]
    two_sig2 = 2 * config.SIG_CENTS**2
    out = np.empty((len(d), config.GRID))
    for i in range(0, len(d), _BLOCK):
        x = d[i : i + _BLOCK, None, None] - moves * grid
        moved = (prior * np.exp(-(x**2) / two_sig2)).sum(axis=2)
        still = np.exp(-(d[i : i + _BLOCK, None] ** 2) / two_sig2)
        fits = config.RESUNG_SHARE * still + (1 - config.RESUNG_SHARE) * moved
        out[i : i + _BLOCK] = np.log(fits + config.OUTLIER_FLOOR)
    return out


@dataclass(frozen=True)
class StepFit:
    step_cents: float
    log_likelihood: float
    confidence: float


def fit(loglik: np.ndarray) -> StepFit:
    """Argmax of one summed log-likelihood per step.

    `confidence` is the best step's share of the likelihood among every local maximum of the curve,
    the best included, so a rival at a multiple, a fraction or anywhere else lowers it."""
    ll = np.asarray(loglik, dtype=np.float64)
    if ll.shape != (config.GRID,):
        raise ValueError(f"loglik must have shape ({config.GRID},)")
    best = int(np.argmax(ll))
    left = np.concatenate([[-np.inf], ll[:-1]])
    right = np.concatenate([ll[1:], [-np.inf]])
    peaks = ll[(ll > left) & (ll >= right)]
    total = float(np.exp(peaks - ll[best]).sum())
    return StepFit(float(steps()[best]), float(ll[best]), 1.0 / total)


def estimate(d: np.ndarray) -> StepFit | None:
    """The step that best explains these intervals, or None: with too few intervals or too few moves among them;
    when the best step is at the grid's edge, which is not a peak (S7); or when the median move is more than
    MAX_MOVE_STEPS steps, an implausibly small step, such as a common divisor of moves that aren't whole
    multiples of one step (S6)."""
    d = np.asarray(d, dtype=np.float64)
    moves = d[d >= config.MOVE_MIN_CENTS]
    if len(d) < config.MIN_INTERVALS or len(moves) < config.MIN_INTERVALS:
        return None
    loglik = table(d).sum(axis=0)
    if int(np.argmax(loglik)) in (0, config.GRID - 1):
        return None
    got = fit(loglik)
    if np.median(moves) > config.MAX_MOVE_STEPS * got.step_cents:
        return None
    return got
