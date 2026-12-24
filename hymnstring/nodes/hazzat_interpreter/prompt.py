"""What the interpreter sends Claude: the system prompt (`prompt.md`), the answer schema, and the user message for one
phrase, which carries its evidence, the hymn so far, library lines and any earlier tries.

The system prompt holds what is the same on every call; the user message holds only the phrase's own evidence and
history, and is a pure function of the request, so a recorded answer replays."""

from dataclasses import dataclass
from pathlib import Path

from hymnstring.contracts import LibraryEntry
from hymnstring.contracts.judgement import PhraseString
from hymnstring.library.reviewers import is_stand_in
from hymnstring.nodes.hazzat_interpreter.evidence import PhraseEvidence, evidence_text
from hymnstring.nodes.round_trip_check import MISMATCH, RESOLUTION

SYSTEM = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")

SCHEMA = {
    "type": "object",
    "properties": {"notation": {"type": "string", "minLength": 1}, "reason": {"type": "string"}},
    "required": ["notation", "reason"],
    "additionalProperties": False,
}

STAND_IN_FIX = "stand-in correction (not a cantor)"
CANTOR_FIX = "cantor correction"
STAND_IN_APPROVAL = "stand-in approval (not a cantor)"
CANTOR_APPROVAL = "cantor approval"
DOUBTS = "Doubts about the step and pulse measurements (not faults in your string):"
# report notes that say nothing about the step or pulse: the check's fixed resolution, and a syllable mismatch that
# the try's own `text:` error already names
_NOT_DOUBTS = frozenset({RESOLUTION, MISMATCH})


@dataclass(frozen=True)
class Try:
    """One answer for a phrase: as written (canonical when it parsed), whether it parsed and passed, its errors, and
    the round-trip check's caveats on the phrase and notes on the report."""

    notation: str
    parsed: bool
    passed: bool
    errors: tuple[str, ...]
    caveats: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class PhraseRequest:
    """Everything one call is about: the phrase's evidence, the accepted phrases before it, its earlier tries, and
    library lines from `library_lines`."""

    evidence: PhraseEvidence
    so_far: tuple[PhraseString, ...]
    tries: tuple[Try, ...]
    library: tuple[str, ...]


def library_lines(entry: LibraryEntry | None, phrase_id: str) -> tuple[str, ...]:
    """The latest library string's phrase with this id, then each cantor correction of this phrase as
    `before → after (comment)`. Empty with no entry."""
    if entry is None:
        return ()
    lines = []
    for string in reversed(entry.strings):
        phrase = next((p for p in string.phrases if p.phrase_id == phrase_id), None)
        if phrase is not None:
            lines.append(f"earlier string: {phrase.phrase_id} {phrase.direction}: {phrase.notation}")
            break
    for fix in entry.corrections:
        if fix.phrase_id == phrase_id:
            comment = f" ({fix.comment.strip()})" if fix.comment.strip() else ""
            label = STAND_IN_FIX if is_stand_in(fix.reviewer) else CANTOR_FIX
            lines.append(f"{label}: {fix.before} → {fix.after}{comment}")
    return tuple(lines)


def fix_afters(entry: LibraryEntry | None, phrase_id: str) -> tuple[str, ...]:
    """The `after` of each correction of this phrase, in library order. Empty with no entry."""
    if entry is None:
        return ()
    return tuple(fix.after for fix in entry.corrections if fix.phrase_id == phrase_id)


def reviewed(entry: LibraryEntry | None, phrase_id: str, recording: str | None) -> tuple[str, str] | None:
    """(notation, label) of what a reviewer settled for this phrase on this recording: the last correction made on it,
    else the last approval. None with no entry or recording, or when nothing matches."""
    if entry is None or recording is None:
        return None
    for fix in reversed(entry.corrections):
        if fix.phrase_id == phrase_id and fix.recording == recording:
            return fix.after, STAND_IN_FIX if is_stand_in(fix.reviewer) else CANTOR_FIX
    for approval in reversed(entry.approvals):
        if approval.phrase_id == phrase_id and approval.recording == recording:
            return approval.notation, STAND_IN_APPROVAL if is_stand_in(approval.reviewer) else CANTOR_APPROVAL
    return None


def _try_text(number: int, attempt: Try) -> str:
    written = attempt.notation.replace("\n", "\\n")  # a raw answer over two lines stays on its line
    lines = [f"Try {number} wrote: `{written}`"]
    if attempt.passed:
        lines.append("It passed.")
    elif attempt.errors:
        lines.append("It failed the round-trip check:" if attempt.parsed
                     else "It was refused before the round-trip check:")
        lines.extend(f"- {error}" for error in attempt.errors)
    return "\n".join(lines)


def user_message(request: PhraseRequest) -> str:
    """The evidence, the hymn so far, the library lines, each earlier try with its errors, the last try's doubts,
    then the task, joined by blank lines."""
    parts = [evidence_text(request.evidence)]
    if request.so_far:
        parts.append("\n".join(["Hymn so far:", *(f"{p.phrase_id} {p.direction}: {p.notation}"
                                                  for p in request.so_far)]))
    else:
        parts.append("This is the first phrase.")
    if request.library:
        parts.append("\n".join(request.library))
    parts.extend(_try_text(n, attempt) for n, attempt in enumerate(request.tries, 1))
    if request.tries:
        last = request.tries[-1]
        doubts = [d for d in (*last.caveats, *last.notes) if d not in _NOT_DOUBTS]
        if doubts:
            parts.append("\n".join([DOUBTS, *(f"- {doubt}" for doubt in doubts)]))
    parts.append(f"Write phrase {request.evidence.phrase_id}.")
    return "\n\n".join(parts)
