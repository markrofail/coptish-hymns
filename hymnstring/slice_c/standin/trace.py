"""Tracing a stand-in correction to the node that caused it (D11). Stand-in, not a cantor: the reference is a
stand-in reading, and a node is blamed only by the fixed rules below, never by judgement.

Each syllable of a corrected phrase whose token slice differs from the reference's is checked against the node
outputs in `BLAME_ORDER`; the first check that fires blames the syllable, and the phrase's `caused_by` is the node
blamed for the most differing tokens (ties go upstream). Times are used only to match a reference bead to a node's
note start or to find the section that holds a syllable; no level or length is ever turned into a pitch or a tempo.
"""

import json
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from hymnstring.contracts import (
    HymnString,
    NoteStarts,
    PitchTrack,
    PreparedText,
    PulseUnit,
    ReviewRecord,
    StepSize,
    SyllableTimes,
)
from hymnstring.nodes.hazzat_interpreter.score import Token, matched_pairs
from hymnstring.slice_c.standin.readings import STAND_IN, Event, PhraseReading, syllable_tokens
from hymnstring.slice_c.standin.settle import MATCH_S, RATIO, Settled

BLAME_ORDER = ("lyric_aligner", "pitch_contour", "note_onsets", "pulse_unit", "step_size", "hazzat_interpreter")
ALIGNER_S = 0.25
MIN_VOICED = 3
MIDDLE = 0.6
_EPS = 1e-9
_BEAD_KINDS = ("note", "vibrato", "fast")


class TraceError(ValueError):
    """A run folder or a file in it cannot be used for tracing."""


@dataclass(frozen=True)
class RunFiles:
    folder: Path
    interpreter: str
    text: PreparedText
    track: PitchTrack
    times: SyllableTimes
    notes: NoteStarts
    pulse: PulseUnit
    step: StepSize
    string: HymnString


def stage_file_of(node: str, interpreter: str) -> str:
    return f"{interpreter}/hazzat_interpreter.out.json" if node == "hazzat_interpreter" else f"{node}.out.json"


def load_run(run: Path, interpreter: str = "claude") -> RunFiles:
    """The stage files of one run folder. A missing or bad file is a TraceError naming it."""
    run = Path(run)

    def read(name: str, model):
        try:
            return model.model_validate_json((run / name).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise TraceError(f"cannot read {run / name}: {error}") from None

    return RunFiles(
        folder=run, interpreter=interpreter, text=read("text_prep.out.json", PreparedText),
        track=read("pitch_contour.out.json", PitchTrack), times=read("lyric_aligner.out.json", SyllableTimes),
        notes=read("note_onsets.out.json", NoteStarts), pulse=read("pulse_unit.out.json", PulseUnit),
        step=read("step_size.out.json", StepSize),
        string=read(stage_file_of("hazzat_interpreter", interpreter), HymnString))


@dataclass(frozen=True)
class Check:
    node: str
    fired: bool
    stage_file: str  # relative to the run folder
    chain: object
    reference: object
    tolerance: object
    skipped: str | None = None  # why the check could not be made (no reference start); it never fires then

    def to_json(self) -> dict:
        return {"node": self.node, "fired": self.fired, "stage_file": self.stage_file, "chain": self.chain,
                "reference": self.reference, "tolerance": self.tolerance, "skipped": self.skipped}

    @staticmethod
    def from_json(data: dict) -> "Check":
        return Check(data["node"], data["fired"], data["stage_file"], data["chain"], data["reference"],
                     data["tolerance"], data.get("skipped"))


@dataclass(frozen=True)
class SyllableTrace:
    syllable: int
    node: str
    differing_tokens: int
    checks: tuple[Check, ...]

    def to_json(self) -> dict:
        return {"syllable": self.syllable, "node": self.node, "differing_tokens": self.differing_tokens,
                "checks": [c.to_json() for c in self.checks]}

    @staticmethod
    def from_json(data: dict) -> "SyllableTrace":
        return SyllableTrace(data["syllable"], data["node"], data["differing_tokens"],
                             tuple(Check.from_json(c) for c in data["checks"]))


@dataclass(frozen=True)
class Trace:
    phrase_id: str
    caused_by: str
    syllables: tuple[SyllableTrace, ...]

    def to_json(self) -> dict:
        return {"phrase_id": self.phrase_id, "caused_by": self.caused_by,
                "syllables": [s.to_json() for s in self.syllables]}

    @staticmethod
    def from_json(data: dict) -> "Trace":
        return Trace(data["phrase_id"], data["caused_by"], tuple(SyllableTrace.from_json(s) for s in data["syllables"]))


# -- the reference, by syllable


def reference_slices(reading: PhraseReading, first_syllable: int) -> dict[int, tuple[Token, ...]]:
    """The reading's tokens split by syllable, the way `syllable_tokens` splits a notation: a move belongs to the note
    after it, a pause to the current syllable. Concatenated, they equal `settle.reading_tokens`."""
    count = Counter(e.group for e in reading.events if e.kind == "fast")
    slices: dict[int, list[Token]] = {}
    tagged: list[tuple[int, Token]] = []
    current: int | None = None
    level: int | None = None
    after_pause = False
    for e in reading.events:
        if e.syllable is not None:
            current = e.syllable
        here = first_syllable if current is None else current
        if e.kind == "pause":
            if tagged and tagged[-1][1][0] == "pause":
                tagged[-1] = (tagged[-1][0], ("pause", tagged[-1][1][1] + e.length))
            else:
                tagged.append((here, ("pause", Fraction(e.length))))
            after_pause = True
            continue
        if level is not None and e.level != level:
            tagged.append((here, ("move", False if after_pause else e.abrupt, e.level - level)))
        level = e.level
        if e.kind == "fast":
            length = Fraction(reading.groups[e.group], count[e.group])
            tagged.append((here, ("note" if length.denominator == 1 else "fast", length)))
        else:
            tagged.append((here, (e.kind, Fraction(e.length))))
        after_pause = False
    for syllable, token in tagged:
        slices.setdefault(syllable, []).append(token)
    return {s: tuple(tokens) for s, tokens in slices.items()}


def reference_notes(reading: PhraseReading, first_syllable: int) -> dict[int, list[tuple[float, float]]]:
    """Per syllable, the spans of the reference's beads that are not pauses: from the bead's start to the next event's
    start, the last event ending at its start plus its length in half notes (a fast bead: its group's length over the
    group's beads)."""
    count = Counter(e.group for e in reading.events if e.kind == "fast")
    half = reading.half_note_s
    out: dict[int, list[tuple[float, float]]] = {}
    current: int | None = None
    for i, e in enumerate(reading.events):
        if e.syllable is not None:
            current = e.syllable
        if e.kind == "pause" or e.start_s is None:
            continue
        if i + 1 < len(reading.events) and reading.events[i + 1].start_s is not None:
            end = reading.events[i + 1].start_s
        else:
            length = reading.groups[e.group] / count[e.group] if e.kind == "fast" else e.length
            end = e.start_s + length * half
        out.setdefault(first_syllable if current is None else current, []).append((e.start_s, end))
    return out


# -- the checks


def _section_at(sections, t: float):
    for section in sections:
        if section.start_s <= t < section.end_s:
            return section
    return min(sections, key=lambda s: max(s.start_s - t, t - s.end_s, 0.0))


def _within(value: float, centre: float) -> bool:
    return centre / RATIO - _EPS <= value <= centre * RATIO + _EPS


def _beads(tokens: Sequence[Token]) -> int:
    return sum(1 for t in tokens if t[0] in _BEAD_KINDS)


def _lengths(tokens: Sequence[Token]) -> Counter:
    return Counter((t[0], t[1]) for t in tokens if t[0] != "move")


def _moves(tokens: Sequence[Token]) -> list:
    """The sizes of the moves. An abrupt mark is not the step's business, so it is left out."""
    return [t[2] for t in tokens if t[0] == "move"]


def _start_of(run: RunFiles, starts: Sequence[float | None], s: int) -> float | None:
    if s < len(starts) and starts[s] is not None:
        return float(starts[s])
    time = next((t for t in run.times.syllables if t.syllable_index == s), None)
    return None if time is None else time.start_s


def _time_of(run: RunFiles, s: int) -> float | None:
    time = next((t for t in run.times.syllables if t.syllable_index == s), None)
    return None if time is None else time.start_s


def _aligner_check(run: RunFiles, starts: Sequence[float | None], s: int) -> Check:
    chain, ref, fired = [], [], False
    for index in (s, s + 1):
        c = _time_of(run, index)
        r = float(starts[index]) if index < len(starts) and starts[index] is not None else None
        if index == s + 1 and (c is None or r is None):
            c = r = None  # the next syllable need not exist
        chain.append(c)
        ref.append(r)
        if c is not None and r is not None and abs(c - r) > ALIGNER_S + _EPS:
            fired = True
    missing = [i for i, r in zip((s, s + 1), ref) if r is None and (i == s or _time_of(run, i) is not None)]
    skipped = None if not missing else (
        f"skipped: no reference start for syllable {', '.join(map(str, missing))} "
        f"(untapped), so an aligner fault there is not detected")
    return Check("lyric_aligner", fired, "lyric_aligner.out.json", chain, ref, ALIGNER_S, skipped)


def _pitch_check(run: RunFiles, notes: list[tuple[float, float]]) -> Check:
    hop = run.track.hop_s
    lowest: int | None = None
    for start, end in notes:
        lo, hi = start + (1 - MIDDLE) / 2 * (end - start), start + (1 + MIDDLE) / 2 * (end - start)
        voiced = sum(1 for i, f0 in enumerate(run.track.f0_hz) if f0 is not None and lo - _EPS <= i * hop < hi - _EPS)
        lowest = voiced if lowest is None else min(lowest, voiced)
    return Check("pitch_contour", lowest is not None and lowest < MIN_VOICED, "pitch_contour.out.json", lowest,
                 MIN_VOICED, {"middle": MIDDLE, "min_voiced_frames": MIN_VOICED})


def _onset_check(run: RunFiles, s: int, notes: list[tuple[float, float]], c: Sequence[Token],
                 r: Sequence[Token]) -> Check:
    onsets = [n.start_s for n in run.notes.notes if n.syllable_index == s]
    beads = [start for start, _ in notes]
    pairs = sorted((abs(o - b), i, j) for i, o in enumerate(onsets) for j, b in enumerate(beads)
                   if abs(o - b) <= MATCH_S + _EPS)
    used_o: set[int] = set()
    used_b: set[int] = set()
    for _, i, j in pairs:
        if i not in used_o and j not in used_b:
            used_o.add(i)
            used_b.add(j)
    missed, extra = len(beads) - len(used_b), len(onsets) - len(used_o)
    mine, theirs = _beads(c), _beads(r)
    fired = (missed > 0 and mine < theirs) or (extra > 0 and mine > theirs)
    return Check("note_onsets", fired, "note_onsets.out.json",
                 {"tokens": mine, "onsets": len(onsets), "unmatched_onsets": extra},
                 {"tokens": theirs, "beads": len(beads), "unmatched_beads": missed}, MATCH_S)


def _pulse_check(run: RunFiles, reference: PhraseReading, t: float | None, c: Sequence[Token],
                 r: Sequence[Token]) -> Check:
    differ = _lengths(c) != _lengths(r)
    half = None if t is None else _section_at(run.pulse.sections, t).half_note_s
    fired = differ and half is not None and not _within(half, reference.half_note_s)
    return Check("pulse_unit", fired, "pulse_unit.out.json", {"half_note_s": half, "lengths_differ": differ},
                 reference.half_note_s, RATIO)


def _step_check(run: RunFiles, reference: PhraseReading, t: float | None, c: Sequence[Token],
                r: Sequence[Token]) -> Check:
    differ = _moves(c) != _moves(r)
    step = None if t is None else _section_at(run.step.sections, t).step_cents
    fired = differ and t is not None and (step is None or not _within(step, reference.step_cents))
    return Check("step_size", fired, "step_size.out.json", {"step_cents": step, "moves_differ": differ},
                 reference.step_cents, RATIO)


def trace_phrase(run: RunFiles, phrase_id: str, reference: PhraseReading, starts: Sequence[float | None]) -> Trace:
    """D11 for one phrase. Every check is recorded for every differing syllable; the syllable's node is the first
    that fired, else `hazzat_interpreter`."""
    line = run.text.lines[int(phrase_id[1:]) - 1]
    notation = next(p.notation for p in run.string.phrases if p.phrase_id == phrase_id)
    mine = dict(syllable_tokens(notation, line.first_syllable))
    theirs = reference_slices(reference, line.first_syllable)
    notes = reference_notes(reference, line.first_syllable)
    syllables = []
    for s in range(line.first_syllable, line.last_syllable + 1):
        c, r = mine.get(s, ()), theirs.get(s, ())
        if c == r:
            continue
        t = _start_of(run, starts, s)
        checks = (_aligner_check(run, starts, s), _pitch_check(run, notes.get(s, [])),
                  _onset_check(run, s, notes.get(s, []), c, r), _pulse_check(run, reference, t, c, r),
                  _step_check(run, reference, t, c, r))
        node = next((k.node for k in checks if k.fired), "hazzat_interpreter")
        syllables.append(SyllableTrace(s, node, max(len(c), len(r)) - len(matched_pairs(c, r)), checks))
    weight = {node: 0 for node in BLAME_ORDER}
    for syllable in syllables:
        weight[syllable.node] += syllable.differing_tokens
    caused_by = max(BLAME_ORDER, key=lambda node: (weight[node], -BLAME_ORDER.index(node)))
    return Trace(phrase_id, caused_by if syllables else "hazzat_interpreter", tuple(syllables))


def trace_all(run: RunFiles, settled: dict[str, Settled], starts: Sequence[float | None]) -> tuple[Trace, ...]:
    """A trace for each phrase that was reviewed and not accepted (it has a reference to trace against)."""
    out = []
    for phrase in run.string.phrases:
        s = settled.get(phrase.phrase_id)
        if s is None or s.decided_by == "unreviewed" or s.accepted is not False or s.reference is None:
            continue
        out.append(trace_phrase(run, phrase.phrase_id, s.reference, starts))
    return tuple(out)


def with_causes(records: Sequence[ReviewRecord], traces: Sequence[Trace]) -> tuple[ReviewRecord, ...]:
    """Each record with `caused_by` set from the trace of its phrase (left as it is when it has none)."""
    caused = {t.phrase_id: t.caused_by for t in traces}
    return tuple(r.model_copy(update={"caused_by": caused.get(r.phrase_id, r.caused_by)}) for r in records)


# -- settled.json


def reading_to_json(reading: PhraseReading) -> dict:
    return {"phrase_id": reading.phrase_id, "half_note_s": reading.half_note_s, "step_cents": reading.step_cents,
            "sure": reading.sure, "note": reading.note, "groups": {str(g): n for g, n in reading.groups.items()},
            "events": [{"start_s": e.start_s, "kind": e.kind, "syllable": e.syllable, "level": e.level,
                        "length": e.length, "abrupt": e.abrupt, "group": e.group} for e in reading.events]}


def reading_from_json(data: dict) -> PhraseReading:
    return PhraseReading(data["phrase_id"], tuple(Event(**e) for e in data["events"]),
                         {int(g): n for g, n in data["groups"].items()}, data["half_note_s"], data["step_cents"],
                         data["sure"], data["note"])


def settled_to_json(settled: dict[str, Settled]) -> dict:
    return {pid: {"phrase_id": s.phrase_id, "decided_by": s.decided_by, "accepted": s.accepted,
                  "notation": s.notation, "note": s.note,
                  "reference": None if s.reference is None else reading_to_json(s.reference)}
            for pid, s in settled.items()}


def settled_from_json(data: dict) -> dict[str, Settled]:
    return {pid: Settled(d["phrase_id"], d["decided_by"],
                         None if d["reference"] is None else reading_from_json(d["reference"]),
                         d["notation"], d["accepted"], d["note"]) for pid, d in data.items()}


def labelled(key: str, payload) -> dict:
    """A review file's wrapper: the stand-in label, then the payload. The label is not part of what is compared."""
    return {"label": STAND_IN, key: payload}


def traces_json(traces: Sequence[Trace]) -> list[dict]:
    return json.loads(json.dumps([t.to_json() for t in traces]))

