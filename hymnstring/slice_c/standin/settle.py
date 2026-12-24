"""Settling the stand-in's readings (D9, D10): the pilot bar, unlabelled proposals for reader C, C's decisions,
the reference each phrase gets, the corrections as `ReviewRecord`s and the acceptance figures.

Everything here is labelled `STAND_IN`: a reference settled this way is never a cantor's approval. Levels and
lengths stay relative; a reading's times are used only to match beads between two readings."""

import dataclasses
import hashlib
import json
import random
import shutil
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal

from hymnstring.contracts import HymnString, PreparedText, ReviewRecord, Sounds
from hymnstring.nodes.hazzat_interpreter.score import Token, matched_pairs
from hymnstring.notation import NotationError, parse_hymn, parse_line, validate, write_line
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c.standin.readings import (
    STAND_IN,
    PhraseReading,
    Reading,
    ReadingError,
    chain_reading,
    events_to_notation,
    parse_phrase_reading,
    syllable_tokens,
    tokens_of,
)

MATCH_S = 0.10
PILOT_F1 = 0.80
RATIO = 1.2
PILOT_PHRASES = ("p1", "p2", "p3", "p4")
LABELS = "XYZ"
ADJUDICATOR = Path(__file__).with_name("ADJUDICATOR.md")
_EPS = 1e-9


class SettleError(ValueError):
    """Bad input to a settling step."""


# -- the pilot


def _beads(reading: PhraseReading) -> list[float]:
    return [e.start_s for e in reading.events if e.kind != "pause" and e.start_s is not None]


def note_f1(a: PhraseReading, b: PhraseReading, tolerance_s: float = MATCH_S) -> tuple[int, int, int]:
    """(matched, a's beads, b's beads). Pauses are left out; beads match one to one, nearest pair first."""
    xs, ys = _beads(a), _beads(b)
    pairs = sorted((abs(x - y), i, j) for i, x in enumerate(xs) for j, y in enumerate(ys)
                   if abs(x - y) <= tolerance_s + _EPS)
    used_a: set[int] = set()
    used_b: set[int] = set()
    for _, i, j in pairs:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
    return len(used_a), len(xs), len(ys)


def reading_tokens(reading: PhraseReading) -> tuple[Token, ...]:
    """The audible tokens of a reading: what `tokens_of(events_to_notation(...))` gives, with no text needed."""
    count: dict[int, int] = {}
    for e in reading.events:
        if e.kind == "fast":
            count[e.group] = count.get(e.group, 0) + 1
    tokens: list[Token] = []
    level: int | None = None
    after_pause = False
    for e in reading.events:
        if e.kind == "pause":
            if tokens and tokens[-1][0] == "pause":
                tokens[-1] = ("pause", tokens[-1][1] + e.length)
            else:
                tokens.append(("pause", Fraction(e.length)))
            after_pause = True
            continue
        if level is not None and e.level != level:
            tokens.append(("move", False if after_pause else e.abrupt, e.level - level))
        level = e.level
        if e.kind == "fast":
            length = Fraction(reading.groups[e.group], count[e.group])
            tokens.append(("note" if length.denominator == 1 else "fast", length))
        else:
            tokens.append((e.kind, Fraction(e.length)))
        after_pause = False
    return tuple(tokens)


@dataclass(frozen=True)
class PilotResult:
    f1: float
    unit_ratio: float
    step_ratio: float
    tokens_matched: int
    tokens_slots: int
    passes: bool


def pilot(a: Reading, b: Reading, phrase_ids: Sequence[str] = PILOT_PHRASES) -> PilotResult:
    """Pooled note-start F1 within MATCH_S, the unit and step ratios on p1, and A's tokens against B's (reported
    only). It passes at F1 >= 0.80 and both ratios <= 1.2."""
    if not phrase_ids:
        raise SettleError("the pilot needs at least one phrase")
    for reading in (a, b):
        if missing := [p for p in phrase_ids if p not in reading.phrases]:
            raise SettleError(f"reader {reading.reader} has no reading of {', '.join(missing)}")
    matched = total_a = total_b = tokens_matched = tokens_slots = 0
    for pid in phrase_ids:
        m, na, nb = note_f1(a.phrases[pid], b.phrases[pid])
        matched, total_a, total_b = matched + m, total_a + na, total_b + nb
        ta, tb = reading_tokens(a.phrases[pid]), reading_tokens(b.phrases[pid])
        tokens_matched += len(matched_pairs(ta, tb))
        tokens_slots += max(len(ta), len(tb))
    f1 = 2 * matched / (total_a + total_b) if total_a + total_b else 1.0
    anchor = "p1" if "p1" in phrase_ids else phrase_ids[0]
    pa, pb = a.phrases[anchor], b.phrases[anchor]
    unit = max(pa.half_note_s, pb.half_note_s) / min(pa.half_note_s, pb.half_note_s)
    step = max(pa.step_cents, pb.step_cents) / min(pa.step_cents, pb.step_cents)
    passes = f1 >= PILOT_F1 - _EPS and unit <= RATIO + _EPS and step <= RATIO + _EPS
    return PilotResult(f1, unit, step, tokens_matched, tokens_slots, passes)


# -- proposals


@dataclass(frozen=True)
class Proposal:
    label: str
    sources: frozenset[str]
    notation: str
    reading: PhraseReading | None


def _phrase_ids(chain: HymnString, text: PreparedText) -> list[str]:
    wanted = {f"p{line.index + 1}" for line in text.lines}
    return [p.phrase_id for p in chain.phrases if p.phrase_id in wanted]


def _canonical_text(notation: str, pid: str, text: PreparedText, sounds: Sounds) -> str:
    """Every shown notation goes through this one path, whoever wrote it, so no formatting choice (the grouping of
    fast notes, spacing, bar forms) can tell reader C which proposal holds the chain."""
    return events_to_notation(chain_reading(notation, pid, text), text, sounds)


def _flat_candidates(chain: HymnString, a: Reading, b: Reading, text: PreparedText, sounds: Sounds,
                     pid: str) -> list[tuple[str, str, PhraseReading | None]]:
    """(source, flat notation, reading) for the chain, A and B, in that order. The chain is written the way a
    reading is, so the form gives nothing away."""
    notation = next(p.notation for p in chain.phrases if p.phrase_id == pid)
    out: list[tuple[str, str, PhraseReading | None]] = [
        ("chain", _canonical_text(notation, pid, text, sounds), None)]
    for source, reading in (("A", a), ("B", b)):
        if pid in reading.phrases:
            flat = events_to_notation(reading.phrases[pid], text, sounds)
            out.append((source, _canonical_text(flat, pid, text, sounds), reading.phrases[pid]))
    return out


def proposals(chain: HymnString, a: Reading, b: Reading, text: PreparedText, sounds: Sounds,
              salt: str = "slice-c") -> dict[str, tuple[Proposal, ...]]:
    """Per phrase, the distinct notations (by tokens) of the chain, A and B with their sources merged, labelled X, Y, Z
    in an order seeded by the salt and the phrase id."""
    shown: dict[str, tuple[Proposal, ...]] = {}
    for pid in _phrase_ids(chain, text):
        groups: dict[tuple[Token, ...], tuple[set[str], str, dict[str, PhraseReading | None]]] = {}
        for source, notation, reading in _flat_candidates(chain, a, b, text, sounds, pid):
            sources, _, readings = groups.setdefault(tokens_of(notation), (set(), notation, {}))
            sources.add(source)
            readings[source] = reading
        rows = [(frozenset(sources), notation, readings.get("A") or readings.get("B"))
                for sources, notation, readings in groups.values()]
        random.Random(f"{salt}:{pid}").shuffle(rows)
        shown[pid] = tuple(Proposal(LABELS[i], *row) for i, row in enumerate(rows))
    return shown


def _agree(a: Reading, b: Reading, pid: str) -> bool:
    return pid in a.phrases and pid in b.phrases and reading_tokens(a.phrases[pid]) == reading_tokens(b.phrases[pid])


def write_settling_packet(chain: HymnString, a: Reading, b: Reading, text: PreparedText, sounds: Sounds,
                          packet: Path, out: Path, key: Path, salt: str = "slice-c",
                          only: Collection[str] | None = None) -> dict[str, tuple[Proposal, ...]]:
    """The folder for reader C: the pictures, syllables.json, phrases.json, proposals.json, ADJUDICATOR.md and a
    manifest. Phrases where A and B agree are left out. The key (label to sources) goes to `key`, which must lie
    outside `out`. With `only`, proposals.json and the copied phrase pictures cover just those phrases (each must be
    one A and B disagree on); the key still covers every phrase shown. Returns the proposals shown (all of them)."""
    packet, out, key = Path(packet), Path(out), Path(key)
    if out.resolve() == packet.resolve():
        raise SettleError("the settling packet must be a new folder, not the reading packet")
    if key.resolve().is_relative_to(out.resolve()):
        raise SettleError(f"the key {key} lies inside the settling packet {out}: C must not be able to read it")
    for name in ("syllables.json", "phrases.json"):
        if not (packet / name).is_file():
            raise SettleError(f"the reading packet {packet} has no {name}")
    everything = proposals(chain, a, b, text, sounds, salt)
    agreed = {pid for pid in everything if _agree(a, b, pid)}
    shown = {pid: rows for pid, rows in everything.items() if pid not in agreed}
    if only is not None and (stray := sorted(set(only) - set(shown))):
        raise SettleError(f"only: {', '.join(stray)} is not a phrase A and B disagree on")
    asked = shown if only is None else {pid: rows for pid, rows in shown.items() if pid in only}
    out.mkdir(parents=True, exist_ok=True)
    names = ["syllables.json", "phrases.json"]
    names += sorted(p.name for p in packet.glob("phrase-*") if p.suffix in (".png", ".svg")
                    and (only is None or p.stem.removeprefix("phrase-") in only))
    for name in names:
        shutil.copyfile(packet / name, out / name)
    write_json(out / "proposals.json", {pid: [{"label": p.label, "notation": p.notation}
                                              for p in sorted(rows, key=lambda p: p.label)]
                                        for pid, rows in asked.items()})
    shutil.copyfile(ADJUDICATOR, out / "ADJUDICATOR.md")
    names += ["proposals.json", "ADJUDICATOR.md"]
    write_json(out / "manifest.json", {
        "label": STAND_IN, "excludes": "who wrote which proposal",
        "files": {n: hashlib.sha256((out / n).read_bytes()).hexdigest() for n in sorted(names)}})
    write_json(key, settling_key(shown))
    return shown


def settling_key(shown: dict[str, tuple[Proposal, ...]]) -> dict:
    """The answer key: for each phrase and label, who wrote the proposal and its notation. Never shown to C."""
    return {pid: {p.label: {"sources": sorted(p.sources), "notation": p.notation} for p in rows}
            for pid, rows in shown.items()}


def read_key(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SettleError(f"cannot read the key {path}: {error}") from None
    if not isinstance(data, dict):
        raise SettleError(f"the key {path} must be an object of phrase id to labels")
    return data


def check_key(key: dict, shown: dict[str, tuple[Proposal, ...]], a: Reading, b: Reading) -> None:
    """Refuses unless the proposals recomputed now are exactly the ones C saw: the same phrases, labels, sources and
    notations. A changed reader file (or chain) after the packet was written would otherwise move the labels."""
    now = settling_key({pid: rows for pid, rows in shown.items() if not _agree(a, b, pid)})
    for pid in sorted({*key, *now}, key=lambda x: (len(x), x)):
        if key.get(pid) != now.get(pid):
            raise SettleError(f"phrase {pid}: the proposals now differ from the ones C was shown (the key written "
                              "with the settling packet no longer matches the chain, A and B): rebuild the packet")


# -- decisions


@dataclass(frozen=True)
class Decision:
    choice: str
    reading: PhraseReading | None
    note: str


def read_decisions(paths: Sequence[Path], text: PreparedText, shown: dict[str, tuple[Proposal, ...]]
                   ) -> dict[str, Decision]:
    """Reader C's files merged: a shown label, `own` or `none` for each phrase that was shown."""
    out: dict[str, Decision] = {}
    for path in map(Path, paths):
        where = path.name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise ReadingError(f"{where}: cannot read the file: {error}") from None
        entries = data.get("decisions") if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise ReadingError(f"{where}: decisions must be a list")
        for entry in entries:
            if not isinstance(entry, dict):
                raise ReadingError(f"{where}: a decision must be an object")
            pid, choice = entry.get("phrase_id"), entry.get("choice")
            if pid not in shown:
                raise ReadingError(f"{where}: phrase {pid} was not shown to C (it was settled by agreement)")
            if pid in out:
                raise ReadingError(f"{where}: phrase {pid} is already decided in an earlier file or part")
            note = str(entry.get("note") or "")
            labels = [p.label for p in shown[pid]]
            if choice == "own":
                reading = parse_phrase_reading(entry, text, half_note_s=entry.get("half_note_s"),
                                               step_cents=entry.get("step_cents"), where=where)
                out[pid] = Decision("own", reading, note)
            elif choice == "none" or choice in labels:
                out[pid] = Decision(choice, None, note)
            else:
                raise ReadingError(f"{where}: phrase {pid}: choice {choice!r} is not a label shown "
                                   f"({', '.join(labels)}), own or none")
    if missing := [pid for pid in shown if pid not in out]:
        raise ReadingError(f"no decision for phrase {', '.join(missing)}")
    return out


# -- settling


@dataclass(frozen=True)
class Settled:
    phrase_id: str
    decided_by: Literal["agreement", "adjudicator", "unreviewed"]
    reference: PhraseReading | None
    notation: str | None
    accepted: bool | None
    note: str


def settle(chain: HymnString, a: Reading, b: Reading, shown: dict[str, tuple[Proposal, ...]],
           decisions: dict[str, Decision], text: PreparedText, sounds: Sounds, *, key: dict) -> dict[str, Settled]:
    """The reference for each phrase: A's reading when A and B agree, else reader C's choice. A phrase is accepted
    when the reference's tokens equal the chain's. C's labels are resolved only if `key` (written by
    `settle-packet`) matches the proposals as recomputed now, else a SettleError names the phrase. A phrase with no
    decision is unreviewed here; `read_decisions` is the strict check for C's files."""
    check_key(key, shown, a, b)
    out: dict[str, Settled] = {}
    for pid in _phrase_ids(chain, text):
        chain_tokens = tokens_of(next(p.notation for p in chain.phrases if p.phrase_id == pid))
        if _agree(a, b, pid):
            reading = a.phrases[pid]
            notation = _canonical_text(events_to_notation(reading, text, sounds), pid, text, sounds)
            out[pid] = Settled(pid, "agreement", reading, notation, tokens_of(notation) == chain_tokens, "")
            continue
        decision = decisions.get(pid)
        if decision is None or decision.choice == "none":
            out[pid] = Settled(pid, "unreviewed", None, None, None, decision.note if decision else "")
            continue
        if decision.choice == "own":
            notation = _canonical_text(events_to_notation(decision.reading, text, sounds), pid, text, sounds)
            out[pid] = Settled(pid, "adjudicator", decision.reading, notation,
                               tokens_of(notation) == chain_tokens, decision.note)
            continue
        proposal = next((p for p in shown.get(pid, ()) if p.label == decision.choice), None)
        if proposal is None:
            raise SettleError(f"phrase {pid}: choice {decision.choice!r} is not a label that was shown")
        accepted = "chain" in proposal.sources or tokens_of(proposal.notation) == chain_tokens
        out[pid] = Settled(pid, "adjudicator", proposal.reading, proposal.notation, accepted, decision.note)
    return out


# -- corrections, acceptance, the string


def _with_join(chain_notation: str, pid: str, direction: str, notation: str) -> str:
    join = parse_line(f"{pid} {direction}: {chain_notation}").join
    phrase = dataclasses.replace(parse_line(f"{pid} {direction}: {notation}"), join=join)
    return write_line(phrase).removeprefix(f"{pid} {direction}: ")


def corrections(chain: HymnString, settled: dict[str, Settled], text: PreparedText) -> tuple[ReviewRecord, ...]:
    """One `ReviewRecord` per phrase whose reference differs from the chain (D10), reviewer `STAND_IN`, `caused_by`
    None. `after` is the chain's join followed by the reference's flat notation."""
    fixes = []
    for phrase in chain.phrases:
        s = settled.get(phrase.phrase_id)
        if s is None or s.accepted is not False or s.notation is None:
            continue
        comment = ("stand-in: readers A and B agree" if s.decided_by == "agreement"
                   else f"stand-in: {s.note or 'reader C chose a different reading'}")
        fixes.append(ReviewRecord(
            format_version=1, fingerprint=text.fingerprint, phrase_id=phrase.phrase_id, before=phrase.notation,
            after=_with_join(phrase.notation, phrase.phrase_id, phrase.direction, s.notation), comment=comment,
            reviewer=STAND_IN, caused_by=None))
    return tuple(fixes)


@dataclass(frozen=True)
class Acceptance:
    phrases_accepted: int
    phrases_reviewed: int
    syllables_accepted: int
    syllables_reviewed: int
    tokens_matched: int
    tokens_slots: int


def acceptance(chain: HymnString, settled: dict[str, Settled], text: PreparedText) -> Acceptance:
    """Counts over the phrases that have a reference. A syllable is accepted when its tokens equal the reference's."""
    phrases_ok = phrases = syll_ok = syll = matched = slots = 0
    for phrase in chain.phrases:
        s = settled.get(phrase.phrase_id)
        if s is None or s.accepted is None or s.notation is None:
            continue
        line = text.lines[int(phrase.phrase_id[1:]) - 1]
        phrases += 1
        phrases_ok += bool(s.accepted)
        mine = dict(syllable_tokens(phrase.notation, line.first_syllable))
        theirs = dict(syllable_tokens(s.notation, line.first_syllable))
        for index in range(line.first_syllable, line.last_syllable + 1):
            syll += 1
            syll_ok += mine.get(index, ()) == theirs.get(index, ())
        written, true = tokens_of(phrase.notation), tokens_of(s.notation)
        matched += len(matched_pairs(written, true))
        slots += max(len(written), len(true))
    return Acceptance(phrases_ok, phrases, syll_ok, syll, matched, slots)


def stand_in_string(chain: HymnString, settled: dict[str, Settled]) -> tuple[HymnString | None, str]:
    """The chain with each corrected phrase replaced by the reference (the chain's join kept), or None and why it is
    not a valid string. Reported only: it is the round trip's first real reference, not cantor-approved."""
    lines = []
    for phrase in chain.phrases:
        s = settled.get(phrase.phrase_id)
        notation = phrase.notation
        if s is not None and s.accepted is False and s.notation is not None:
            notation = _with_join(phrase.notation, phrase.phrase_id, phrase.direction, s.notation)
        lines.append(f"{phrase.phrase_id} {phrase.direction}: {notation}")
    try:
        hymn = parse_hymn("\n".join(lines))
    except NotationError as error:
        return None, str(error)
    if problems := validate(hymn):
        return None, "; ".join(f"{p.phrase_id} {p.rule}: {p.message}" for p in problems)
    return HymnString.model_validate({"format_version": chain.format_version, "phrases": [
        {"phrase_id": p.phrase_id, "direction": p.direction,
         "notation": line.split(": ", 1)[1]} for p, line in zip(chain.phrases, lines)]}), ""
