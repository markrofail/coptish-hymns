"""Validates a cantor's fix to one phrase and writes it in canonical form. No I/O."""

import re

from pydantic import ValidationError

from hymnstring.contracts.judgement import HymnString, PhraseString, ReviewRecord
from hymnstring.contracts.text import PreparedText
from hymnstring.notation import NotationError, parse_hymn, validate, write_hymn

_LINE = re.compile(r"(\S+) (ltr|rtl): (.*)", re.DOTALL)


class FixRefused(Exception):
    """The fix was not saved. The message is the reason, safe to show the cantor."""


def apply_fix(
    string: HymnString,
    text: PreparedText,
    *,
    phrase_id: str,
    after: str,
    comment: str,
    reviewer: str,
) -> tuple[HymnString, ReviewRecord]:
    """The hymn string with one phrase replaced, and the record of the change.

    Hazzat signs and stray spaces are accepted; what is stored is the writer's canonical ASCII."""
    current = next((p for p in string.phrases if p.phrase_id == phrase_id), None)
    if current is None:
        raise FixRefused(f"there is no phrase {phrase_id!r} in this hymn")
    after = after.strip()
    if not after:
        raise FixRefused("the fix is empty")
    if "\n" in after or "\r" in after:
        raise FixRefused("a fix is one line: the notation of this phrase only")

    lines = [
        f"{p.phrase_id} {p.direction}: {after if p.phrase_id == phrase_id else p.notation}" for p in string.phrases
    ]
    try:
        hymn = parse_hymn("\n".join(lines))
    except NotationError as error:
        raise FixRefused(str(error)) from error
    problems = validate(hymn)
    if problems:
        raise FixRefused("invalid notation: " + "; ".join(f"{p.phrase_id} {p.rule}: {p.message}" for p in problems))

    phrases = []
    for line in write_hymn(hymn).split("\n"):
        match = _LINE.fullmatch(line)
        assert match is not None, line  # the writer's own output
        phrases.append(PhraseString(phrase_id=match[1], direction=match[2], notation=match[3]))  # type: ignore[arg-type]
    new = HymnString(format_version=string.format_version, phrases=tuple(phrases))
    canonical = next(p.notation for p in new.phrases if p.phrase_id == phrase_id)
    if canonical == current.notation:
        raise FixRefused("the fix does not change the notation")

    try:
        record = ReviewRecord(
            format_version=1,
            fingerprint=text.fingerprint,
            phrase_id=phrase_id,
            before=current.notation,
            after=canonical,
            comment=comment,
            reviewer=reviewer,
            caused_by=None,
        )
    except ValidationError as error:
        raise FixRefused(
            f"phrase {phrase_id} cannot be saved as a fix because it depends on another line "
            "(for example it copies a motif from an earlier phrase). Write the motif out in full "
            f"or fix the earlier phrase too. Detail: {error.errors()[0]['msg']}"
        ) from error
    return new, record
