"""The evidence the interpreter reads: per phrase, note candidates, contours, joins and patterns, as text.

Pitch is only ever shown in steps above the phrase's lowest note, lengths in half notes. Hz, cents of absolute
pitch, note names and BPM never reach the text. The glide time is a duration of the recording, in milliseconds.
When the step node measured no step in any section, the steps are those of a rough fit to the hymn's own moves
(`hymn_rough_step`), and the text says so.
"""

import math
import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from typing import Literal

import numpy as np

from hymnstring.contracts import InterpreterInput
from hymnstring.harness import ContractError
from hymnstring.nodes.hazzat_interpreter import config
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_form
from hymnstring.nodes.step_size import config as step_config
from hymnstring.nodes.step_size.held import held_pitches, intervals
from hymnstring.nodes.step_size.step import steps as candidate_steps
from hymnstring.nodes.step_size.step import table as step_table

_NODE = "hazzat_interpreter"
TIME_TOLERANCE_S = 0.05  # a note whose syllable is in no line belongs to a window within this much of its start


def _error(message: str) -> ContractError:
    return ContractError(f"{_NODE}: {message}")


@dataclass(frozen=True)
class PhraseWindow:
    index: int
    phrase_id: str
    first_syllable: int
    last_syllable: int
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Candidate:
    number: int
    kind: Literal["note", "pause"]
    start_hn: float
    length_hn: float
    syllable: int | None
    lyric: str | None
    steps: float | None
    move_steps: float | None
    glide_ms: int | None
    vibrato_steps: float | None
    cause: str
    confidence: float
    expect_ms: int | None = None  # the glide a slope would have here: min(slope glide, source length / 4)
    voiced_to_hn: float | None = None  # the contour turns unvoiced here, before the candidate ends
    gap: tuple[int, float, float] | None = None  # (syllable, its end, the next syllable's start) over a 0.5 gap


@dataclass(frozen=True)
class SyllableView:
    index: int
    text: str
    lyric: str
    sounds: str
    start_hn: float
    length_hn: float
    contour: tuple[float | None, ...]


@dataclass(frozen=True)
class PhraseEvidence:
    index: int
    phrase_id: str
    line_text: str
    phrase_count: int
    start_s: float
    end_s: float
    half_note_s: float
    step_cents: float
    syllables: tuple[SyllableView, ...]
    candidates: tuple[Candidate, ...]
    join_steps: float | None
    join_glide_ms: int | None
    join_gap_hn: float | None
    patterns: tuple[str, ...]
    slope_glide_ms: int | None = None  # the hymn's slope glide G
    join_expect_ms: int | None = None  # min(G, previous phrase's last note length in ms / 4)
    step_rough: bool = False  # the step node measured none in any section: step_cents is `hymn_rough_step`


def _times(data: InterpreterInput) -> dict[int, object]:
    return {t.syllable_index: t for t in data.syllable_times.syllables}


def _track_end(data: InterpreterInput) -> float:
    return len(data.pitch_track.f0_hz) * data.pitch_track.hop_s


def phrase_windows(data: InterpreterInput) -> tuple[PhraseWindow, ...]:
    """D3: phrase p{k+1} is text line k, from its first syllable's start to the next line's."""
    times = _times(data)
    lines = data.text.lines
    for line in lines:
        for i in range(line.first_syllable, line.last_syllable + 1):
            if i not in times:
                raise _error(f"syllable {i} has no syllable time")
    windows = []
    for k, line in enumerate(lines):
        start = times[line.first_syllable].start_s
        if k + 1 < len(lines):
            end = times[lines[k + 1].first_syllable].start_s
        else:
            end = max(_track_end(data), times[line.last_syllable].end_s)
        windows.append(PhraseWindow(k, f"p{k + 1}", line.first_syllable, line.last_syllable, start, end))
    return tuple(windows)


def _section_at(sections, t: float, usable=lambda s: True):
    usable_sections = [s for s in sections if usable(s)]
    for s in usable_sections:
        if s.start_s <= t < s.end_s:
            return s
    return min(usable_sections, key=lambda s: max(s.start_s - t, t - s.end_s, 0.0)) if usable_sections else None


def hymn_rough_step(data: InterpreterInput) -> float | None:
    """A rough step, for a hymn whose step node measured none in any section: the step node's own likelihood
    (`step_size.step.table`) over every interval between adjacent held notes of the hymn, at its best candidate on
    the whole grid, without the node's guards (the fewest moves, the cluster guess, the grid's edge, the median
    move). It is fitted to the hymn's own moves, so it stays relative. None when no interval is a move (at least
    `MOVE_MIN_CENTS`), as in a hymn sung on one level: nothing then can put its pitch in steps.

    Fresh hymn 5732 has 6 moves, too few for the node (8), and this gives 177.9 c for a true 177.2. As if the node
    had measured nothing, it is within 10% of the true step on 249 of the 250 cached synthetic hymns 4000-4049,
    5200-5299 and 5700-5799 (the node itself: 243); the one miss, 4029, is twice the step."""
    starts, cents = held_pitches(data.pitch_track, data.note_starts)
    d = intervals(starts, cents, -math.inf, math.inf)
    if not (d >= step_config.MOVE_MIN_CENTS).any():
        return None
    return float(candidate_steps()[int(np.argmax(step_table(d).sum(axis=0)))])


def _lookups(data: InterpreterInput, window: PhraseWindow, rough: float | None = None) -> tuple[float, float]:
    """The window's half note and step: the step of the step section it sits in, or of the nearest one with a step,
    or `rough` when no section has one."""
    middle = (window.start_s + window.end_s) / 2
    unit = _section_at(data.pulse_unit.sections, middle)
    if unit is None:
        raise _error("no pulse section")
    step = _section_at(data.step_size.sections, middle, lambda s: s.step_cents is not None)
    if step is None:
        if rough is None:
            raise _error("no step size in any section")
        return unit.half_note_s, rough
    containing = _section_at(data.step_size.sections, middle)
    if containing is not None and containing.step_cents is not None:
        step = containing
    return unit.half_note_s, step.step_cents


@dataclass
class _Raw:
    kind: str
    start_s: float
    end_s: float
    syllable: int | None
    cause: str
    confidence: float
    cents: float | None = None
    vibrato_cents: float | None = None


def _cents(hz: float) -> float:
    return 1200 * math.log2(hz)


def _frames(data: InterpreterInput, start_s: float, end_s: float):
    """(time, cents-or-None) for the frames whose time lies in [start_s, end_s)."""
    hop = data.pitch_track.hop_s
    f0 = data.pitch_track.f0_hz
    first = max(0, math.ceil(start_s / hop - 1e-9))
    last = min(len(f0), math.ceil(end_s / hop - 1e-9))
    return [(i * hop, None if f0[i] is None else _cents(f0[i])) for i in range(first, last)]


def _fine_frames(data: InterpreterInput, start_s: float, end_s: float):
    """(time, cents-or-None) every GLIDE_STEP_S, the track read as straight lines between neighbouring frames.

    A slide of a few tens of ms spans only a few frames of the pitch track, so counting frames would quantise its time to
    the hop. A sample is unvoiced when either frame beside it is. (Drawing a line across one or two unvoiced frames
    measured slightly worse: 10720 against 10729 of 12787 slots.)
    """
    hop = data.pitch_track.hop_s
    f0 = data.pitch_track.f0_hz
    out = []
    for k in range(max(0, math.ceil((end_s - start_s) / config.GLIDE_STEP_S - 1e-9))):
        t = start_s + k * config.GLIDE_STEP_S
        i = math.floor(t / hop + 1e-9)
        if i < 0 or i + 1 >= len(f0):
            continue
        a, b = f0[i], f0[i + 1]
        w = t / hop - i
        out.append((t, None if a is None or b is None else (1 - w) * _cents(a) + w * _cents(b)))
    return out


def _pitch(data: InterpreterInput, raw: _Raw) -> float | None:
    length = raw.end_s - raw.start_s
    lo = raw.start_s + length * (1 - config.MID_SHARE) / 2
    hi = raw.end_s - length * (1 - config.MID_SHARE) / 2
    voiced = [c for _, c in _frames(data, lo, hi) if c is not None]
    return statistics.median(voiced) if len(voiced) >= config.MIN_VOICED_FRAMES else None


def _vibrato(data: InterpreterInput, raw: _Raw) -> float | None:
    length = raw.end_s - raw.start_s
    for v in data.pitch_track.vibrato:
        overlap = min(v.end_s, raw.end_s) - max(v.start_s, raw.start_s)
        if overlap >= config.VIBRATO_OVERLAP * length:
            return v.width_cents
    return None


def _glide_ms(data: InterpreterInput, a: _Raw, b: _Raw, step_cents: float) -> int | None:
    """Milliseconds the pitch spends in the middle half of the move from a to b, to better than the track's hop."""
    if a.cents is None or b.cents is None or abs(b.cents - a.cents) / step_cents < config.SAME_STEPS:
        return None
    p25, p75 = sorted((a.cents + 0.25 * (b.cents - a.cents), a.cents + 0.75 * (b.cents - a.cents)))
    frames = _fine_frames(data, a.start_s, b.start_s + config.GLIDE_LOOKAHEAD_S)

    def in_band(c: float | None, r: _Raw) -> bool:
        return c is not None and r.vibrato_cents is not None and abs(c - r.cents) <= r.vibrato_cents / 2 + 0.1 * step_cents

    # a vibrato note's swing reaches into the middle of the move, so count only the time after the pitch has left
    # a's vibrato band for good and before it first enters b's
    left = max((k for k, (_, c) in enumerate(frames) if in_band(c, a)), default=-1)
    entered = next((k for k, (_, c) in enumerate(frames) if k > left and in_band(c, b)), len(frames))
    step_ms = config.GLIDE_STEP_S * 1000
    if a.vibrato_cents is None and b.vibrato_cents is None:
        return round(sum(1 for _, c in frames if c is not None and p25 < c < p75) * step_ms)
    # the bands hide part of the middle half, so scale the time between them to the whole middle half
    reach = abs(b.cents - a.cents)
    margin = 0.1 * step_cents
    edge_a, edge_b = (r.cents + sign * (r.vibrato_cents / 2 + margin if r.vibrato_cents is not None else 0)
                      for r, sign in ((a, 1 if b.cents > a.cents else -1), (b, -1 if b.cents > a.cents else 1)))
    hidden = abs(edge_a - a.cents) + abs(edge_b - b.cents)
    if reach <= hidden:
        return None  # the vibrato bands cover the whole move: nothing to measure
    lo, hi = sorted((edge_a, edge_b))
    between = sum(1 for _, c in frames[left + 1:entered] if c is not None and lo < c < hi)
    return round(between * step_ms * 0.5 / ((reach - hidden) / reach)) if between else 0


def _raw_candidates(data: InterpreterInput, window: PhraseWindow) -> list[_Raw]:
    times = _times(data)
    starts: list[_Raw] = []
    have = set()
    in_a_line = {i for line in data.text.lines for i in range(line.first_syllable, line.last_syllable + 1)}
    for n in data.note_starts.notes:
        # a note belongs to the window of its own syllable, so a start a few ms off a syllable time stays put
        if n.syllable_index in in_a_line:
            mine = window.first_syllable <= n.syllable_index <= window.last_syllable
        else:
            mine = window.start_s - TIME_TOLERANCE_S <= n.start_s < window.end_s - TIME_TOLERANCE_S
        if mine:
            starts.append(_Raw("note", max(n.start_s, window.start_s), window.end_s, n.syllable_index,
                               n.cause, n.confidence))
            have.add(n.syllable_index)
    for i in range(window.first_syllable, window.last_syllable + 1):
        if i not in have:
            starts.append(_Raw("note", times[i].start_s, window.end_s, i, "added", 0.0))
    breaths = [b for b in data.note_starts.breaths if window.start_s - 1e-9 <= b.start_s < window.end_s]
    for b in breaths:
        starts.append(_Raw("pause", b.start_s, min(b.end_s, window.end_s), None, "breath", 1.0))
    starts.sort(key=lambda r: r.start_s)
    out = []
    for k, raw in enumerate(starts):
        end = starts[k + 1].start_s if k + 1 < len(starts) else window.end_s
        if raw.kind == "note":
            raw.end_s = min(end, window.end_s)
        else:
            raw.end_s = min(raw.end_s, end)
        out.append(raw)
    return [r for r in out if r.end_s > r.start_s]


def _slope_moves(cands: Iterable[Candidate]):
    """(source, candidate, after_pause) for each candidate that moves from an earlier pitched note."""
    source: Candidate | None = None
    paused = False
    for c in cands:
        if c.kind == "pause":
            paused = True
            continue
        if c.steps is None:
            continue
        if source is not None and c.move_steps is not None:
            yield source, c, paused
        source = c
        paused = False


def hymn_slope_glide(rows: Iterable[Sequence[Candidate]]) -> int | None:
    """G: the 75th percentile of the glide over the moves the hymn specifies, in whole ms.

    Specified moves are between two notes with no vibrato, with no pause between, of at least SAME_STEPS and with a
    measured glide.
    """
    glides = [c.glide_ms for row in rows for source, c, paused in _slope_moves(row)
              if not paused and c.glide_ms is not None and source.vibrato_steps is None and c.vibrato_steps is None
              and abs(c.move_steps) >= config.SAME_STEPS]
    if not glides:
        return None
    g = glides[0] if len(glides) == 1 else statistics.quantiles(glides, n=4, method="inclusive")[2]
    return int(round(g))


def add_expect(cands: Sequence[Candidate], half_note_s: float, slope_glide: int | None) -> tuple[Candidate, ...]:
    """E = min(G, source length in ms / 4) for each move that has a glide and follows a note directly."""
    expect = {}
    if slope_glide is not None:
        for source, c, paused in _slope_moves(cands):
            if not paused and c.glide_ms is not None:
                expect[c.number] = round(min(slope_glide, source.length_hn * half_note_s * 1000 / 4))
    return tuple(replace(c, expect_ms=expect.get(c.number)) for c in cands)


VOICED_TAIL_HN = 0.5  # an unvoiced tail shorter than this is not worth a line
GAP_HN = 0.5  # a syllable that ends more than this before the next one starts leaves an unsung gap


def _inside(cand: Candidate, syllables: Sequence[SyllableView]) -> list[tuple[float, float | None]]:
    """(time in half notes, steps or None) for each contour sample that falls inside the candidate."""
    end = cand.start_hn + cand.length_hn
    return [(t, v) for s in syllables for j, v in enumerate(s.contour)
            if cand.start_hn <= (t := s.start_hn + (j + 0.5) * config.SAMPLE_HALF_NOTES) < end]


def add_annotations(cands: Sequence[Candidate], syllables: Sequence[SyllableView]) -> tuple[Candidate, ...]:
    """Facts about a candidate's own span, from the contour and the syllable times. The list itself stays as it is."""
    gaps: dict[int, tuple[int, float, float]] = {}
    for a, b in zip(syllables, syllables[1:]):
        end = a.start_hn + a.length_hn
        if b.start_hn - end > GAP_HN + 1e-9:
            carrier = next((c for c in cands if c.kind == "note" and c.start_hn < end - 1e-9
                            and end <= c.start_hn + c.length_hn + 1e-9), None)
            if carrier is not None:
                gaps[carrier.number] = (a.index, end, b.start_hn)
    out = []
    for c in cands:
        voiced_to = None
        if c.kind == "note":
            samples = _inside(c, syllables)
            voiced = [(t, v) for t, v in samples if v is not None]
            tail = 0
            while tail < len(samples) and samples[len(samples) - 1 - tail][1] is None:
                tail += 1
            if voiced and tail * config.SAMPLE_HALF_NOTES >= VOICED_TAIL_HN - 1e-9:
                voiced_to = samples[len(samples) - tail][0] - config.SAMPLE_HALF_NOTES / 2
        out.append(replace(c, voiced_to_hn=voiced_to, gap=gaps.get(c.number)))
    return tuple(out)


def hymn_evidence(data: InterpreterInput) -> tuple[PhraseEvidence, ...]:
    rough = None
    if all(s.step_cents is None for s in data.step_size.sections):
        rough = hymn_rough_step(data)
        if rough is None:
            raise _error("no step size in any section, and no move between held notes to fit a rough one from")
    windows = phrase_windows(data)
    sounds = {s.syllable_index: s for s in data.sounds.syllables}
    for line in data.text.lines:
        for i in range(line.first_syllable, line.last_syllable + 1):
            if i not in sounds:
                raise _error(f"syllable {i} has no sounds")
    times = _times(data)
    syllables = {s.index: s for s in data.text.syllables}

    built = []  # (window, hn, step, raws, reference)
    for window in windows:
        hn, step = _lookups(data, window, rough)
        raws = _raw_candidates(data, window)
        for r in raws:
            if r.kind == "note":
                r.cents = _pitch(data, r)
                r.vibrato_cents = _vibrato(data, r)
        pitched = [r.cents for r in raws if r.cents is not None]
        built.append((window, hn, step, raws, min(pitched) if pitched else None))

    # candidate rows for every phrase first, so patterns can be named across phrases
    rows: list[list[Candidate]] = []
    for window, hn, step, raws, ref in built:
        seen: set[int] = set()
        cands = []
        previous: _Raw | None = None
        for number, r in enumerate(raws, 1):
            lyric = None
            if r.kind == "note" and r.syllable is not None and r.syllable not in seen \
                    and window.first_syllable <= r.syllable <= window.last_syllable:
                seen.add(r.syllable)
                lyric = lyric_form(syllables[r.syllable].text, sounds[r.syllable])
            steps = move = glide = vib = None
            if r.kind == "note":
                if r.cents is not None and ref is not None:
                    steps = round((r.cents - ref) / step, 1)
                if r.vibrato_cents is not None:
                    vib = round(r.vibrato_cents / step, 1)
                if previous is not None and r.cents is not None and previous.cents is not None:
                    raw_move = (r.cents - previous.cents) / step
                    move = round(raw_move, 1) + 0.0
                    glide = _glide_ms(data, previous, r, step)
                if r.cents is not None:
                    previous = r
            cands.append(Candidate(number, r.kind, (r.start_s - window.start_s) / hn, (r.end_s - r.start_s) / hn,
                                   r.syllable if lyric is not None else None, lyric, steps, move, glide, vib,
                                   r.cause, r.confidence))
        rows.append(cands)

    slope_glide = hymn_slope_glide(rows)
    rows = [list(add_expect(cands, hn, slope_glide)) for (_, hn, _, _, _), cands in zip(built, rows)]

    # label spans by phrase and candidate number, for patterns
    def labels(span) -> list[str]:
        hits: dict[str, list[int]] = {}
        for window, _, _, raws, _ in built:
            for number, r in enumerate(raws, 1):
                if span.start_s - 0.05 <= r.start_s < span.end_s:
                    hits.setdefault(window.phrase_id, []).append(number)
        return [f"{pid} n{ns[0]}" + (f"–n{ns[-1]}" if ns[-1] != ns[0] else "") for pid, ns in hits.items()]

    pattern_lines: list[tuple[set[str], str]] = []
    for p in data.patterns.patterns:
        parts = [label for span in p.occurrences for label in labels(span)]
        touched = {label.split()[0] for label in parts}
        pattern_lines.append((touched, f"pattern {p.pattern_id} ({p.kind}, {p.seed}, score {p.score:.2f}): "
                              + "; ".join(parts)))

    result = []
    previous_last: _Raw | None = None  # the previous phrase's last note candidate, if it has a pitch
    for k, ((window, hn, step, raws, ref), cands) in enumerate(zip(built, rows)):
        line = data.text.lines[k]
        views = []
        for i in range(line.first_syllable, line.last_syllable + 1):
            t = times[i]
            end = min(t.end_s, window.end_s)
            sample_s = config.SAMPLE_HALF_NOTES * hn
            n = int((end - t.start_s) / sample_s + 1e-6)
            contour = []
            hop = data.pitch_track.hop_s
            for j in range(n):
                idx = round((t.start_s + (j + 0.5) * sample_s) / hop)
                f0 = data.pitch_track.f0_hz[idx] if 0 <= idx < len(data.pitch_track.f0_hz) else None
                contour.append(None if f0 is None or ref is None else round((_cents(f0) - ref) / step, 1))
            views.append(SyllableView(
                i, syllables[i].text, lyric_form(syllables[i].text, sounds[i]), " ".join(sounds[i].sounds),
                (t.start_s - window.start_s) / hn, (end - t.start_s) / hn, tuple(contour)))
        join_steps = join_glide = join_gap = join_expect = None
        notes = [r for r in raws if r.kind == "note"]
        first = notes[0] if notes else None
        if previous_last is not None and previous_last.cents is not None \
                and first is not None and first.cents is not None:
            join_steps = round((first.cents - previous_last.cents) / step, 1) + 0.0
            join_glide = _glide_ms(data, previous_last, first, step)
            join_gap = max(0.0, (first.start_s - previous_last.end_s) / hn)
            if join_glide is not None and slope_glide is not None:
                join_expect = round(min(slope_glide, (previous_last.end_s - previous_last.start_s) * 1000 / 4))
        previous_last = notes[-1] if notes else None
        cands = add_annotations(cands, views)
        result.append(PhraseEvidence(
            k, window.phrase_id, line.text, len(windows), window.start_s, window.end_s, hn, step,
            tuple(views), tuple(cands), join_steps, join_glide, join_gap,
            tuple(text for touched, text in pattern_lines if window.phrase_id in touched), slope_glide, join_expect,
            rough is not None))
    return tuple(result)


def _f(x: float | None, none: str = "-") -> str:
    return none if x is None else f"{x:.1f}"


def evidence_text(ev: PhraseEvidence) -> str:
    out = [f"Phrase {ev.phrase_id}, line {ev.index + 1} of {ev.phrase_count}: {ev.line_text}",
           "Lengths and offsets are in half notes; pitch is in steps above this phrase's lowest note; "
           "glide is the milliseconds a move spends in its middle half.",
           *(["Step: the step node measured none in this hymn; one step here was estimated from the whole hymn's "
              "moves and may be off by a factor of 2, so prefer one level for ordinary moves."]
             if ev.step_rough else []),
           "Syllables:"]
    for s in ev.syllables:
        out.append(f"  s{s.index} {s.lyric}: sounds {s.sounds}; at {_f(s.start_hn)}, length {_f(s.length_hn)}")
    out.append("Contour per syllable, every 0.25 half notes (· unvoiced):")
    for s in ev.syllables:
        out.append(f"  s{s.index}: " + " ".join("·" if v is None else f"{v:.1f}" for v in s.contour))
    out.append("Slope glide in this hymn: " + ("none measured." if ev.slope_glide_ms is None
                                                 else f"about {ev.slope_glide_ms} ms."))
    out.append("Candidates (n, kind, at, length, steps, move, glide ms, vibrato steps, cause, confidence, lyric):")
    for c in ev.candidates:
        glide = "-" if c.glide_ms is None else str(c.glide_ms)
        if c.expect_ms is not None:
            glide += f" (expect {c.expect_ms})"
        out.append(f"  n{c.number} {c.kind} at {_f(c.start_hn)} length {_f(c.length_hn)} steps {_f(c.steps)} "
                   f"move {_f(c.move_steps)} glide {glide} vibrato {_f(c.vibrato_steps)} cause {c.cause} "
                   f"confidence {c.confidence:.2f}" + (f" lyric {c.lyric}" if c.lyric else ""))
        if c.voiced_to_hn is not None:
            out.append(f"    voiced to {_f(c.voiced_to_hn)}, then ·")
        if c.gap is not None:
            out.append(f"    s{c.gap[0]} ends at {_f(c.gap[1])}; nothing sung until {_f(c.gap[2])}")
    if ev.join_steps is None:
        out.append("Join from the previous phrase: none measured")
    else:
        glide = "-" if ev.join_glide_ms is None else str(ev.join_glide_ms)
        if ev.join_expect_ms is not None:
            glide += f" (expect {ev.join_expect_ms})"
        out.append(f"Join from the previous phrase's last note: {_f(ev.join_steps)} steps, glide {glide}, "
                   f"gap {_f(ev.join_gap_hn)} half notes")
    out.append("Patterns:" + ("" if ev.patterns else " none"))
    out.extend(f"  {p}" for p in ev.patterns)
    return "\n".join(out)
