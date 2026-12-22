"""The half-note unit from note durations: a maximum-likelihood fit over a log grid of units."""

import math
from dataclasses import dataclass

import numpy as np

from hymnstring.contracts import NoteStarts
from hymnstring.nodes.pulse_unit import config

_BLOCK = 256  # durations per block, to bound memory at about _BLOCK x GRID x len(LENGTHS) floats


def durations(notes: NoteStarts, text_end_s: float) -> tuple[np.ndarray, np.ndarray]:
    """Start times and durations, in time order: notes cut at breaths, plus each breath."""
    breaths = sorted((b.start_s, b.end_s) for b in notes.breaths)
    starts: list[float] = []
    lengths: list[float] = []
    for i, note in enumerate(notes.notes):
        end = notes.notes[i + 1].start_s if i + 1 < len(notes.notes) else text_end_s
        for b_start, _ in breaths:
            if note.start_s < b_start < end:
                end = b_start
                break
        starts.append(note.start_s)
        lengths.append(end - note.start_s)
    for b_start, b_end in breaths:
        starts.append(b_start)
        lengths.append(b_end - b_start)
    s = np.array(starts, dtype=np.float64)
    d = np.array(lengths, dtype=np.float64)
    order = np.argsort(s, kind="stable")
    s, d = s[order], d[order]
    keep = d >= config.MIN_DURATION_S
    return s[keep], d[keep]


def units() -> np.ndarray:
    """The candidate half-note lengths in seconds, log-spaced."""
    return np.geomspace(config.UNIT_MIN_S, config.UNIT_MAX_S, config.GRID)


def table(d: np.ndarray, sig: float | None = None, flat: bool = False) -> np.ndarray:
    """Log-likelihood of each duration under each candidate unit, shape [len(d), GRID], with spread
    `sig` in natural-log units (config.SIG, read at call time, when None).

    A duration shorter than the shortest length or longer than the longest, at a candidate unit, never scores
    below config.TAIL_FLOOR there: a merged note, a long rest or a spurious split then costs a bounded amount, so
    one of them can't outweigh a whole hymn. Durations between lengths get no floor. With `flat`, every length
    has the same prior weight, so the table says how well durations sit on the comb whatever the mix of lengths."""
    sig = config.SIG if sig is None else sig
    d = np.asarray(d, dtype=np.float64)
    lengths = np.array(config.LENGTHS, dtype=np.float64)
    prior = np.ones(len(lengths)) if flat else np.array(config.PRIOR, dtype=np.float64)
    prior /= prior.sum()
    shortest, longest = int(np.argmin(lengths)), int(np.argmax(lengths))
    log_len = np.log(lengths)[None, None, :]
    log_u = np.log(units())[None, :, None]
    out = np.empty((len(d), config.GRID))
    for i in range(0, len(d), _BLOCK):
        x = np.log(d[i : i + _BLOCK])[:, None, None] - log_len - log_u
        mix = (prior * np.exp(-(x**2) / (2 * sig**2))).sum(axis=2)
        outside = (x[:, :, shortest] < 0) | (x[:, :, longest] > 0)
        mix = np.where(outside, np.maximum(mix, config.TAIL_FLOOR), mix)
        out[i : i + _BLOCK] = np.log(mix + 1e-300)
    return out


def _normal_logpdf(x: np.ndarray, mean: np.ndarray | float, sd: float) -> np.ndarray:
    return -0.5 * ((x - mean) / sd) ** 2 - math.log(sd * math.sqrt(2 * math.pi))


def fit_quality(d: np.ndarray, unit_s: float) -> float:
    """Mean per-note log-likelihood of the comb at `unit_s`, minus that of a log-normal fitted to d by
    maximum likelihood. Near 0 or above when the durations sit on the comb; well below when they don't."""
    x = np.log(np.asarray(d, dtype=np.float64))
    prior = np.array(config.PRIOR, dtype=np.float64)
    prior /= prior.sum()
    mus = np.log(np.array(config.LENGTHS, dtype=np.float64) * unit_s)
    comb = (prior[None, :] * np.exp(_normal_logpdf(x[:, None], mus[None, :], config.SIG))).sum(axis=1)
    null = _normal_logpdf(x, x.mean(), max(float(x.std()), 1e-3))
    return float(np.mean(np.log(comb + 1e-300) - null))


@dataclass(frozen=True)
class UnitFit:
    half_note_s: float
    log_likelihood: float
    confidence: float


def fit(loglik: np.ndarray) -> UnitFit:
    """Argmax of one summed log-likelihood per unit.

    `confidence` here is the posterior of the chosen unit against half and double it, under the model.
    It saturates near 1 as a section grows, so the node does not use it: see `confidence` below.
    """
    ll = np.asarray(loglik, dtype=np.float64)
    if ll.shape != (config.GRID,):
        raise ValueError(f"loglik must have shape ({config.GRID},)")
    grid = units()
    best = int(np.argmax(ll))
    step = np.log(grid[1] / grid[0])
    shift = int(round(np.log(2) / step))
    total = 1.0
    for j in (best - shift, best + shift):
        if 0 <= j < config.GRID:
            total += float(np.exp(ll[j] - ll[best]))
    return UnitFit(float(grid[best]), float(ll[best]), 1.0 / total)


def estimate(d: np.ndarray) -> UnitFit:
    """The unit that best explains these durations."""
    if len(d) == 0:
        raise ValueError("no note durations")
    return fit(table(d).sum(axis=0))


def split_half(d: np.ndarray) -> float:
    """Agreement of the units fitted to the first and second half of d: min over max, in (0, 1].
    0.0 when either half has fewer than MIN_FOR_CONFIDENCE durations."""
    d = np.asarray(d, dtype=np.float64)
    h = len(d) // 2
    if h < config.MIN_FOR_CONFIDENCE or len(d) - h < config.MIN_FOR_CONFIDENCE:
        return 0.0
    a, b = estimate(d[:h]).half_note_s, estimate(d[h:]).half_note_s
    return min(a, b) / max(a, b)


def confidence(d: np.ndarray, unit_fit: UnitFit) -> float:
    """How far to trust a section's unit, in [0, 1], by config.CONFIDENCE_RULE. 0.0 when d has fewer
    than MIN_FOR_CONFIDENCE durations."""
    if len(d) < config.MIN_FOR_CONFIDENCE:
        return 0.0
    rule = config.CONFIDENCE_RULE
    if rule not in ("split", "fit", "min"):
        raise ValueError(f"unknown CONFIDENCE_RULE {rule!r}")
    split = split_half(d) if rule in ("split", "min") else 0.0
    if rule == "split":
        return split
    q = fit_quality(d, unit_fit.half_note_s)
    by_fit = float(np.clip((q - config.FQ_LOW) / (config.FQ_HIGH - config.FQ_LOW), 0.0, 1.0))
    return by_fit if rule == "fit" else min(split, by_fit)
