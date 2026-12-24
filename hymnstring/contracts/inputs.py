"""Inputs for nodes with several incoming edges. A node takes one JSON document."""

from typing import Self

from pydantic import model_validator

from hymnstring.contracts.audio import (
    NoteStarts,
    PitchTrack,
    PulseUnit,
    Recording,
    SeparationBackend,
    StepSize,
    SyllableTimes,
    Voice,
)
from hymnstring.contracts.base import Contract, NonEmpty, Sha256
from hymnstring.contracts.judgement import HymnString, LibraryEntry, Patterns, RoundTripReport
from hymnstring.contracts.text import PreparedText, Sounds


class SeparationInput(Contract):
    """`backend` is the setting that chooses how separation runs."""

    recording: Recording
    backend: SeparationBackend = "bypass"


class AlignerInput(Contract):
    voice: Voice
    sounds: Sounds


class OnsetsInput(Contract):
    """Must not take the pulse unit: pulse runs after onsets, so that would make a cycle."""

    voice: Voice
    pitch_track: PitchTrack
    syllable_times: SyllableTimes


class PulseInput(Contract):
    """The text and syllable times place verse boundaries; the note starts give long pauses."""

    voice: Voice
    text: PreparedText
    syllable_times: SyllableTimes
    note_starts: NoteStarts


class StepInput(Contract):
    pitch_track: PitchTrack
    note_starts: NoteStarts
    pulse_unit: PulseUnit


class MinerInput(Contract):
    text: PreparedText
    pitch_track: PitchTrack
    pulse_unit: PulseUnit
    note_starts: NoteStarts
    syllable_times: SyllableTimes
    library: LibraryEntry | None


class InterpreterInput(Contract):
    """last_try and last_report are filled in when the round-trip check sends a phrase back."""

    text: PreparedText
    sounds: Sounds
    pitch_track: PitchTrack
    pulse_unit: PulseUnit
    step_size: StepSize
    note_starts: NoteStarts
    syllable_times: SyllableTimes
    patterns: Patterns
    library: LibraryEntry | None
    last_try: HymnString | None
    last_report: RoundTripReport | None
    recording: Sha256 | None = None  # sha256 of the audio file; lets reviewed phrases on it be reused

    @model_validator(mode="after")
    def a_try_comes_with_its_report(self) -> Self:
        if (self.last_try is None) != (self.last_report is None):
            raise ValueError("last_try and last_report are set together or not at all")
        return self


class RoundTripInput(Contract):
    string: HymnString
    text: PreparedText
    pitch_track: PitchTrack
    pulse_unit: PulseUnit
    step_size: StepSize
    syllable_times: SyllableTimes


class RenderInput(Contract):
    """The string and `out_path` are always used. `report`, `recording` and `syllable_times` are used by the player: with a recording and syllable times the page plays the recording and highlights the syllable being sung, and `report` marks the failed phrases, but is used only when both a recording and syllable times are present."""

    string: HymnString
    out_path: NonEmpty
    report: RoundTripReport | None
    recording: Recording | None
    syllable_times: SyllableTimes | None
