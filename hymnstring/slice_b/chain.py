"""The audio half of the chain: synthesiser, separation, pitch, syllable times, onsets, pulse, step, library, miner.

Each node runs through the harness, and its input and output are files (see `stages`)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hymnstring.contracts import (
    GroundTruth,
    HymnString,
    LibraryEntry,
    NoteStarts,
    PitchTrack,
    PreparedText,
    PulseUnit,
    Sounds,
    StepSize,
    SyllableTimes,
    SynthSettings,
    Voice,
)
from hymnstring.contracts.judgement import Patterns
from hymnstring.library import Library
from hymnstring.nodes import (
    lyric_aligner,
    note_onsets,
    pattern_miner,
    pitch_contour,
    pulse_unit,
    separation,
    step_size,
)
from hymnstring.nodes.hazzat_interpreter.hymns import synthetic_sounds
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.notation import FlatNote, Syllable, parse_hymn, walk_chains
from hymnstring.slice_b.hymns import aligner_like
from hymnstring.slice_b.stages import CHAIN_VERSION, stage, write_json
from hymnstring import synth

Times = Literal["synth", "aligner", "aligner-like"]
Inputs = Literal["node", "true"]


@dataclass(frozen=True)
class Heard:
    folder: Path
    string: HymnString
    settings: SynthSettings
    truth: GroundTruth
    wav: Path
    voice: Voice
    text: PreparedText
    sounds: Sounds
    track: PitchTrack
    times: SyllableTimes
    notes: NoteStarts
    pulse: PulseUnit  # what the interpreter gets
    step: StepSize  # what the interpreter gets
    node_pulse: PulseUnit  # what the nodes found
    node_step: StepSize
    library: LibraryEntry | None
    patterns: Patterns


def _check_every_phrase_has_a_syllable(string: HymnString) -> None:
    for chained in walk_chains(parse_hymn(string.text)):
        sung = any(isinstance(e, FlatNote) and isinstance(e.lyric, Syllable) for e in chained.flat.events)
        if not sung:
            raise ValueError(
                f"phrase {string.phrases[chained.index].phrase_id} has no syllable: the synthetic text is one line "
                "per phrase, so every phrase must start a syllable")


def _stale(folder: Path) -> bool:
    path = folder / "version.txt"
    return not path.is_file() or path.read_text(encoding="utf-8").strip() != str(CHAIN_VERSION)


def hear(string: HymnString, settings: SynthSettings, root: Path, *, times: Times = "synth",
         inputs: Inputs = "node", library: Path | None = None, fresh: bool = False) -> Heard:
    """Sings the string and runs the audio nodes on the recording, with files under `root` (the hymn's folder)
    and `root/<times>-<inputs>` (this run's)."""
    root = Path(root)
    text = synthetic_text(string, settings)
    if len(text.lines) != len(string.phrases):
        _check_every_phrase_has_a_syllable(string)
        raise ValueError("the synthetic text has a different number of lines than the string has phrases")
    sounds = synthetic_sounds(string, text)
    folder = root / f"{times}-{inputs}"
    root_fresh = fresh or _stale(root)
    run_fresh = fresh or _stale(folder)

    wav = root / "hymn.wav"
    made = stage("synth", synth.NODE, {"string": string.model_dump(mode="json"),
                                       "settings": settings.model_dump(mode="json"), "out_path": str(wav)},
                 root, fresh=root_fresh or not wav.is_file())
    truth = GroundTruth.model_validate(made["truth"])
    separated = stage("separation", separation.NODE,
                      {"recording": {"path": str(wav)}, "backend": "bypass"}, root, fresh=root_fresh)
    voice = Voice.model_validate(separated)
    track = PitchTrack.model_validate(stage("pitch_contour", pitch_contour.NODE, separated, root, fresh=root_fresh))
    write_json(root / "text.json", text.model_dump(mode="json"))
    write_json(root / "sounds.json", sounds.model_dump(mode="json"))

    if times == "synth":
        syllable_times = truth.syllable_times
    elif times == "aligner":
        syllable_times = SyllableTimes.model_validate(stage(
            "lyric_aligner", lyric_aligner.NODE,
            {"voice": separated, "sounds": sounds.model_dump(mode="json")}, folder, fresh=run_fresh))
    else:
        syllable_times = aligner_like(truth.syllable_times, voice.duration_s, settings.seed)
    times_json = syllable_times.model_dump(mode="json")
    write_json(folder / "syllable_times.json", times_json)

    notes = NoteStarts.model_validate(stage(
        "note_onsets", note_onsets.NODE,
        {"voice": separated, "pitch_track": track.model_dump(mode="json"), "syllable_times": times_json},
        folder, fresh=run_fresh))
    node_pulse = PulseUnit.model_validate(stage(
        "pulse_unit", pulse_unit.NODE,
        {"voice": separated, "text": text.model_dump(mode="json"), "syllable_times": times_json,
         "note_starts": notes.model_dump(mode="json")}, folder, fresh=run_fresh))
    node_step = StepSize.model_validate(stage(
        "step_size", step_size.NODE,
        {"pitch_track": track.model_dump(mode="json"), "note_starts": notes.model_dump(mode="json"),
         "pulse_unit": node_pulse.model_dump(mode="json")}, folder, fresh=run_fresh))
    pulse, step = (truth.pulse_unit, truth.step_size) if inputs == "true" else (node_pulse, node_step)

    entry = Library(library).lookup(text) if library is not None else None
    entry_json = entry.model_dump(mode="json") if entry else None
    write_json(folder / "library.json", entry_json)

    patterns = Patterns.model_validate(stage(
        "pattern_miner", pattern_miner.NODE,
        {"text": text.model_dump(mode="json"), "pitch_track": track.model_dump(mode="json"),
         "pulse_unit": pulse.model_dump(mode="json"), "note_starts": notes.model_dump(mode="json"),
         "syllable_times": times_json, "library": entry_json}, folder, fresh=run_fresh))
    return Heard(folder, string, settings, truth, wav, voice, text, sounds, track, syllable_times, notes,
                 pulse, step, node_pulse, node_step, entry, patterns)
