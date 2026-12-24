"""Patterns, the string itself, and what happens to it afterwards."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from hymnstring.contracts.base import Contract, NonEmpty, OneLine, Positive, Score, Sha256, TimeSpan
from hymnstring.notation import parse_hymn, parse_line, validate, validate_phrase, write_hymn, write_line

FormatVersion = Literal[1]
PhraseId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]  # as in SPEC.md, so one id is one phrase


class Pattern(Contract):
    pattern_id: NonEmpty
    kind: Literal["exact", "near", "rising", "falling"]
    seed: Literal["text", "library", "audio"]
    score: Score
    occurrences: tuple[TimeSpan, ...] = Field(min_length=2)


class Patterns(Contract):
    patterns: tuple[Pattern, ...]


class PhraseString(Contract):
    """One phrase. `notation` is the canonical text form in hymnstring/notation/SPEC.md."""

    phrase_id: PhraseId
    direction: Literal["ltr", "rtl"]
    notation: OneLine


class HymnString(Contract):
    format_version: FormatVersion
    phrases: tuple[PhraseString, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def phrase_ids_are_unique(self) -> Self:
        ids = [phrase.phrase_id for phrase in self.phrases]
        if len(ids) != len(set(ids)):
            raise ValueError("phrase ids must be unique")
        return self

    @property
    def text(self) -> str:
        """The text form: one `id dir: notation` line per phrase."""
        return "\n".join(f"{p.phrase_id} {p.direction}: {p.notation}" for p in self.phrases)

    @model_validator(mode="after")
    def notation_is_canonical_and_valid(self) -> Self:
        text = self.text
        hymn = parse_hymn(text)  # a NotationError is a ValueError, so pydantic reports it
        if write_hymn(hymn) != text:
            raise ValueError("notation must be written in canonical form")
        problems = validate(hymn)
        if problems:
            raise ValueError("invalid notation: " + "; ".join(f"{p.phrase_id} {p.rule}" for p in problems))
        return self


class PhraseCheck(Contract):
    phrase_id: PhraseId
    passed: bool
    pitch_error_cents: float | None = Field(ge=0)
    errors: tuple[NonEmpty, ...]
    caveats: tuple[NonEmpty, ...] = ()  # what was not checked, and why; not a failure

    @model_validator(mode="after")
    def failing_means_having_an_error(self) -> Self:
        if self.passed == bool(self.errors):
            raise ValueError("a phrase fails exactly when it has errors")
        return self


class StepCheck(TimeSpan):
    """The step estimate for a section, and how far the refit moved it (refit minus estimate)."""

    estimated_cents: Positive | None
    drift_cents: float | None

    @model_validator(mode="after")
    def drift_needs_an_estimate(self) -> Self:
        if self.estimated_cents is None and self.drift_cents is not None:
            raise ValueError("drift needs an estimate to drift from")
        return self


class RoundTripReport(Contract):
    steps: tuple[StepCheck, ...]
    phrases: tuple[PhraseCheck, ...]
    notes: tuple[NonEmpty, ...] = ()  # what applies to the whole report


class ReviewRecord(Contract):
    """One cantor fix; caused_by is filled in once it is traced to a node."""

    format_version: FormatVersion
    fingerprint: NonEmpty
    phrase_id: PhraseId
    before: OneLine
    after: OneLine
    comment: str
    reviewer: NonEmpty
    caused_by: NonEmpty | None
    recording: Sha256 | None = None  # the audio file's sha256, when the fix was made on a known recording

    @model_validator(mode="after")
    def a_fix_changes_something(self) -> Self:
        if self.before == self.after:
            raise ValueError("a fix must change the notation")
        return self

    @model_validator(mode="after")
    def both_sides_are_canonical_and_valid(self) -> Self:
        for text in (self.before, self.after):
            line = f"{self.phrase_id} ltr: {text}"
            phrase = parse_line(line)
            if write_line(phrase) != line:
                raise ValueError("before and after must be canonical notation")
            if validate_phrase(phrase):
                raise ValueError("before and after must be valid notation")
        return self


class PhraseApproval(Contract):
    """A reviewer accepted this phrase as written, on this recording."""

    format_version: FormatVersion
    fingerprint: NonEmpty
    phrase_id: PhraseId
    notation: OneLine
    reviewer: NonEmpty
    recording: Sha256

    @model_validator(mode="after")
    def notation_is_canonical_and_valid(self) -> Self:
        line = f"{self.phrase_id} ltr: {self.notation}"
        phrase = parse_line(line)
        if write_line(phrase) != line:
            raise ValueError("notation must be canonical notation")
        if validate_phrase(phrase):
            raise ValueError("notation must be valid notation")
        return self


class LibraryEntry(Contract):
    fingerprint: NonEmpty
    strings: tuple[HymnString, ...]
    corrections: tuple[ReviewRecord, ...]
    approvals: tuple[PhraseApproval, ...] = ()

    @model_validator(mode="after")
    def corrections_belong_to_this_hymn(self) -> Self:
        if any(fix.fingerprint != self.fingerprint for fix in self.corrections):
            raise ValueError("every correction must belong to this hymn")
        if any(approval.fingerprint != self.fingerprint for approval in self.approvals):
            raise ValueError("every approval must belong to this hymn")
        return self


class RenderedPage(Contract):
    html_path: NonEmpty
