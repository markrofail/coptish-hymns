"""The try loop: one phrase at a time, each answer checked before it is accepted.

Per phrase: the writer answers; the answer is cleaned and parsed with the accepted phrases before it (so `#n` motifs
resolve), validated, and its syllables are compared with the text line's (D16). Only then does the round-trip check
run, on the hymn so far. A failing phrase goes back with its errors, caveats and notes, up to `max_tries` times.
"""

import unicodedata
from dataclasses import dataclass
from collections.abc import Sequence
from typing import Protocol

from hymnstring.contracts import HymnString, InterpreterInput, RoundTripInput, RoundTripReport
from hymnstring.contracts.judgement import PhraseString
from hymnstring.contracts.text import SyllableSound
from hymnstring.nodes import round_trip_check
from hymnstring.nodes.hazzat_interpreter import config
from hymnstring.nodes.hazzat_interpreter.baseline import baseline_phrase
from hymnstring.nodes.hazzat_interpreter.evidence import PhraseEvidence, hymn_evidence
from hymnstring.nodes.hazzat_interpreter.lyrics import lyric_flags
from hymnstring.nodes.hazzat_interpreter.prompt import (
    SCHEMA,
    SYSTEM,
    PhraseRequest,
    Try,
    fix_afters,
    library_lines,
    reviewed,
    user_message,
)
from hymnstring.nodes.hazzat_interpreter.score import phrase_tokens
from hymnstring.notation import (
    FlatNote,
    NotationError,
    Syllable,
    parse_hymn,
    parse_line,
    validate,
    walk_chains,
    write_line,
)


class Writer(Protocol):
    def write(self, request: PhraseRequest) -> str: ...


class ClaudeWriter:
    def __init__(self, recorder):
        self.recorder = recorder

    def write(self, request: PhraseRequest) -> str:
        # no `check` (D7): every answer is recorded, and a bad one is an ordinary try. An answer with no notation
        # string is written as nothing, which the parser refuses like any bad answer, so a replay repeats a failed
        # try, not a crash.
        answer = self.recorder.ask_json("interpreter", SYSTEM, user_message(request), SCHEMA)
        notation = answer.get("notation") if isinstance(answer, dict) else None
        return notation if isinstance(notation, str) else ""


class BaselineWriter:
    def write(self, request: PhraseRequest) -> str:
        return baseline_phrase(request.evidence)


def clean_notation(answer: str, phrase_id: str) -> str:
    """Strips whitespace, code fences and backticks, a leading `<id> ltr:` or `<id> rtl:`, and repeated spaces."""
    text = answer.strip()
    if text.startswith("```"):
        text = text[3:]
        first, _, rest = text.partition("\n")
        text = rest if first.strip().isalnum() or not first.strip() else text
        text = text.strip()
        if text.endswith("```"):
            text = text[:-3]
    text = text.strip().strip("`").strip()
    for direction in ("ltr", "rtl"):
        prefix = f"{phrase_id} {direction}:"
        if text.startswith(prefix):
            text = text[len(prefix):].strip()
            break
    if "\n" in text or "\r" in text:
        raise ValueError("write one line only")
    return " ".join(text.split())


@dataclass(frozen=True)
class PhraseResult:
    phrase_id: str
    tries: tuple[Try, ...]
    notation: str
    parsed: bool
    passed: bool
    kept: bool
    reused: str | None = None  # the label of the reviewer's phrase that was written back without a call


@dataclass(frozen=True)
class Interpretation:
    string: HymnString
    phrases: tuple[PhraseResult, ...]


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text)


def _expected(data: InterpreterInput, index: int):
    sound: SyllableSound = data.sounds.syllables[index]
    return (
        _nfc(data.text.syllables[index].text),
        tuple(sorted((f.position, _nfc(f.letter)) for f in sound.silent)),
        tuple(sorted((f.position, _nfc(f.letter)) for f in sound.added)),
    )


def _syllable_problems(hymn, k: int, ev: PhraseEvidence, data: InterpreterInput) -> list[str]:
    written = [
        event.lyric
        for chained in walk_chains(hymn) if chained.index == k
        for event in chained.flat.events
        if isinstance(event, FlatNote) and isinstance(event.lyric, Syllable)
    ]
    if len(written) != len(ev.syllables):
        return [f"text: the phrase writes {len(written)} syllables but the text line has {len(ev.syllables)}: "
                + " ".join(s.lyric for s in ev.syllables)]
    problems = []
    for view, lyric in zip(ev.syllables, written):
        if lyric_flags(lyric) != _expected(data, view.index):
            shown = "".join(p.text if p.mark == "plain" else f"<{'-' if p.mark == 'silent' else '+'}{p.text}>"
                            for p in lyric.parts)
            problems.append(f"text: syllable {view.index} is written `{shown}`; write `{view.lyric}`")
    return problems


def _check_text(answer: str, ev: PhraseEvidence, accepted: list[PhraseString], data: InterpreterInput):
    """(problem, canonical notation): a problem message and None, or None and the canonical notation."""
    try:
        cleaned = clean_notation(answer, ev.phrase_id)
    except ValueError as error:
        return str(error), None
    text = "\n".join([*(f"{p.phrase_id} {p.direction}: {p.notation}" for p in accepted),
                      f"{ev.phrase_id} ltr: {cleaned}"])
    try:
        hymn = parse_hymn(text)
    except NotationError as error:
        return str(error), None
    problems = validate(hymn)
    if problems:
        return "; ".join(p.message for p in problems), None
    problems = _syllable_problems(hymn, ev.index, ev, data)
    if problems:
        return "; ".join(problems), None
    phrase = hymn.phrases[-1]
    return None, write_line(phrase)[len(f"{phrase.phrase_id} {phrase.direction}: "):]


def _round_trip(string: HymnString, k: int, data: InterpreterInput) -> RoundTripReport:
    last = data.text.lines[k].last_syllable
    times = tuple(t for t in data.syllable_times.syllables if t.syllable_index <= last)
    cut = times[-1].end_s if times else 0.0
    text = data.text.model_copy(update={
        "syllables": data.text.syllables[: last + 1], "lines": data.text.lines[: k + 1]})
    cut_times = data.syllable_times.model_copy(update={
        "syllables": times, "catch_all": tuple(s for s in data.syllable_times.catch_all if s.start_s < cut)})
    return round_trip_check.run(RoundTripInput(
        string=string, text=text, pitch_track=data.pitch_track, pulse_unit=data.pulse_unit,
        step_size=data.step_size, syllable_times=cut_times))


def _context(data: InterpreterInput, ev: PhraseEvidence):
    """D12: (the kept phrase or None, the earlier try to show, which does not count)."""
    if data.last_try is None or data.last_report is None:
        return None, ()
    old = next((p for p in data.last_try.phrases if p.phrase_id == ev.phrase_id), None)
    check = next((c for c in data.last_report.phrases if c.phrase_id == ev.phrase_id), None)
    if old is None or check is None:
        return None, ()
    if check.passed:
        return old, ()
    return None, (Try(old.notation, True, False, check.errors, check.caveats, data.last_report.notes),)


def follows_fix(phrase_id: str, notation: str, afters: Sequence[str]) -> bool:
    """Whether the try sounds the same as any saved fix of the phrase (compared as score tokens). A try or fix that
    doesn't parse alone, such as a `#n` motif reference, is not a match."""
    try:
        tokens = phrase_tokens(parse_line(f"{phrase_id} ltr: {notation}"))
        return any(tokens == phrase_tokens(parse_line(f"{phrase_id} ltr: {after}")) for after in afters)
    except NotationError:
        return False


def interpret(data: InterpreterInput, writer: Writer, max_tries: int = config.MAX_TRIES) -> Interpretation:
    evidence = hymn_evidence(data)
    accepted: list[PhraseString] = []
    results: list[PhraseResult] = []
    for k, ev in enumerate(evidence):
        settled = reviewed(data.library, ev.phrase_id, data.recording)
        if settled is not None:
            problem, canonical = _check_text(settled[0], ev, accepted, data)
            if problem is None:
                accepted.append(PhraseString(phrase_id=ev.phrase_id, direction="ltr", notation=canonical))
                check = _round_trip(HymnString(format_version=1, phrases=tuple(accepted)), k, data).phrases[k]
                results.append(PhraseResult(ev.phrase_id, (), canonical, True, check.passed, True, settled[1]))
                continue
        old, context = _context(data, ev)
        if old is not None:
            problem, _ = _check_text(old.notation, ev, accepted, data)
            if problem is None:
                accepted.append(old)
                results.append(PhraseResult(ev.phrase_id, (), old.notation, True, True, True))
                continue
            context = ()
        afters = fix_afters(data.library, ev.phrase_id)
        tries: list[Try] = []
        for _ in range(max_tries):
            request = PhraseRequest(ev, tuple(accepted), (*context, *tries), library_lines(data.library, ev.phrase_id))
            answer = writer.write(request)
            problem, canonical = _check_text(answer, ev, accepted, data)
            if problem is not None:
                tries.append(Try(answer, False, False, (problem,)))
                continue
            string = HymnString(format_version=1, phrases=(
                *accepted, PhraseString(phrase_id=ev.phrase_id, direction="ltr", notation=canonical)))
            report = _round_trip(string, k, data)
            check = report.phrases[k]
            tries.append(Try(canonical, True, check.passed, check.errors, check.caveats, report.notes))
            if check.passed or follows_fix(ev.phrase_id, canonical, afters):
                break
        parsed = [t for t in tries if t.parsed]
        if parsed:
            final, passed = parsed[-1].notation, parsed[-1].passed
        else:
            problem, final = _check_text(baseline_phrase(ev), ev, accepted, data)
            if problem is not None:
                raise RuntimeError(f"the baseline phrase {ev.phrase_id} is invalid: {problem}")
            passed = False
        accepted.append(PhraseString(phrase_id=ev.phrase_id, direction="ltr", notation=final))
        results.append(PhraseResult(ev.phrase_id, tuple(tries), final, bool(parsed), passed, False))
    return Interpretation(HymnString(format_version=1, phrases=tuple(accepted)), tuple(results))
