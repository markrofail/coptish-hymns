"""The audio side: measurements of the recording, never quantised to a scale."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from hymnstring.contracts.base import (
    Contract,
    Index,
    NonEmpty,
    Positive,
    Score,
    Seconds,
    TimeSpan,
    require_counting_up,
    require_in_time_order,
)

SeparationBackend = Literal["bypass", "demucs", "roformer"]


class Recording(Contract):
    path: NonEmpty


class Voice(Contract):
    """What later nodes listen to. When bypassed, `path` is the full mix.

    A separation backend also keeps the accompaniment stem, for cymbal hits.
    """

    path: NonEmpty
    sample_rate_hz: Annotated[int, Field(gt=0)]
    duration_s: Positive
    backend: SeparationBackend
    accompaniment_path: NonEmpty | None

    @model_validator(mode="after")
    def only_separation_leaves_an_accompaniment(self) -> Self:
        if (self.backend == "bypass") != (self.accompaniment_path is None):
            raise ValueError("a separation backend keeps an accompaniment; bypass has none")
        return self


class Vibrato(TimeSpan):
    """width_cents is peak to peak, so a width of 100 swings the pitch 50 cents either side of the note."""

    rate_hz: Positive
    width_cents: Positive


class PitchTrack(Contract):
    """One value per frame; f0 is null where the voice is silent."""

    hop_s: Positive
    f0_hz: tuple[Positive | None, ...]
    confidence: tuple[Score, ...]
    vibrato: tuple[Vibrato, ...]

    @model_validator(mode="after")
    def one_confidence_per_frame(self) -> Self:
        if len(self.f0_hz) != len(self.confidence):
            raise ValueError("f0_hz and confidence must have the same length")
        return self

    @model_validator(mode="after")
    def vibratos_do_not_overlap(self) -> Self:
        require_in_time_order(self.vibrato, "vibratos")
        return self


class PulseSection(TimeSpan):
    """confidence ranks how far to trust half_note_s: by default how well a comb of note lengths at that unit
    explains the section's durations, against a plain log-normal, mapped to [0, 1]. Higher means more likely
    right, but it is not a probability; 0 when the section has too few notes."""

    half_note_s: Positive
    confidence: Score


class PulseUnit(Contract):
    """Lengths are relative within a hymn or a part of it, so each part has its own unit.

    One section by default, split at verse boundaries or long pauses.
    """

    source: Literal["note_durations", "cymbals"]
    sections: tuple[PulseSection, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def sections_do_not_overlap(self) -> Self:
        require_in_time_order(self.sections, "sections")
        return self


class StepSection(TimeSpan):
    """step_cents is null when a section has no stable intervals to measure. confidence ranks how far to trust
    it: the share of the section's moves that land within a quarter step of a whole number of steps, mapped
    from [0.5, 0.9] to [0, 1] (chance gives about 0.5). Higher means more likely right, but it is not a
    probability; 0 when step_cents is null."""

    step_cents: Positive | None
    confidence: Score


class StepSize(Contract):
    """How big one level is, per pulse section, cut further where the step changes. Never a scale degree. Look the step up
    by time: a phrase may straddle two step sections."""

    sections: tuple[StepSection, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def sections_do_not_overlap(self) -> Self:
        require_in_time_order(self.sections, "sections")
        return self


class SyllableTime(TimeSpan):
    syllable_index: Index
    confidence: Score


class SyllableTimes(Contract):
    """catch_all holds the audio that isn't in the text."""

    syllables: tuple[SyllableTime, ...]
    catch_all: tuple[TimeSpan, ...]

    @model_validator(mode="after")
    def syllables_in_order(self) -> Self:
        require_counting_up([time.syllable_index for time in self.syllables], "syllable indices")
        require_in_time_order(self.syllables, "syllables")
        return self


class NoteStart(Contract):
    start_s: Seconds
    syllable_index: Index
    cause: Literal["syllable_start", "pitch_change", "resung"]
    confidence: Score


class NoteStarts(Contract):
    notes: tuple[NoteStart, ...]
    breaths: tuple[TimeSpan, ...]

    @model_validator(mode="after")
    def notes_in_order(self) -> Self:
        for earlier, later in zip(self.notes, self.notes[1:]):
            if later.start_s <= earlier.start_s:
                raise ValueError("notes must be in time order")
            if later.syllable_index < earlier.syllable_index:
                raise ValueError("notes must not go back to an earlier syllable")
        return self

    @model_validator(mode="after")
    def breaths_do_not_overlap(self) -> Self:
        require_in_time_order(self.breaths, "breaths")
        return self
