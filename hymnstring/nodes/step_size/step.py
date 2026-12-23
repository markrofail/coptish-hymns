"""The step in cents: a guess from how the held pitches cluster, then a maximum-likelihood comb fit near it."""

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


def cluster_spacing(held_cents: np.ndarray) -> float | None:
    """A guess at the step: the median gap between adjacent peaks of the density of held pitches.

    The density is Gaussian, bandwidth CLUSTER_BW_CENTS, on a 1-cent grid. Peaks under CLUSTER_MIN_DENSITY of
    the highest are dropped, and two peaks with a shallow valley between them (above CLUSTER_MERGE of the lower
    one) become one, the higher. None with fewer than MIN_INTERVALS held notes or fewer than two peaks."""
    x = np.asarray(held_cents, dtype=np.float64)
    x = x[~np.isnan(x)]
    if len(x) < config.MIN_INTERVALS:
        return None
    bw = config.CLUSTER_BW_CENTS
    lo = np.floor(x.min()) - 4 * bw
    hist = np.bincount(np.round(x - lo).astype(int), minlength=int(np.ceil(x.max() - lo + 4 * bw)) + 1)
    half = int(np.ceil(4 * bw))
    kernel = np.exp(-0.5 * (np.arange(-half, half + 1) / bw) ** 2)
    dens = np.convolve(hist, kernel, mode="same").astype(np.float64)
    dens /= dens.max()
    inner = np.arange(1, len(dens) - 1)
    peaks = inner[(dens[inner] > dens[inner - 1]) & (dens[inner] >= dens[inner + 1])
                  & (dens[inner] >= config.CLUSTER_MIN_DENSITY)]
    kept: list[int] = []
    for i in peaks:
        if kept:
            j = kept[-1]
            if dens[j : i + 1].min() > config.CLUSTER_MERGE * min(dens[i], dens[j]):
                if dens[i] > dens[j]:
                    kept[-1] = int(i)
                continue
        kept.append(int(i))
    if len(kept) < 2:
        return None
    return float(np.median(np.diff(kept)))


def hit_share(d: np.ndarray, step_cents: float) -> float:
    """Among moves of MOVE_MIN_CENTS or more, the share within HIT_TOL steps of a whole number (at least 1)
    of steps. 0 with no moves."""
    d = np.asarray(d, dtype=np.float64)
    moves = d[d >= config.MOVE_MIN_CENTS]
    if len(moves) == 0:
        return 0.0
    k = np.maximum(1.0, np.round(moves / step_cents))
    return float(np.mean(np.abs(moves - k * step_cents) <= config.HIT_TOL * step_cents))


def _best_near(loglik: np.ndarray, guess: float | None) -> int | None:
    """The best grid index of the log-likelihood, among steps within CLUSTER_WINDOW of the guess, or on the
    whole grid with no guess. None when no step is in the window."""
    if guess is not None:
        grid = steps()
        loglik = np.where((grid >= guess / config.CLUSTER_WINDOW) & (grid <= guess * config.CLUSTER_WINDOW),
                          loglik, -np.inf)
    best = int(np.argmax(loglik))
    return best if np.isfinite(loglik[best]) else None


def estimate(d: np.ndarray, held_cents: np.ndarray) -> StepFit | None:
    """The step that best explains these intervals, or None: with too few intervals or too few moves among them;
    when the best step is at the grid's edge, which is not a peak (S7); or when the median move is more than
    MAX_MOVE_STEPS steps, an implausibly small step, such as a common divisor of moves that aren't whole
    multiples of one step (S6).

    The comb is fitted only on grid steps within CLUSTER_WINDOW of the guess from the held pitches'
    clusters, or on the whole grid when there is no guess or no candidate step lies within the window (a guess
    outside the grid spaced peaks that are not adjacent levels). When the best step near half the windowed one has a
    hit share more than HALF_MARGIN higher, it wins: with close levels only some density peaks merge, and the
    guess comes out about twice the step. `confidence` is the share of moves that are hits on the fitted step,
    mapped from [0.5, 0.9] to [0, 1]: uniform moves hit about half the time by chance. On dev with realism it ranks
    sections within 10% above the rest with AUC 0.79 (plain singing on dev leaves none outside 10% to rank; `config`
    has the dev figures). Taking the full-grid fit whenever its hit share is at least 0.9 scored no better on dev
    (Task 4; plan: docs/superpowers/plans/2026-12-15-pulse-step-redesign.md), so a guess, when there is one, leads."""
    d = np.asarray(d, dtype=np.float64)
    moves = d[d >= config.MOVE_MIN_CENTS]
    if len(d) < config.MIN_INTERVALS or len(moves) < config.MIN_INTERVALS:
        return None
    loglik = table(d).sum(axis=0)
    best = _best_near(loglik, cluster_spacing(held_cents))
    if best is None:
        # No candidate step lies within CLUSTER_WINDOW of the guess, so the peaks it spaced are not adjacent levels
        # (fresh hymn 5764: peaks 5 and 1 steps apart, guess 697 c): it is no guess, and the whole grid is fitted.
        best = _best_near(loglik, None)
    if best in (0, config.GRID - 1):
        return None
    step = float(steps()[best])
    # Close levels: when only some adjacent density peaks merge, the median gap is about twice the step and
    # the window excludes the true one. The fit near half the step replaces it if its moves hit clearly better.
    if step / 2 >= config.STEP_MIN_CENTS:
        half = _best_near(loglik, step / 2)
        if (half is not None and half not in (0, config.GRID - 1)
                and hit_share(d, float(steps()[half])) > hit_share(d, step) + config.HALF_MARGIN):
            best, step = half, float(steps()[half])
    if np.median(moves) > config.MAX_MOVE_STEPS * step:
        return None
    confidence = float(np.clip((hit_share(d, step) - 0.5) / 0.4, 0.0, 1.0))
    return StepFit(step, float(loglik[best]), confidence)
