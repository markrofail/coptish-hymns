"""Slice D's Done-when and the honesty figures (D1, D4, D8), recomputed from the run and review folders. Stand-in, not
a cantor: nothing here is a cantor's approval."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from hymnstring.contracts import HymnString, LibraryEntry, PreparedText, RoundTripReport
from hymnstring.library import is_stand_in
from hymnstring.nodes.hazzat_interpreter.prompt import CANTOR_APPROVAL, CANTOR_FIX, STAND_IN_APPROVAL, STAND_IN_FIX, fix_afters
from hymnstring.nodes.hazzat_interpreter.score import matched_pairs
from hymnstring.slice_c.standin.readings import STAND_IN, Reading, parse_phrase_reading, tokens_of
from hymnstring.slice_c.standin.settle import Settled, acceptance, corrections, reading_tokens
from hymnstring.slice_c.standin.trace import settled_from_json
from hymnstring.slice_d.folders import SliceDError
from hymnstring.slice_d.reuse import _entries

EVIDENCE = ("text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner", "note_onsets",
            "pulse_unit", "step_size", "pattern_miner")
CIRCULARITY = ("Same recording, same stand-in: the saved fixes are the references reader C chose, so this gain is an "
               "upper bound, not evidence that fixes carry to another recording.")


@dataclass(frozen=True)
class RunCount:
    phrases: int
    corrected: int
    unreviewed: int
    syllables: int
    syllables_accepted: int
    tokens_matched: int
    tokens_slots: int

    @property
    def not_accepted(self) -> int:
        return self.corrected + self.unreviewed

    @property
    def syllables_not_accepted(self) -> int:
        return self.syllables - self.syllables_accepted


def _read(path: Path, what: str):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SliceDError(f"{path}: cannot read {what}: {' '.join(str(error).split())}") from None


def _chain_and_text(run: Path, interpreter: str) -> tuple[HymnString, PreparedText]:
    try:
        return (HymnString.model_validate_json((Path(run) / interpreter / "hazzat_interpreter.out.json")
                                               .read_text(encoding="utf-8")),
                PreparedText.model_validate_json((Path(run) / "text_prep.out.json").read_text(encoding="utf-8")))
    except (OSError, ValidationError) as error:
        raise SliceDError(f"{run}: cannot read the run's string or text: {' '.join(str(error).split())}") from None


def _settled(review: Path) -> dict[str, Settled]:
    data = _read(Path(review) / "settled.json", "the settled phrases")
    if not isinstance(data, dict) or data.get("label") != STAND_IN or "phrases" not in data:
        raise SliceDError(f"{review / 'settled.json'}: not labelled {STAND_IN!r} with a 'phrases' field")
    try:
        settled = settled_from_json(data["phrases"])
    except (KeyError, TypeError, ValueError) as error:
        raise SliceDError(f"{review / 'settled.json'}: bad file: {error!r}") from None
    for pid, s in settled.items():
        if s.accepted is not None and s.notation is None:
            raise SliceDError(f"{review / 'settled.json'}: phrase {pid} has a verdict but no notation")
    return settled


def _status(s: Settled | None) -> str:
    return "unreviewed" if s is None or s.accepted is None else ("accepted" if s.accepted else "corrected")


def count_run(run: Path, review: Path, interpreter: str = "claude") -> RunCount:
    chain, text = _chain_and_text(run, interpreter)
    settled = _settled(review)
    stored = _read(Path(review) / "corrections.json", "the corrections")
    if not isinstance(stored, list):
        raise SliceDError(f"{review / 'corrections.json'}: must be a list")
    made = corrections(chain, settled, text)
    if len(made) != len(stored):
        raise SliceDError(f"{review / 'corrections.json'} holds {len(stored)} corrections but settled.json implies "
                          f"{len(made)}")
    keyed = [(e.get("phrase_id"), e.get("before"), e.get("after")) if isinstance(e, dict) else None for e in stored]
    if keyed != [(r.phrase_id, r.before, r.after) for r in made]:
        raise SliceDError(f"{review / 'corrections.json'} does not match the corrections settled.json implies "
                          "for this run (a review of another run?)")
    got = acceptance(chain, settled, text)
    unreviewed = sum(1 for p in chain.phrases if _status(settled.get(p.phrase_id)) == "unreviewed")
    syllables = sum(line.last_syllable - line.first_syllable + 1 for line in text.lines)
    return RunCount(len(chain.phrases), len(stored), unreviewed, syllables, got.syllables_accepted,
                    got.tokens_matched, got.tokens_slots)


def evidence_differences(run1: Path, run2: Path, interpreter: str = "claude") -> list[str]:
    run1, run2 = Path(run1), Path(run2)
    found = []
    for stage in EVIDENCE:
        name = f"{stage}.out.json"
        try:
            same = (run1 / name).read_bytes() == (run2 / name).read_bytes()
        except OSError:
            same = False
        if not same:
            found.append(stage)
    given = []
    for run in (run1, run2):
        data = _read(run / interpreter / "hazzat_interpreter.in.json", "the interpreter input")
        if not isinstance(data, dict):
            raise SliceDError(f"{run}: the interpreter input is not an object")
        given.append(data)
    first, second = given[0].get("library"), given[1].get("library")
    skip = ("library", "recording")
    if {k: v for k, v in given[0].items() if k not in skip} != {k: v for k, v in given[1].items() if k not in skip}:
        found.append("interpreter input differs beyond the library")
    named = given[1].get("recording")
    if named is not None:
        try:
            digest = (run1 / "audio.sha256").read_text(encoding="utf-8").strip()
        except OSError:
            digest = None
        if digest is None or not re.fullmatch(r"[0-9a-f]{64}", digest):
            found.append("run 1's audio.sha256 is missing or not a sha256")
        elif named != digest:
            found.append("run 2's recording is not run 1's audio.sha256")
    if first is not None:
        found.append("run 1 read a library")
    fixes = second.get("corrections", []) if isinstance(second, dict) else []
    if not any(isinstance(f, dict) and is_stand_in(str(f.get("reviewer", ""))) for f in fixes):
        found.append("run 2 read no stand-in fix")
    return found


def names_recording(run: Path, interpreter: str = "claude") -> bool:
    data = _read(Path(run) / interpreter / "hazzat_interpreter.in.json", "the interpreter input")
    return isinstance(data, dict) and data.get("recording") is not None


def reuse_counts(run: Path, interpreter: str = "claude", *, required: bool = False) -> tuple[int, int, int] | None:
    """(phrases, written back from a reviewer's fix, written back from an approval) from the run's summary.json, by
    each row's "reused" label (a row without one, as in an older run, counts 0). None without a summary."""
    path = Path(run) / interpreter / "summary.json"
    if not path.is_file():
        if required:
            raise SliceDError(f"{path}: missing, but the run names a recording so reuse must be counted")
        return None
    rows = _read(path, "the summary").get("phrases")
    if not isinstance(rows, list):
        raise SliceDError(f"{path}: no 'phrases' list")
    labels = [r.get("reused") if isinstance(r, dict) else None for r in rows]
    return (len(rows), sum(x in (STAND_IN_FIX, CANTOR_FIX) for x in labels),
            sum(x in (STAND_IN_APPROVAL, CANTOR_APPROVAL) for x in labels))


@dataclass(frozen=True)
class PhraseRow:
    phrase_id: str
    run1: str
    run2: str
    copies_fix: bool | None
    reused: bool
    asked: bool = False  # reader C settled it in run 2 (decided_by adjudicator) and its decision was not reused


def phrase_rows(run1: Path, review1: Path, run2: Path, review2: Path, entry: LibraryEntry | None,
                reused: Sequence[str], interpreter: str = "claude") -> tuple[PhraseRow, ...]:
    chain1, _ = _chain_and_text(run1, interpreter)
    chain2, _ = _chain_and_text(run2, interpreter)
    s1, s2 = _settled(review1), _settled(review2)
    notation2 = {p.phrase_id: p.notation for p in chain2.phrases}
    rows = []
    for phrase in chain1.phrases:
        pid = phrase.phrase_id
        if pid not in notation2:
            raise SliceDError(f"{pid}: run 2's string has no such phrase")
        afters = fix_afters(entry, pid)
        copies = None if not afters else tokens_of(notation2[pid]) in {tokens_of(a) for a in afters}
        was_reused = pid in set(reused)
        later = s2.get(pid)
        rows.append(PhraseRow(pid, _status(s1.get(pid)), _status(later), copies, was_reused,
                              later is not None and later.decided_by == "adjudicator" and not was_reused))
    return tuple(rows)


@dataclass(frozen=True)
class Agreement:
    matched: int
    slots: int


def held_out(run1: Path, run2: Path, d: Reading, a: Reading, b: Reading,
             interpreter: str = "claude") -> dict[str, Agreement]:
    """Pooled over the phrases D read: each source's tokens against D's reading."""
    chains = {"run 1": {p.phrase_id: tokens_of(p.notation) for p in _chain_and_text(run1, interpreter)[0].phrases},
              "run 2": {p.phrase_id: tokens_of(p.notation) for p in _chain_and_text(run2, interpreter)[0].phrases},
              "A": {pid: reading_tokens(r) for pid, r in a.phrases.items()},
              "B": {pid: reading_tokens(r) for pid, r in b.phrases.items()}}
    out = {}
    for name, tokens in chains.items():
        matched = slots = 0
        for pid, reading in d.phrases.items():
            if pid not in tokens:
                raise SliceDError(f"{pid}: reader D read it but {name} has no such phrase")
            mine, theirs = tokens[pid], reading_tokens(reading)
            matched += len(matched_pairs(mine, theirs))
            slots += max(len(mine), len(theirs))
        out[name] = Agreement(matched, slots)
    return out


def retest(old_files: Sequence[Path], new_files: Sequence[Path], text: PreparedText) -> tuple[int, int]:
    """(same, asked): over the phrases C was asked again, how many choices are the same as in the first asking."""
    old, new = _entries(old_files), _entries(new_files)
    same = 0
    for pid, entry in new.items():
        before = old.get(pid)
        if before is None:
            raise SliceDError(f"{pid}: C was asked again about it but the old decision files have no entry for it")
        a, b = before.get("choice"), entry.get("choice")
        if a != b:
            continue
        if a == "own":
            try:
                ra, rb = (parse_phrase_reading(e, text, half_note_s=e.get("half_note_s"),
                                               step_cents=e.get("step_cents"), where=pid) for e in (before, entry))
            except ValueError as error:
                raise SliceDError(f"{pid}: cannot read C's own reading: {error}") from None
            same += reading_tokens(ra) == reading_tokens(rb)
        else:
            same += 1
    return same, len(new)


@dataclass(frozen=True)
class DoneWhen:
    run1: RunCount
    run2: RunCount
    evidence: tuple[str, ...]

    @property
    def holds(self) -> bool:
        return (not self.evidence and self.run2.not_accepted < self.run1.not_accepted
                and self.run2.syllables_not_accepted <= self.run1.syllables_not_accepted)


def report_lines(done: DoneWhen, rows: Sequence[PhraseRow], held: dict[str, Agreement] | None = None,
                 retest: tuple[int, int] | None = None,
                 round_trip: tuple[int, int, int] | None = None,
                 reuse: tuple[int, int, int] | None = None) -> list[str]:
    r1, r2 = done.run1, done.run2
    lines = [f"Slice D Done-when (stand-in, not a cantor): {'HOLDS' if done.holds else 'DOES NOT HOLD'}",
             f"label: {STAND_IN}",
             f"phrases not accepted (corrected + unreviewed): run 1 {r1.not_accepted} of {r1.phrases} → run 2 "
             f"{r2.not_accepted} of {r2.phrases}; syllables not accepted: run 1 {r1.syllables_not_accepted} of "
             f"{r1.syllables} → run 2 {r2.syllables_not_accepted} of {r2.syllables} "
             f"(bar: fewer phrases, no more syllables)",
             f"tokens matched / slots: run 1 {r1.tokens_matched}/{r1.tokens_slots}, "
             f"run 2 {r2.tokens_matched}/{r2.tokens_slots}"]
    lines.append("evidence check: " + ("passes (every evidence stage identical; only the library differs)"
                                        if not done.evidence else "FAILS, the comparison is void: "
                                        + "; ".join(done.evidence)))
    new = [r for r in rows if r.run1 != "accepted" and r.run2 == "accepted"]
    fixed = [r for r in new if r.copies_fix is not None]
    copies = [r.phrase_id for r in fixed if r.copies_fix]
    lines.append(f"copy share: {len(copies)} of {len(fixed)} newly accepted phrases that had a saved fix copy it "
                 f"exactly" + (f" ({' '.join(copies)})" if copies else "")
                 + f"; newly accepted phrases without a saved fix: {len(new) - len(fixed)}")
    if reuse is None:
        lines.append("reused from the library without a call (same recording): not given (no summary.json)")
    else:
        lines.append(f"reused from the library without a call (same recording): {reuse[1] + reuse[2]} of {reuse[0]} "
                     f"phrases (corrections {reuse[1]}, approvals {reuse[2]})")
    harm = [r.phrase_id for r in rows if r.run1 == "accepted" and r.run2 == "corrected"]
    lines.append(f"accepted in run 1 but corrected in run 2: {len(harm)}" + (f" ({' '.join(harm)})" if harm else ""))
    reused = sum(r.reused for r in rows)
    asked = sum(r.asked for r in rows)
    lines.append(f"reader C's decisions reused {reused}, asked {asked} (asked = settled by C in run 2, not reused; "
                 f"the other {len(rows) - reused - asked} phrases were settled by A and B agreeing or left unreviewed)")
    lines.append("C's retest: not run" if retest is None else
                 f"C's retest (noise floor): same choice on {retest[0]} of {retest[1]} phrases asked again")
    if held is None:
        lines.append("held-out reader D: not run")
    else:
        parts = [f"{k} {held[k].matched}/{held[k].slots}" for k in ("run 1", "run 2", "A", "B") if k in held]
        lines.append("held-out reader D, tokens matched / slots against D: " + ", ".join(parts)
                     + " (A and B are the ceiling)")
    if round_trip is None:
        lines.append("round trip: not given")
    else:
        lines.append(f"round trip: run 1 {round_trip[0]}/{round_trip[2]} pass, run 2 {round_trip[1]}/{round_trip[2]} pass")
    lines.append(CIRCULARITY)
    return lines


def round_trip_passed(run: Path, interpreter: str = "claude") -> tuple[int, int]:
    try:
        report = RoundTripReport.model_validate_json((Path(run) / interpreter / "round_trip_check.out.json")
                                                     .read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise SliceDError(f"{run}: cannot read the round-trip report: {' '.join(str(error).split())}") from None
    return sum(1 for p in report.phrases if p.passed), len(report.phrases)
