"""Redraws a string as a pitch line, in time and in cents, and fits it to the measured pitch track.

Levels are relative: each offset unit (one chain inside one merged step section) gets its own fitted offset, and the
whole hymn one linear drift. Nothing is quantised to semitones or absolute pitch; the step and the pulse unit come
from their nodes and are looked up by time.
"""

from collections.abc import Collection
from dataclasses import dataclass

import numpy as np

from hymnstring.contracts import PitchTrack, PulseUnit, StepSize, SyllableTimes
from hymnstring.nodes.round_trip_check import config
from hymnstring.notation import FlatNote, Hymn, Syllable, walk_chains
from hymnstring.notation.flatten import chain_offsets


@dataclass(frozen=True)
class NoteSpan:
    """One note of the string as laid out in time."""

    start_s: float
    end_s: float
    phrase: int  # index of its phrase in the hymn
    chain: int
    syllable: int  # the syllable it sounds in; -1 before the first
    length: float  # in half-note units
    level: int  # hymn level (chains placed by their motifs, as the synthesiser does)
    step_cents: float | None  # the step of its phrase's section (its own, or the neighbour it snapped to)
    cents: float | None  # the line's cents in the hymn frame: each move counted at the step where it lands
    unit: int  # offset unit id
    section: int  # merged step section id (adjacent sections whose steps differ by under MERGE_LOG are one, chaining)
    input_section: int  # index in the input StepSize of the section whose step its phrase takes (its own, or the
    # neighbour it snapped to); two sections that merge keep their own indices here. A motif is compared within one
    # merged section (`section`), which can hold several input sections
    vibrato: bool = False  # the string writes it as a vibrato note


@dataclass(frozen=True)
class MotifSpan:
    """One occurrence of a motif; the notes are `note_spans[first_note:end_note]`."""

    label: int
    shift: int
    chain: int
    first_note: int
    end_note: int
    start_level: int  # hymn level it starts at
    expected_level: int  # where its label's plain occurrences put it: that level plus `shift`


@dataclass(frozen=True, eq=False)
class Redraw:
    """Every per-frame array has one entry per frame of the pitch track; `residual` is NaN wherever a frame is
    not compared (unvoiced, in a pause, outside the string, or in a phrase with no step)."""

    t: np.ndarray  # frame times, s
    measured: np.ndarray  # cents (100 Hz = 0), NaN when unvoiced
    predicted: np.ndarray  # the line's cents (NoteSpan.cents) of the note sounding; NaN in pauses, outside the string
    phrase: np.ndarray  # int, phrase index per frame, -1 outside any event
    unit: np.ndarray  # int, offset unit id per frame, -1 outside any event
    step_of_phrase: tuple[float | None, ...]  # the step of its section (own or snapped); None: no section has a step
    unit_of_phrase: tuple[float, ...]  # pulse unit (half note, s) per phrase
    snapped: tuple[bool, ...]  # the phrase took a neighbouring step section's step
    residual: np.ndarray  # measured - predicted - offset - drift, octave-folded, cents
    note_spans: tuple[NoteSpan, ...]
    motif_spans: tuple[MotifSpan, ...]
    offsets: dict[int, float]  # fitted offset per unit id, cents
    drift_cents_per_s: float  # the hymn-wide linear drift, cents per second
    note: np.ndarray  # int, index into note_spans per frame, -1 outside any note


@dataclass
class _Events:
    phrase: np.ndarray
    chain: np.ndarray
    is_note: np.ndarray
    vibrato: np.ndarray  # a note the string writes with vibrato
    length: np.ndarray  # half-note units
    hlevel: np.ndarray
    syl: np.ndarray  # syllable index per event, -1 before the first
    syl_first: list  # per syllable: index of its first event
    syl_last: list  # per syllable: index of its last note
    motifs: list  # (label, shift, chain, first_event, end_event, start_hlevel, expected_hlevel)
    n_phrases: int


def _events_of(hymn: Hymn) -> _Events:
    walked = list(walk_chains(hymn))
    offsets = chain_offsets(walked)
    phrase, chain, is_note, vibrato, length, level, syl = [], [], [], [], [], [], []
    syl_first, syl_last, motifs = [], [], []
    known: dict[int, int] = {}  # label -> hymn level of its plain occurrences, the first wins
    k = -1
    for w in walked:
        base = len(phrase)
        for e in w.flat.events:
            phrase.append(w.index)
            chain.append(w.chain)
            length.append(float(e.length))
            level.append(e.level + offsets[w.chain])
            note = isinstance(e, FlatNote)
            if note and isinstance(e.lyric, Syllable):
                k += 1
                syl_first.append(len(phrase) - 1)
                syl_last.append(len(phrase) - 1)
            elif note and k >= 0:
                syl_last[k] = len(phrase) - 1
            is_note.append(note)
            vibrato.append(note and e.kind == "vibrato")
            syl.append(k)
        for use in w.flat.motifs:
            start = use.start_level + offsets[w.chain]
            known.setdefault(use.label, start - use.shift)
            motifs.append((use.label, use.shift, w.chain, base + use.first_event, base + use.end_event, start,
                           known[use.label] + use.shift))
    return _Events(np.array(phrase), np.array(chain), np.array(is_note), np.array(vibrato, bool), np.array(length),
                   np.array(level), np.array(syl), syl_first, syl_last, motifs, len(hymn.phrases))


class _ByTime:
    """A piecewise-constant value over time. A section with no value takes the nearest section's that has one."""

    def __init__(self, sections, values):
        self.starts = np.array([s.start_s for s in sections])
        good = [(s.start_s, s.end_s, v) for s, v in zip(sections, values) if v is not None]
        if not good:
            self.values = np.full(len(sections), np.nan)
            return
        filled = []
        for s, v in zip(sections, values):
            if v is None:
                mid = (s.start_s + s.end_s) / 2
                v = min(good, key=lambda g: min(abs(mid - g[0]), abs(mid - g[1])))[2]
            filled.append(v)
        self.values = np.array(filled, dtype=float)

    def index(self, t):
        return np.clip(np.searchsorted(self.starts, np.asarray(t, dtype=float), side="right") - 1,
                       0, len(self.values) - 1)


def _share_of_time(ev: _Events, starts: np.ndarray, ends: np.ndarray, by: _ByTime) -> np.ndarray:
    """For each phrase, the id of the section of `by` holding most of its note time, each note's time shared among
    the sections it overlaps (-1 for a phrase with no laid-out note). The first section reaches back and the last
    forward without end, as in `_ByTime.index`. Counted whole at its middle, one long note just past a change could
    carry its phrase over (dev seed 23: 0.74 s of note, 0.39 s of it past the change, outweighed 0.88 s before it)."""
    edges = np.concatenate([[-np.inf], by.starts[1:], [np.inf]])
    laid = ev.is_note & np.isfinite(starts)
    lo, hi = np.where(laid, starts, 0.0), np.where(laid, ends, 0.0)
    overlap = np.clip(np.minimum(hi[:, None], edges[None, 1:]) - np.maximum(lo[:, None], edges[None, :-1]), 0, None)
    out = np.full(ev.n_phrases, -1)
    for p in range(ev.n_phrases):
        m = (ev.phrase == p) & laid
        if m.any():
            out[p] = int(np.argmax(overlap[m].sum(axis=0)))
    return out


def _spread(a: float, b: float, rng: np.ndarray, weights: np.ndarray, out_s, out_e) -> None:
    """Fills [a, b] with the events `rng` in proportion to their weights."""
    cum = np.concatenate([[0], np.cumsum(weights)])
    out_s[rng] = a + (b - a) * cum[:-1] / cum[-1]
    out_e[rng] = a + (b - a) * cum[1:] / cum[-1]


LAYOUT_PASSES = 4  # at most this many layouts at the phrases' units; one or two settle almost every hymn


def _layout(ev: _Events, times: np.ndarray, pulse: _ByTime) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Start and end of every event, and the pulse unit of each phrase. Each syllable's notes (and the pauses
    inside it) fill its window in proportion to length x the unit of their phrase, so a syllable that runs across a
    tempo change is not laid out at one tempo; the pauses between syllables fill the gap.

    A first pass at one tempo gives each phrase the pulse section holding most of its time. The syllables are then
    laid out at those units, and again whenever that layout puts a phrase in another section, until the two agree
    (at most LAYOUT_PASSES times; a layout that cycles stops at the cycle's earliest state): one syllable sung through a whole phrase and across a tempo change can put most of
    that phrase past the change at one tempo, though it is sung before it (dev seed 208)."""
    n, nsyl = len(ev.length), len(ev.syl_first)
    if nsyl != len(times):
        raise ValueError(f"string has {nsyl} syllables, times have {len(times)}")
    starts, ends = np.full(n, np.nan), np.full(n, np.nan)
    for k in range(nsyl):
        nxt = ev.syl_first[k + 1] if k + 1 < nsyl else n
        rng = np.arange(ev.syl_first[k], nxt)
        _spread(times[k][0], max(times[k + 1][0] if k + 1 < nsyl else times[k][1], times[k][1]), rng,
                ev.length[rng], starts, ends)
    unit = np.full(ev.n_phrases, float(np.median(pulse.values)))
    seen: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []  # each assignment so far, with the layout at it
    for _ in range(LAYOUT_PASSES):
        chosen = _share_of_time(ev, starts, ends, pulse)
        again = unit.copy()
        again[chosen >= 0] = pulse.values[chosen[chosen >= 0]]
        if seen and np.array_equal(again, unit):
            break
        # an assignment seen before is a cycle (dev seeds 32 and 257 swing between two forever): stop at the earliest
        # state of the cycle, which does not depend on the pass cap
        before = next((k for k, state in enumerate(seen) if np.array_equal(again, state[0])), None)
        if before is not None:
            unit, starts, ends = seen[before]
            break
        unit = again
        starts, ends = _at_units(ev, times, ev.length * unit[ev.phrase])
        seen.append((unit, starts, ends))
    return starts, ends, unit


def _at_units(ev: _Events, times: np.ndarray, weight: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Each syllable's notes and inner pauses fill its window in proportion to `weight`; the pauses after its last
    note fill the gap to the next syllable in proportion to length."""
    n, nsyl = len(ev.length), len(ev.syl_first)
    starts, ends = np.full(n, np.nan), np.full(n, np.nan)
    for k in range(nsyl):
        a, b = times[k]
        first, last = ev.syl_first[k], ev.syl_last[k]
        nxt = ev.syl_first[k + 1] if k + 1 < nsyl else n
        body, gap = np.arange(first, last + 1), np.arange(last + 1, nxt)
        _spread(a, b, body, weight[body], starts, ends)
        if len(gap):
            g0 = ends[last]
            g1 = times[k + 1][0] if k + 1 < nsyl else g0 + weight[gap].sum()
            _spread(g0, max(g1, g0), gap, ev.length[gap], starts, ends)
    return starts, ends


def _line(ev: _Events, own: np.ndarray, sec: np.ndarray, values: np.ndarray) -> np.ndarray:
    """Cents of every note in the hymn frame, as the synthesiser sings them: within a step section, hymn level x its
    step plus one constant, and each section's constant continues the line from the note sung before it, with the
    sections as the phrases fall in time (`own`). A phrase that took a neighbouring section's step (`sec`) is drawn
    at that step with that section's constant (continuing from the note before it when that section has no phrase of
    its own), so it moves no other phrase's line: drawn as a path through it, a phrase snapped because of a fault
    carried the line of the rest of its chain with it and absorbed the fault (dev 586). NaN for a note with no step."""
    cents = np.full(len(ev.length), np.nan)
    constant: dict[int, float] = {}
    prev: tuple[float, int] | None = None  # cents and level of the last note drawn
    notes = np.flatnonzero(ev.is_note)
    for i in notes:
        j = own[ev.phrase[i]]
        if j < 0 or not np.isfinite(values[j]):
            continue
        if j not in constant:
            constant[j] = 0.0 if prev is None else prev[0] - prev[1] * values[j]
        cents[i] = ev.hlevel[i] * values[j] + constant[j]
        prev = (cents[i], ev.hlevel[i])
    for p in np.flatnonzero((sec != own) & (sec >= 0)):
        j, mine = sec[p], notes[ev.phrase[notes] == p]
        if not len(mine) or not np.isfinite(values[j]):
            continue
        if j not in constant:
            before = notes[(notes < mine[0]) & np.isfinite(cents[notes])]
            constant[j] = cents[before[-1]] - ev.hlevel[before[-1]] * values[j] if len(before) else 0.0
        cents[mine] = ev.hlevel[mine] * values[j] + constant[j]
    return cents


def fold(x: np.ndarray) -> np.ndarray:
    """Octave jumps of the pitch tracker: a value beyond +-FOLD_CENTS is folded by whole octaves."""
    return np.where(np.abs(x) > config.FOLD_CENTS, x - 1200 * np.round(x / 1200), x)


def _snap(ev: _Events, sec: np.ndarray, starts, ends, step: _ByTime, measured: np.ndarray, hop: float,
          may_snap: Collection[int] | None = None) -> np.ndarray:
    """Each phrase in `may_snap` (None: every phrase) may take the step of the section before or after its own when
    its median absolute residual (one offset per phrase) is below SNAP_MARGIN x that at its own section's step: the
    step node can place a section boundary up to a phrase away from the true change."""
    sec = sec.copy()
    for p in range(ev.n_phrases):
        if may_snap is not None and p not in may_snap:
            continue
        notes = np.flatnonzero(ev.is_note & (ev.phrase == p) & np.isfinite(starts))
        if len(notes) < 3 or np.ptp(ev.hlevel[notes]) < 1 or sec[p] < 0:
            continue
        frames, levels = [], []
        for i in notes:
            j0, j1 = int(np.ceil(starts[i] / hop)), min(int(np.floor(ends[i] / hop)), len(measured) - 1)
            if j1 >= j0:
                frames.append(np.arange(j0, j1 + 1))
                levels.append(np.full(j1 - j0 + 1, ev.hlevel[i]))
        if not frames:
            continue
        fr, lv = np.concatenate(frames), np.concatenate(levels)
        ok = ~np.isnan(measured[fr])
        if ok.sum() < 10:
            continue
        fr, lv = fr[ok], lv[ok]
        own = int(sec[p])

        def error(j: int) -> float:
            r = measured[fr] - lv * step.values[j]
            return float(np.median(np.abs(fold(r - np.median(r)))))

        base = error(own)
        best, best_j = base, own
        for j in (own - 1, own + 1):
            if 0 <= j < len(step.values) and abs(np.log(step.values[j] / step.values[own])) >= config.SNAP_MIN_LOG:
                if (e := error(j)) < best:
                    best, best_j = e, j
        if best_j != own and best < config.SNAP_MARGIN * base:
            sec[p] = best_j
    return sec


def _merge(values: np.ndarray) -> np.ndarray:
    """Adjacent sections with nearly the same step share their offsets (one unit per chain); each is still drawn at its
    own step. The group of each section."""
    group = np.zeros(len(values), int)
    for j in range(1, len(values)):
        group[j] = group[j - 1] + (abs(np.log(values[j] / values[j - 1])) >= config.MERGE_LOG)
    return group


def _fit(measured, predicted, t, unit, phrase, swing) -> tuple[dict[int, float], float, np.ndarray]:
    """One robust offset per unit and one capped linear drift. Octave jumps are folded about each unit's median.
    `swing` gives, per frame, the vibrato note it sounds in (-1 for none): the fit takes each such note at its centre
    (its median), as the string writes it. Frame by frame, the swing of a phrase split by a wrong move drew the median
    toward the smaller part, so that part sat under a step off and the swing broke its run (dev 435, 506: faults of
    10.7 and 11.5 half notes caught only through the median at the bar)."""
    both = ~np.isnan(measured) & ~np.isnan(predicted) & (unit >= 0)
    raw = np.where(both, measured - predicted, np.nan)
    unit, phrase = np.where(both, unit, -1), np.where(both, phrase, -1)
    for u in np.unique(unit[unit >= 0]):
        m = unit == u
        med = np.median(raw[m])
        raw[m] = fold(raw[m] - med) + med
    fit = raw.copy()
    for k in np.unique(swing[(swing >= 0) & both]):
        m = (swing == k) & both
        fit[m] = np.median(raw[m])
    units, offset, drift = np.unique(unit[unit >= 0]), {}, 0.0
    for _ in range(4):
        for u in units:
            m = unit == u
            offset[int(u)] = float(np.median(fit[m] - drift * t[m]))
        xs, ys, ws, us = [], [], [], []  # phrase medians against time, centred within each unit
        for p in np.unique(phrase[phrase >= 0]):
            m = phrase == p
            u = int(unit[m][0])
            xs.append(t[m].mean())
            ys.append(float(np.median(fit[m] - offset[u])))
            ws.append(m.sum())
            us.append(u)
        xs, ys, ws, us = map(np.array, (xs, ys, ws, us))
        num = den = 0.0
        for u in np.unique(us):
            m = us == u
            if m.sum() < 2:
                continue
            xm, ym = np.average(xs[m], weights=ws[m]), np.average(ys[m], weights=ws[m])
            num += np.sum(ws[m] * (xs[m] - xm) * (ys[m] - ym))
            den += np.sum(ws[m] * (xs[m] - xm) ** 2)
        drift = float(np.clip(num / den, -config.DRIFT_CAP_CENTS_PER_S, config.DRIFT_CAP_CENTS_PER_S)) if den > 0 else 0.0
    off = np.array([offset.get(int(u), np.nan) for u in unit]) if len(unit) else np.array([])
    return offset, drift, np.where(both, fold(raw - off - drift * t), np.nan)


def draw(hymn: Hymn, track: PitchTrack, syllable_times: SyllableTimes, pulse: PulseUnit, step: StepSize,
         may_snap: Collection[int] = ()) -> Redraw:
    """Lays the string out on the syllable times, predicts its pitch with the step and pulse unit looked up by time,
    and fits it to the track. Only the phrases in `may_snap` (default none, as the check's first pass; None: every phrase) may take a neighbouring step
    section's step. Raises ValueError when the string and the times count different syllables."""
    ev = _events_of(hymn)
    by_pulse = _ByTime(pulse.sections, [s.half_note_s for s in pulse.sections])
    by_step = _ByTime(step.sections, [s.step_cents for s in step.sections])
    starts, ends, unit_of_phrase = _layout(ev, np.array([[s.start_s, s.end_s] for s in syllable_times.syllables]),
                                           by_pulse)
    hop = track.hop_s
    t = np.arange(len(track.f0_hz)) * hop
    with np.errstate(invalid="ignore", divide="ignore"):
        f0 = np.array([np.nan if v is None else v for v in track.f0_hz])
        measured = 1200 * np.log2(f0 / 100.0)
    own = _share_of_time(ev, starts, ends, by_step)  # a phrase sits in one step section
    has_step = not np.isnan(by_step.values).any()
    sec = _snap(ev, own, starts, ends, by_step, measured, hop, may_snap) if has_step else own
    snapped = tuple(bool(a != b) for a, b in zip(sec, own))
    if has_step:
        group = _merge(by_step.values)
        phrase_group = np.where(sec >= 0, group[np.clip(sec, 0, None)], -1)
        step_of_phrase = tuple(None if j < 0 else float(by_step.values[j]) for j in sec)
    else:
        phrase_group = np.where(sec >= 0, 0, -1)
        step_of_phrase = (None,) * ev.n_phrases
    ev_group = phrase_group[ev.phrase]
    ev_sec = sec[ev.phrase]
    ev_step = np.where((ev_sec >= 0) & has_step, by_step.values[np.clip(ev_sec, 0, None)], np.nan)
    ev_unit = np.where(ev_group >= 0, ev.chain * (int(phrase_group.max()) + 1) + ev_group, -1)
    # the line is the string's cents as the synthesiser sings them (`_line`): within one step it is level x step
    # plus a constant, which the unit's offset takes; across two merged sections it stays exact, where level x their
    # mean step was off by level x half their difference (dev seed 209: joins up to 0.27 steps on a correct string)
    cents = _line(ev, own, sec, by_step.values)
    pred_ev = np.where(ev.is_note, cents, np.nan)
    valid = np.flatnonzero(np.isfinite(starts))
    pos = np.searchsorted(starts[valid], t, side="right") - 1
    idx = np.where(pos >= 0, valid[np.clip(pos, 0, None)], -1)
    idx = np.where((idx >= 0) & (t < ends[np.clip(idx, 0, None)]), idx, -1)
    inside = idx >= 0
    phrase_f = np.where(inside, ev.phrase[np.clip(idx, 0, None)], -1)
    unit_f = np.where(inside, ev_unit[np.clip(idx, 0, None)], -1)
    predicted = np.where(inside, pred_ev[np.clip(idx, 0, None)], np.nan)
    notes = np.flatnonzero(ev.is_note & np.isfinite(starts))
    note_of_event = {int(i): k for k, i in enumerate(notes)}
    lookup = np.full(len(ev.length), -1)
    lookup[notes] = np.arange(len(notes))
    note_f = np.where(inside, lookup[np.clip(idx, 0, None)], -1)
    swing = np.where((note_f >= 0) & ev.vibrato[notes[np.clip(note_f, 0, None)]], note_f, -1) if len(notes) else note_f
    offsets, drift, residual = _fit(measured, predicted, t, unit_f, phrase_f, swing)
    spans = tuple(
        NoteSpan(float(starts[i]), float(ends[i]), int(ev.phrase[i]), int(ev.chain[i]), int(ev.syl[i]),
                 float(ev.length[i]), int(ev.hlevel[i]), None if np.isnan(ev_step[i]) else float(ev_step[i]),
                 None if np.isnan(cents[i]) else float(cents[i]), int(ev_unit[i]), int(ev_group[i]),
                 int(sec[ev.phrase[i]]), bool(ev.vibrato[i]))
        for i in notes
    )
    motif_spans = []
    for label, shift, chain, first, end, start, expected in ev.motifs:
        inner = [note_of_event[i] for i in range(first, end) if i in note_of_event]
        if inner:
            motif_spans.append(MotifSpan(label, shift, int(chain), inner[0], inner[-1] + 1, int(start), int(expected)))
    return Redraw(t, measured, predicted, phrase_f, unit_f, step_of_phrase, tuple(float(u) for u in unit_of_phrase),
                  snapped, residual, spans, tuple(motif_spans), offsets, drift, note_f)
