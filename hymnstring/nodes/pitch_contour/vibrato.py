"""Vibrato, found in the pitch track: periodic, sine-like swings of 3 to 9 Hz.

A window slides through each voiced run. Its least-squares line is taken away, and what is left must
repeat (autocorrelation), be wide enough but not too wide, and move like a sine rather than by steps.
Accepted windows make spans. Cents here are differences only; nothing is rounded to a scale.

One test goes beyond those: the window must swing both ways (MIN_BALANCE). A run of quick notes that
climbs or falls step by step, once its line is taken away, is a sawtooth that repeats at the note
rate and passes every other test; but its pitch only ever rises, or only ever falls, and a vibrato's
falls as far as it rises.

The constants were tuned on RMVPE tracks of random hymns 0 to 199, recorded under
`evaluate.conditions`. There, the detector finds 609 of the 618 vibratos long enough to measure
(recall 0.985), and 4 of the 531 spans it reports are false alarms (0.008). Each constant's comment
gives the same two figures with that one constant moved.

The window is short, to fit inside vibratos lasting just over two cycles, so it holds little of a
slow one. On clean sines, rates of 4.4 to 8.6 Hz are measured to within 0.1 Hz; a vibrato of 3.1 to
4.3 Hz is found but reported at 4.0 to 4.4 Hz; one of 3 Hz, or of 8.7 Hz and over, is not found (the
peaks looked at are the whole lags 12 to 33 frames, which lie inside 3 to 9 Hz).

On real recordings. Nothing here has been scored on real singing; the figures above are synthetic.
On the doxology conclusion (183 s) the detector reports 76 spans covering 34% of the voiced time,
with widths of 109 to 274 cents (5th to 95th percentile) against the 60 to 140 planted. The widest
spans, read frame by frame, are a melodic run, a minor-third trill and the overshoot after a leap.
The Psalm 150 lesson gives 8%. So a span on real audio is a candidate that may include trills and
runs, and stays unvalidated until `find_vibrato` is scored on a hand-labelled real excerpt.
"""

import math
from dataclasses import dataclass

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from hymnstring.contracts.audio import Vibrato

MAX_GAP_FRAMES = 3  # silent gaps this short are bridged; a longer one ends a run
LOWEST_HZ, HIGHEST_HZ = 3.0, 9.0  # the rates searched, and the range a reported rate is clipped to
MAX_HOP_S = 1 / (2 * HIGHEST_HZ)  # two frames per cycle of the fastest rate; the node uses 0.01

# Most misses are vibratos lasting just over two cycles, so the window is short enough to fit inside
# more of them. 0.4 s: recall 0.963, false alarms 0.002, but its misses bunch in a few hymns, and 7%
# of the runs of 24 dev hymns in a row fall under recall 0.9; at 0.35 s none do. 0.3 s: 0.976, 0.010.
WINDOW_S = 0.35
STEP_S = 0.02  # 0.01 s: 0.987, 0.009; 0.03 s: 0.981, 0.004
RHO = 0.25  # 0.2: 0.987, 0.020; 0.3: 0.981, 0.000
MIN_WIDTH = 30.0  # cents, peak to peak. 10: 0.985, 0.009 (RMVPE's jitter); 40: 0.985, 0.006
# ±150 cents. A wider swing is unlikely to be vibrato, but on real audio notes, trills and runs of
# 200 to 300 cents also pass, so this is not a note filter. The planted widths are 60 to 140;
# 200: 0.985, 0.006; 600: 0.985, 0.009.
MAX_WIDTH = 300.0
# Once its width and rate are measured, a sine's third-steepest move in a window reaches up to 1.14 of
# the bound, and that of 0.1 s notes sliding over 0.04 s at least 1.33; 1.25 sits between.
# 1.2: 0.976, 0.006; 1.3: 0.987, 0.011.
STEEP = 1.25
# Two of a window's 34 moves (at a 10 ms hop) may be steep, for one step or a glitch; three may not,
# so quick notes with abrupt steps fail. 0.05 (one move): 0.951, 0.004; 0.1 (three): 0.985, 0.011.
MAX_STEEP = 0.07
# The further, sine-like test. A vibrato's window balances at 0.5 to 1, by where its part cycle falls,
# so a slow one loses a few windows; a staircase's at 0. With no balance test (0): 0.994, 0.292;
# 0.4: 0.985, 0.009; 0.6: 0.979, 0.008.
MIN_BALANCE = 0.5

_TOLERANCE = 1e-9  # seconds; so that "at least half" holds at exactly half despite float rounding


def find_vibrato(f0_hz: np.ndarray, hop_s: float) -> tuple[Vibrato, ...]:
    """Vibrato spans in time order, never overlapping and never across a silence. A frame is silent
    where f0 is NaN, and also where it is 0, negative or infinite. Raises ValueError for a hop over
    MAX_HOP_S."""
    if not (math.isfinite(hop_s) and 0 < hop_s <= MAX_HOP_S):
        raise ValueError(
            f"find_vibrato: hop_s must be over 0 and at most {MAX_HOP_S:.4f} s, two frames per cycle at "
            f"{HIGHEST_HZ:g} Hz; got {hop_s!r}"
        )
    f0 = np.asarray(f0_hz, dtype=float).reshape(-1)
    f0 = np.where(np.isfinite(f0) & (f0 > 0), f0, np.nan)
    cents = 1200 * np.log2(f0 / 10.0)  # above 10 Hz; only differences are used
    cents = _bridged(cents)
    spans: list[Vibrato] = []
    for lo, hi in _runs(cents):
        spans.extend(_vibratos_in(cents[lo:hi], lo, hop_s))
    return tuple(spans)


@dataclass(frozen=True)
class VibratoScore:
    planted: int
    measurable: int  # planted spans lasting at least two cycles of their own rate
    found: int  # measurable spans at least half covered by reported ones
    reported: int
    false_alarms: int  # reported spans less than half inside planted vibrato

    @property
    def recall(self) -> float:
        """found / measurable, or 1.0 when there is nothing to find."""
        return self.found / self.measurable if self.measurable else 1.0

    @property
    def false_alarm_rate(self) -> float:
        """false_alarms / reported, or 0.0 when nothing is reported."""
        return self.false_alarms / self.reported if self.reported else 0.0


def score_vibrato(truth: tuple[Vibrato, ...], got: tuple[Vibrato, ...]) -> VibratoScore:
    """A planted span is measurable when it lasts two cycles of its rate, and found when the reported
    spans together cover half of it. A reported span is a false alarm when under half of it lies inside
    the planted spans, measurable or not."""
    measurable = [v for v in truth if v.end_s - v.start_s >= 2 / v.rate_hz - _TOLERANCE]
    reported, planted = _union(got), _union(truth)
    found = sum(_overlap(v, reported) >= (v.end_s - v.start_s) / 2 - _TOLERANCE for v in measurable)
    false_alarms = sum(_overlap(v, planted) < (v.end_s - v.start_s) / 2 - _TOLERANCE for v in got)
    return VibratoScore(len(truth), len(measurable), found, len(got), false_alarms)


# -- scoring


def _union(spans: tuple[Vibrato, ...]) -> list[tuple[float, float]]:
    merged: list[tuple[float, float]] = []
    for start, end in sorted((v.start_s, v.end_s) for v in spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _overlap(span: Vibrato, union: list[tuple[float, float]]) -> float:
    return sum(max(0.0, min(span.end_s, end) - max(span.start_s, start)) for start, end in union)


# -- finding


def _bridged(cents: np.ndarray) -> np.ndarray:
    """Silent gaps of at most MAX_GAP_FRAMES between voiced frames, filled by linear interpolation."""
    out = cents.copy()
    voiced = np.flatnonzero(np.isfinite(cents))
    for before, after in zip(voiced, voiced[1:]):
        if 1 < after - before <= MAX_GAP_FRAMES + 1:
            out[before + 1 : after] = np.interp(
                np.arange(before + 1, after), [before, after], [cents[before], cents[after]]
            )
    return out


def _runs(cents: np.ndarray) -> list[tuple[int, int]]:
    """[lo, hi) frame ranges of unbroken voiced frames."""
    voiced = np.concatenate(([False], np.isfinite(cents), [False]))
    edges = np.flatnonzero(np.diff(voiced.astype(np.int8)))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _vibratos_in(run: np.ndarray, offset: int, hop_s: float) -> list[Vibrato]:
    """The vibratos in one voiced run, whose first frame is frame `offset` of the track."""
    size = round(WINDOW_S / hop_s)
    if len(run) < size or size < 3:
        return []
    step = max(1, round(STEP_S / hop_s))
    starts = list(range(0, len(run) - size + 1, step))
    if starts[-1] != len(run) - size:
        starts.append(len(run) - size)  # so the window reaches the end of the run
    starts = np.array(starts)
    rate, rho, width, speed, balance = _features(sliding_window_view(run, size)[starts], hop_s)
    accepted = _accepted(rho, width, speed, balance)
    return _spans(starts[accepted], rate[accepted], width[accepted], size, offset, hop_s)


def _accepted(rho: np.ndarray, width: np.ndarray, speed: np.ndarray, balance: np.ndarray) -> np.ndarray:
    """Periodic enough, of a vibrato's width, moving like a sine rather than by steps, and swinging both
    ways. The moves are measured after the line is taken away, so a glide under the vibrato isn't one."""
    steep = (speed > STEEP).mean(axis=1)
    return (
        (rho >= RHO)
        & (width >= MIN_WIDTH)
        & (width <= MAX_WIDTH)
        & (steep < MAX_STEEP)
        & (balance >= MIN_BALANCE)
    )


def _features(windows: np.ndarray, hop_s: float) -> tuple[np.ndarray, ...]:
    """Per window: rate (Hz), periodicity ρ, peak-to-peak width (cents), each frame-to-frame move as a
    share of the steepest a sine of that width and rate makes (`speed`, one row per window), and the
    balance of the window's own moves, before its line is taken away: how far it falls over how far it
    rises, or the other way round, whichever is under 1."""
    count, size = windows.shape
    t = np.arange(size) - (size - 1) / 2
    slope = windows @ t / (t @ t)
    residual = windows - windows.mean(axis=1, keepdims=True) - slope[:, None] * t
    width = 2 * np.sqrt(2) * residual.std(axis=1)
    rate, rho = _periodicity(residual, hop_s)
    steepest = width * np.pi * rate * hop_s  # cents per frame: a sine of this width at this rate
    moves = np.diff(windows, axis=1)
    rises, falls = np.maximum(moves, 0).sum(axis=1), np.maximum(-moves, 0).sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        speed = np.abs(np.diff(residual, axis=1)) / steepest[:, None]
        balance = np.minimum(rises, falls) / np.maximum(rises, falls)
    return rate, rho, width, np.nan_to_num(speed, nan=0.0, posinf=np.inf), np.nan_to_num(balance)


def _periodicity(residual: np.ndarray, hop_s: float) -> tuple[np.ndarray, np.ndarray]:
    """The rate and ρ of each row from the highest peak of its autocorrelation over 3 to 9 Hz.

    The autocorrelation is normalised by the window's energy, R(k) / R(0), so a lag only scores what its
    overlap holds: a sine peaks at (window − lag) / window. That is what keeps the two straight ends of a
    step, which match each other when compared alone, from passing as one slow cycle, and it makes a
    vibrato's own period outscore twice its period. That weighting also tilts the curve towards short
    lags, and a slow vibrato's peak lands well short of its period. So the rate comes from R(k) / (window
    − k), the mean product over the overlap, which has no tilt: from the chosen peak, climb that curve to
    its own top, and fit the parabola there. ρ stays the chosen peak's height. The climb may end on the
    lag just past either end of the range, so the rate is clipped to 3 to 9 Hz."""
    count, size = residual.shape
    shortest = max(1, int(np.ceil(1 / (HIGHEST_HZ * hop_s))))
    longest = min(size - 2, int(np.floor(1 / (LOWEST_HZ * hop_s))))
    lags = np.arange(shortest - 1, longest + 2)  # one more each side, to find peaks and fit parabolas
    energy = (residual * residual).sum(axis=1)
    products = np.full((count, len(lags)), -np.inf)
    for j, lag in enumerate(lags):
        if lag >= 1:
            products[:, j] = (residual[:, : size - lag] * residual[:, lag:]).sum(axis=1)
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(energy[:, None] > 0, products / energy[:, None], 0.0)
    mean = products / (size - lags)

    inner = r[:, 1:-1]
    peaks = (inner >= r[:, :-2]) & (inner >= r[:, 2:]) & np.isfinite(inner)
    best = np.where(peaks, inner, -np.inf).argmax(axis=1)
    rows = np.arange(count)
    rho = np.where(peaks.any(axis=1), inner[rows, best], 0.0)

    top = _climb(mean, best + 1)
    padded = np.pad(mean, ((0, 0), (1, 1)), constant_values=-np.inf)
    left, mid, right = padded[rows, top], padded[rows, top + 1], padded[rows, top + 2]
    left, right = np.where(np.isfinite(left), left, mid), np.where(np.isfinite(right), right, mid)
    curve = left - 2 * mid + right
    with np.errstate(divide="ignore", invalid="ignore"):
        shift = np.where(curve < 0, 0.5 * (left - right) / curve, 0.0)
    lag = lags[top] + np.clip(shift, -0.5, 0.5)
    return np.clip(1 / (lag * hop_s), LOWEST_HZ, HIGHEST_HZ), rho


def _climb(curve: np.ndarray, start: np.ndarray) -> np.ndarray:
    """For each row, the column of the local top reached by stepping uphill from `start`."""
    rows, last = np.arange(len(curve)), curve.shape[1] - 1
    at = start.copy()
    while True:
        here = curve[rows, at]
        up = (at < last) & (curve[rows, np.minimum(at + 1, last)] > here)
        down = ~up & (at > 0) & (curve[rows, np.maximum(at - 1, 0)] > here)
        if not (up | down).any():
            return at
        at = at + up - down


def _spans(
    starts: np.ndarray, rates: np.ndarray, widths: np.ndarray, size: int, offset: int, hop_s: float
) -> list[Vibrato]:
    """Accepted windows' frames as spans. Spans under a cycle apart merge; one under two cycles goes."""
    groups: list[tuple[int, int, list[int]]] = []  # first frame, end frame, the windows in it
    for i, start in enumerate(starts.tolist()):
        if groups and start <= groups[-1][1]:
            groups[-1][2].append(i)
            groups[-1] = (groups[-1][0], start + size, groups[-1][2])
        else:
            groups.append((start, start + size, [i]))

    merged: list[tuple[int, int, list[int]]] = []
    for lo, hi, members in groups:
        if merged:
            first, end, before = merged[-1]
            cycle = 1 / float(np.median(rates[before + members]))
            if (lo - end) * hop_s < cycle:
                merged[-1] = (first, hi, before + members)
                continue
        merged.append((lo, hi, members))

    spans = []
    for lo, hi, members in merged:
        rate = float(np.median(rates[members]))
        if (hi - lo) * hop_s < 2 / rate:
            continue
        spans.append(
            Vibrato(
                start_s=(offset + lo) * hop_s,
                end_s=(offset + hi) * hop_s,
                rate_hz=rate,
                width_cents=float(np.median(widths[members])),
            )
        )
    return spans
