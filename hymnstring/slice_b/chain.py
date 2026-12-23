"""The audio half of the chain: synthesiser, separation, pitch, syllable times, onsets, pulse, step, library, miner.

Each node runs through the harness, and its input and output are files (see `stages`)."""

import argparse
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hymnstring.contracts import (
    GroundTruth,
    HymnString,
    InterpreterInput,
    LibraryEntry,
    NoteStarts,
    PitchTrack,
    PreparedText,
    PulseUnit,
    RoundTripReport,
    Sounds,
    StepSize,
    SyllableTimes,
    SynthSettings,
    Voice,
)
from hymnstring.contracts.judgement import Patterns
from hymnstring.harness import ContractError
from hymnstring.library import Library
from hymnstring.llm import LLMError, ReplayMiss
from hymnstring.nodes import (
    lyric_aligner,
    note_onsets,
    pattern_miner,
    pitch_contour,
    pulse_unit,
    render,
    round_trip_check,
    separation,
    step_size,
)
from hymnstring.nodes.hazzat_interpreter import store
from hymnstring.nodes.hazzat_interpreter import config as interpreter_config
from hymnstring.nodes.hazzat_interpreter.evaluate import CappedRecorder
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter, Interpretation, Writer, interpret
from hymnstring.nodes.hazzat_interpreter.hymns import synthetic_sounds
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.notation import FlatNote, Syllable, parse_hymn, walk_chains
from hymnstring.slice_a.check import SyllableCheck, check_syllables
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_b.hymns import aligner_like
from hymnstring.slice_b.score import HymnScore, score_hymn
from hymnstring.slice_b.stages import CHAIN_VERSION, mark_version, run_stage, write_json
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


def recording() -> bool:
    """Whether Claude calls would be recorded live (HYMNSTRING_LLM=record). Tests replace this, not the variable."""
    return os.environ.get("HYMNSTRING_LLM") == "record"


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
    # a stage downstream of one that actually ran runs too: its input JSON may not show the change (a Voice holds
    # only a path and a duration), and a version.txt is written only once every stage of its folder has finished
    dirty = fresh or _stale(root)
    wav = root / "hymn.wav"

    def step(name, node, payload, where):
        nonlocal dirty
        output, ran = run_stage(name, node, payload, where, fresh=dirty or _folder_stale.get(where, False))
        dirty = dirty or ran
        return output

    _folder_stale = {folder: _stale(folder)}
    dirty = dirty or not wav.is_file()
    made = step("synth", synth.NODE, {"string": string.model_dump(mode="json"),
                                      "settings": settings.model_dump(mode="json"), "out_path": str(wav)}, root)
    truth = GroundTruth.model_validate(made["truth"])
    separated = step("separation", separation.NODE, {"recording": {"path": str(wav)}, "backend": "bypass"}, root)
    voice = Voice.model_validate(separated)
    track = PitchTrack.model_validate(step("pitch_contour", pitch_contour.NODE, separated, root))
    write_json(root / "text.json", text.model_dump(mode="json"))
    write_json(root / "sounds.json", sounds.model_dump(mode="json"))
    mark_version(root)

    if times == "synth":
        syllable_times = truth.syllable_times
    elif times == "aligner":
        syllable_times = SyllableTimes.model_validate(step(
            "lyric_aligner", lyric_aligner.NODE,
            {"voice": separated, "sounds": sounds.model_dump(mode="json")}, folder))
    else:
        syllable_times = aligner_like(truth.syllable_times, voice.duration_s, settings.seed)
    times_json = syllable_times.model_dump(mode="json")
    write_json(folder / "syllable_times.json", times_json)

    notes = NoteStarts.model_validate(step(
        "note_onsets", note_onsets.NODE,
        {"voice": separated, "pitch_track": track.model_dump(mode="json"), "syllable_times": times_json}, folder))
    node_pulse = PulseUnit.model_validate(step(
        "pulse_unit", pulse_unit.NODE,
        {"voice": separated, "text": text.model_dump(mode="json"), "syllable_times": times_json,
         "note_starts": notes.model_dump(mode="json")}, folder))
    node_step = StepSize.model_validate(step(
        "step_size", step_size.NODE,
        {"pitch_track": track.model_dump(mode="json"), "note_starts": notes.model_dump(mode="json"),
         "pulse_unit": node_pulse.model_dump(mode="json")}, folder))
    pulse, step_found = (truth.pulse_unit, truth.step_size) if inputs == "true" else (node_pulse, node_step)

    entry = Library(library).lookup(text) if library is not None else None
    entry_json = entry.model_dump(mode="json") if entry else None
    write_json(folder / "library.json", entry_json)

    patterns = Patterns.model_validate(step(
        "pattern_miner", pattern_miner.NODE,
        {"text": text.model_dump(mode="json"), "pitch_track": track.model_dump(mode="json"),
         "pulse_unit": pulse.model_dump(mode="json"), "note_starts": notes.model_dump(mode="json"),
         "syllable_times": times_json, "library": entry_json}, folder))
    mark_version(folder)
    return Heard(folder, string, settings, truth, wav, voice, text, sounds, track, syllable_times, notes,
                 pulse, step_found, node_pulse, node_step, entry, patterns)


@dataclass(frozen=True)
class ChainResult:
    heard: Heard
    folder: Path
    string: HymnString
    interpretation: Interpretation
    report: RoundTripReport
    page: Path
    syllables: SyllableCheck
    score: HymnScore


def default_root() -> Path:
    return work_dir() / "slice-b"


def _interpreter_input(heard: Heard) -> InterpreterInput:
    return InterpreterInput(
        text=heard.text, sounds=heard.sounds, pitch_track=heard.track, pulse_unit=heard.pulse, step_size=heard.step,
        note_starts=heard.notes, syllable_times=heard.times, patterns=heard.patterns, library=heard.library,
        last_try=None, last_report=None)


def judge(heard: Heard, writer: Writer, max_tries: int, folder: Path) -> ChainResult:
    """The interpreter writes the string; then the round trip, the review page, the syllable check and the score,
    with files under `folder`."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    data = _interpreter_input(heard)
    given = data.model_dump(mode="json")
    write_json(folder / "hazzat_interpreter.in.json", given)
    interpretation = interpret(InterpreterInput.model_validate(given), writer, max_tries)
    try:
        string = HymnString.model_validate(interpretation.string.model_dump(mode="json"))
    except ValueError as error:
        raise ContractError(f"hazzat_interpreter: bad output: {error}") from error
    write_json(folder / "hazzat_interpreter.out.json", string.model_dump(mode="json"))
    write_json(folder / "interpretation.json", {"phrases": [
        {"phrase_id": r.phrase_id, "notation": r.notation, "parsed": r.parsed, "passed": r.passed, "kept": r.kept,
         "tries": [{"notation": t.notation, "parsed": t.parsed, "passed": t.passed, "errors": list(t.errors),
                    "caveats": list(t.caveats)} for t in r.tries]} for r in interpretation.phrases]})

    times_json = heard.times.model_dump(mode="json")
    report_json, _ = run_stage("round_trip_check", round_trip_check.NODE, {
        "string": string.model_dump(mode="json"), "text": heard.text.model_dump(mode="json"),
        "pitch_track": heard.track.model_dump(mode="json"), "pulse_unit": heard.pulse.model_dump(mode="json"),
        "step_size": heard.step.model_dump(mode="json"), "syllable_times": times_json}, folder, fresh=True)
    report = RoundTripReport.model_validate(report_json)
    page = folder / "page.html"
    run_stage("render", render.NODE, {
        "string": string.model_dump(mode="json"), "out_path": str(page), "report": report_json,
        "recording": {"path": str(heard.wav)}, "syllable_times": times_json}, folder, fresh=True)
    syllables = check_syllables(page.read_text(encoding="utf-8"), heard.text, heard.sounds)
    write_json(folder / "syllable_check.json", syllables.to_json())
    score = score_hymn(string, heard.string)
    write_json(folder / "score.json", {
        "matched": score.matched, "slots": score.slots,
        "phrases": [{"matched": p.matched, "slots": p.slots} for p in score.phrases]})
    mark_version(folder)
    return ChainResult(heard, folder, string, interpretation, report, page, syllables, score)


def run_chain(string: HymnString, settings: SynthSettings, root: Path, *, times: Times = "synth",
              inputs: Inputs = "node", writer: Writer, max_tries: int, label: str, library: Path | None = None,
              fresh: bool = False) -> ChainResult:
    heard = hear(string, settings, root, times=times, inputs=inputs, library=library, fresh=fresh)
    return judge(heard, writer, max_tries, heard.folder / label)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hymnstring.slice_b",
        description="Sing a string, run the nodes on the recording, interpret, check and score.")
    parser.add_argument("--string", type=Path, required=True, help="a HymnString JSON file")
    parser.add_argument("--settings", type=Path, required=True, help="a SynthSettings JSON file")
    parser.add_argument("--out", type=Path, required=True, help="the hymn's folder")
    parser.add_argument("--times", choices=["synth", "aligner", "aligner-like"], default="synth")
    parser.add_argument("--inputs", choices=["node", "true"], default="node")
    parser.add_argument("--interpreter", choices=["baseline", "claude"], default="baseline")
    parser.add_argument("--max-calls", type=int, help="cap on live Claude calls (needed to record)")
    parser.add_argument("--store", type=Path, help="recordings folder; default HYMNSTRING_LLM_STORE, else <work>/llm")
    parser.add_argument("--library", type=Path)
    parser.add_argument("--fresh", action="store_true", help="run every stage again")
    args = parser.parse_args(argv)

    try:
        if args.interpreter == "claude" and recording() and args.max_calls is None:
            raise ValueError("HYMNSTRING_LLM=record with --interpreter claude needs --max-calls N")
        string = HymnString.model_validate_json(args.string.read_text(encoding="utf-8"))
        settings = SynthSettings.model_validate_json(args.settings.read_text(encoding="utf-8"))
        if args.interpreter == "baseline":
            writer, max_tries = BaselineWriter(), 1
        else:
            writer = ClaudeWriter(CappedRecorder(args.store or store(), args.max_calls))
            max_tries = interpreter_config.MAX_TRIES
        result = run_chain(string, settings, args.out, times=args.times, inputs=args.inputs, writer=writer,
                           max_tries=max_tries, label=args.interpreter, library=args.library, fresh=args.fresh)
    except (OSError, ValueError, ContractError, ReplayMiss, LLMError) as error:  # ValueError covers bad JSON and contracts
        print(error, file=sys.stderr)
        return 2
    print(f"tokens {result.score.matched}/{result.score.slots} = {result.score.matched / max(result.score.slots, 1):.3f}")
    print(f"syllable check: {'ok' if result.syllables.ok else 'problems'}, "
          f"{result.syllables.syllables_checked} syllables checked")
    print(f"page: {result.page}")
    if result.syllables.ok:
        return 0
    for problem in result.syllables.problems:
        print(problem)
    return 1
