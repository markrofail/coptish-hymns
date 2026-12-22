"""Refits the step of each step section from the redrawn string and the measured pitch, as a check on the step node."""

import numpy as np

from hymnstring.contracts import StepSize
from hymnstring.contracts.judgement import StepCheck
from hymnstring.nodes.round_trip_check import config
from hymnstring.nodes.round_trip_check.redraw import Redraw


def _note_medians(rd: Redraw) -> tuple[np.ndarray, np.ndarray]:
    """Per note: the median measured pitch over the middle half of its span, with the fitted offset and the drift
    taken out and octave jumps folded, and the number of frames it rests on (NaN and 0 if fewer than 3)."""
    hop = rd.t[1] - rd.t[0] if len(rd.t) > 1 else 1.0
    offset = np.array([rd.offsets.get(int(u), np.nan) for u in rd.unit])
    raw = rd.residual + rd.predicted + offset
    med, weight = np.full(len(rd.note_spans), np.nan), np.zeros(len(rd.note_spans))
    for k, n in enumerate(rd.note_spans):
        pad = 0.25 * (n.end_s - n.start_s)
        j0, j1 = int(np.ceil((n.start_s + pad) / hop)), int(np.floor((n.end_s - pad) / hop))
        seg = raw[max(j0, 0):j1 + 1]
        seg = seg[~np.isnan(seg)]
        if len(seg) >= 3:
            med[k], weight[k] = np.median(seg), len(seg)
    return med, weight


def _slope(x: np.ndarray, y: np.ndarray, w: np.ndarray, groups: np.ndarray) -> float | None:
    """Cents per level: the slope of pitch on level within chains, weighted by frames; notes more than half a step off
    are dropped and the fit repeated once. None when no chain has two notes at different levels, in the first pass or
    in the second: a pass that collapses is not trusted, whatever the first one gave."""
    keep = np.ones(len(x), bool)
    s = None
    for _ in range(2):
        num = den = 0.0
        for g in np.unique(groups[keep]):
            m = (groups == g) & keep
            if m.sum() < 2:
                continue
            xm, ym = np.average(x[m], weights=w[m]), np.average(y[m], weights=w[m])
            num += np.sum(w[m] * (x[m] - xm) * (y[m] - ym))
            den += np.sum(w[m] * (x[m] - xm) ** 2)
        if den <= 0:
            return None
        s = num / den
        resid = np.zeros(len(x))
        for g in np.unique(groups):
            m = groups == g
            xm, ym = np.average(x[m], weights=w[m]), np.average(y[m], weights=w[m])
            resid[m] = y[m] - ym - s * (x[m] - xm)
        keep = np.abs(resid) < 0.5 * abs(s)
    return float(s)


def refit_with_failures(rd: Redraw, step: StepSize) -> tuple[tuple[StepCheck, ...], tuple[bool, ...]]:
    """`refit`, and per section whether it was left unconfirmed: it has a step and at least REFIT_MIN_NOTES measured
    notes, yet no slope came out (no level change to fit, or the outlier pass dropped every chain's second note). The
    drift is None then: a collapsed pass is not trusted, however far the first pass was from the estimate."""
    med, weight = _note_medians(rd)
    starts = np.array([n.start_s for n in rd.note_spans])
    level = np.array([n.level for n in rd.note_spans], float)
    chain = np.array([n.chain for n in rd.note_spans])
    out, failed = [], []
    for section in step.sections:
        estimate, drift, bad = section.step_cents, None, False
        if estimate is not None:
            sel = np.flatnonzero(~np.isnan(med) & (starts >= section.start_s) & (starts < section.end_s))
            if len(sel) >= config.REFIT_MIN_NOTES:
                if (s := _slope(level[sel], med[sel], weight[sel], chain[sel])) is not None:
                    drift = s - estimate
                else:
                    bad = True
        out.append(StepCheck(start_s=section.start_s, end_s=section.end_s, estimated_cents=estimate, drift_cents=drift))
        failed.append(bad)
    return tuple(out), tuple(failed)


def unconfirmed(rd: Redraw, step: StepSize) -> tuple[bool, ...]:
    return refit_with_failures(rd, step)[1]


def refit(rd: Redraw, step: StepSize) -> tuple[StepCheck, ...]:
    """One check per step section in time order: the node's step, and how far a refit from the note medians
    (measured pitch on the string's hymn level, within chains) moves it, refit minus estimate. The drift is None when the
    section has no step, or fewer than REFIT_MIN_NOTES measured notes, or no level change to measure a step on."""
    return refit_with_failures(rd, step)[0]
