"""The Slice C chain on a recording and its text.

`hear` runs the text and audio halves as stages (see `stages`): text prep, pronunciation, separation (bypass), pitch,
the aligner, onsets, pulse, step, the library lookup and the miner, with files under the hymn's folder. `judge` runs
the interpreter with the writer it is given, then the final round trip, the review page and Slice A's syllable check,
with files under `<folder>/<interpreter>`. A phrase is a text line (D4).
"""

import hashlib
import json
import re
import shlex
import sys
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

from pydantic import ValidationError

from hymnstring.audio import AudioError, probe
from hymnstring.contracts import (
    HymnString,
    HymnText,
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
    Voice,
)
from hymnstring.contracts.judgement import Patterns
from hymnstring.harness import ContractError
from hymnstring.library import Library, LibraryError
from hymnstring.llm import LLMError
from hymnstring.nodes import (
    lyric_aligner,
    note_onsets,
    pattern_miner,
    pitch_contour,
    pronunciation,
    pulse_unit,
    render,
    round_trip_check,
    separation,
    step_size,
    text_prep,
)
from hymnstring.nodes.hazzat_interpreter.loop import Interpretation, Writer, interpret
from hymnstring.slice_a.check import SyllableCheck, check_syllables
from hymnstring.slice_a.run import _store, work_dir
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c import stages
from hymnstring.slice_c.progress import Progress

INTERPRETERS = ("claude", "baseline")
STRING_STATUS = "written by the chain, not reviewed by a cantor"


class InputError(ValueError):
    """A bad recording, text or library: reported on one line before any stage runs."""


def _one_line(message: object) -> str:
    return " ".join(str(message).split())


def read_text(path: Path, tradition: str) -> HymnText:
    """A `HymnText` `.json`, read as given; or else a UTF-8 text file of Unicode Coptic, one hymn line per line,
    with a BOM stripped and CR LF or CR line ends made LF, in the given tradition."""
    path = Path(path)
    try:
        raw = path.read_bytes().decode("utf-8").removeprefix("\ufeff")
    except OSError as error:
        raise InputError(f"cannot read the text {path}: {error.strerror or error}") from error
    except UnicodeDecodeError as error:
        raise InputError(f"the text {path} is not UTF-8: {error}") from error
    if path.suffix.lower() == ".json":
        try:
            return HymnText.model_validate_json(raw)
        except ValidationError as error:
            raise InputError(f"{path} is not a HymnText: {_one_line(error)}") from error
    text = raw.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not text.strip():
        raise InputError(f"the text {path} is empty")
    try:
        return HymnText(text=text, tradition=tradition)
    except ValidationError as error:
        raise InputError(f"{path}: {_one_line(error)}") from error


def default_out(audio: Path) -> Path:
    """`work_dir()/slice-c/<slug>`: the slug is the audio stem, lowercased, with each run of characters other than
    a-z and 0-9 made one `-` (none at either end). A stem with no such letters (`recording`), or with any
    non-ASCII character, gets `-<first 8 hex of the audio digest>`, so two such recordings don't share a folder."""
    audio = Path(audio)
    slug = re.sub(r"[^a-z0-9]+", "-", audio.stem.lower()).strip("-")
    if not slug or not audio.stem.isascii():
        try:
            digest = stages.audio_digest(audio)
        except OSError:
            digest = hashlib.sha256(audio.stem.encode("utf-8")).hexdigest()
        slug = f"{slug or 'recording'}-{digest[:8]}"
    return work_dir() / "slice-c" / slug


def check_default_out(out: Path, audio: Path) -> None:
    """InputError when `out` already holds a different recording: its `separation.in.json` names another path and
    `audio.sha256` is missing or another digest. For a folder chosen by default only; an explicit `--out` is trusted."""
    in_path = Path(out) / "separation.in.json"
    if not in_path.is_file():
        return
    try:
        held = json.loads(in_path.read_text(encoding="utf-8"))["recording"]["path"]
    except (OSError, ValueError, KeyError, TypeError):
        return
    audio = Path(audio)
    if Path(held) == audio.resolve():
        return
    digest_path = Path(out) / "audio.sha256"
    try:
        same = digest_path.read_text(encoding="utf-8").strip() == stages.audio_digest(audio)
    except OSError:
        same = False
    if not same:
        raise InputError(f"{out} already holds another recording ({held}); pass --out for this recording")


@dataclass(frozen=True)
class Heard:
    folder: Path
    audio: Path
    hymn_text: HymnText
    text: PreparedText
    sounds: Sounds
    voice: Voice
    track: PitchTrack
    times: SyllableTimes
    notes: NoteStarts
    pulse: PulseUnit
    step: StepSize
    library: LibraryEntry | None
    patterns: Patterns


def check_audio(audio: Path) -> None:
    """InputError unless `audio` is a file ffmpeg can read."""
    audio = Path(audio)
    if not audio.is_file():
        raise InputError(f"no audio file at {audio}")
    try:
        probe(audio)
    except AudioError as error:
        raise InputError(str(error)) from error


def hear(audio: Path, hymn_text: HymnText, folder: Path, *, store: Path, library: Path | None = None,
         fresh: bool = False, after_text: Callable[[PreparedText], None] | None = None,
         progress: Progress | None = None) -> Heard:
    """Runs the stages in order, with files under `folder`. Once a stage runs, every later stage runs too (its input
    JSON may not show the change: a Voice holds only a path and a duration). Separation also reruns when the
    recording's digest differs from `audio.sha256`. The recording is probed first, so a bad one leaves no file.
    `after_text`, if given, sees the prepared text after text prep and before any later stage; what it raises
    passes through, so the command's guards can stop the run there. A true answer forces the pronunciation stage
    to run (its store lacks recordings, so a reused output would never get them). `audio.sha256` is written after
    the last stage that hears the audio, so an interrupted run can't mark the audio current. `progress`, if given,
    sees a `start` event before each stage and a `done` event, with whether its files were reused, after it."""
    audio, folder = Path(audio), Path(folder)
    check_audio(audio)
    folder.mkdir(parents=True, exist_ok=True)
    write_json(folder / "hymn_text.json", hymn_text.model_dump(mode="json"))
    dirty = fresh

    def stage(name, node, payload, *, force=False) -> dict:
        nonlocal dirty
        if progress is not None:
            progress({"event": "start", "stage": name})
        output, ran = stages.run_stage(name, node, payload, folder, fresh=dirty or force)
        dirty = dirty or ran
        if progress is not None:
            progress({"event": "done", "stage": name, "reused": not ran})
        return output

    try:
        prepared = stage("text_prep", text_prep.NODE, hymn_text.model_dump(mode="json"))
    except ContractError as error:  # the text's rules refuse it: bad input, not a crash
        raise InputError(f"the text: {_one_line(error)}") from error
    text = PreparedText.model_validate(prepared)
    force_pronunciation = after_text(text) if after_text is not None else False
    with _store(Path(store)):
        sounds = stage("pronunciation", pronunciation.NODE, prepared, force=bool(force_pronunciation))

    digest_path, digest = folder / "audio.sha256", stages.audio_digest(audio)
    changed = not digest_path.is_file() or digest_path.read_text(encoding="utf-8").strip() != digest
    voice = stage("separation", separation.NODE,
                  {"recording": {"path": str(audio.resolve())}, "backend": "bypass"}, force=changed)
    if changed:
        digest_path.unlink(missing_ok=True)

    track = stage("pitch_contour", pitch_contour.NODE, voice)
    times = stage("lyric_aligner", lyric_aligner.NODE, {"voice": voice, "sounds": sounds})
    notes = stage("note_onsets", note_onsets.NODE, {"voice": voice, "pitch_track": track, "syllable_times": times})
    pulse = stage("pulse_unit", pulse_unit.NODE,
                  {"voice": voice, "text": prepared, "syllable_times": times, "note_starts": notes})
    step = stage("step_size", step_size.NODE, {"pitch_track": track, "note_starts": notes, "pulse_unit": pulse})
    temporary = digest_path.with_name(digest_path.name + ".tmp")
    temporary.write_text(digest + "\n", encoding="utf-8")
    temporary.replace(digest_path)

    try:
        entry = Library(library).lookup(text) if library is not None else None
    except LibraryError as error:
        raise InputError(f"library: {error}") from error
    entry_json = entry.model_dump(mode="json") if entry is not None else None
    write_json(folder / "library.json", entry_json)

    patterns = stage("pattern_miner", pattern_miner.NODE, {
        "text": prepared, "pitch_track": track, "pulse_unit": pulse, "note_starts": notes, "syllable_times": times,
        "library": entry_json})
    return Heard(folder, audio, hymn_text, text, Sounds.model_validate(sounds), Voice.model_validate(voice),
                 PitchTrack.model_validate(track), SyllableTimes.model_validate(times),
                 NoteStarts.model_validate(notes), PulseUnit.model_validate(pulse), StepSize.model_validate(step),
                 entry, Patterns.model_validate(patterns))


def interpreter_input(heard: Heard) -> InterpreterInput:
    return InterpreterInput(
        text=heard.text, sounds=heard.sounds, pitch_track=heard.track, pulse_unit=heard.pulse, step_size=heard.step,
        note_starts=heard.notes, syllable_times=heard.times, patterns=heard.patterns, library=heard.library,
        last_try=None, last_report=None, recording=stages.audio_digest(heard.audio))


@dataclass(frozen=True)
class PhraseStatus:
    phrase_id: str
    passed: bool  # the final round-trip report passes it (caveats allowed)
    flagged: bool  # the review page marks its figure failed, with its errors listed
    parsed: bool  # False: no try parsed, so the baseline fallback wrote it
    tries: int
    errors: tuple[str, ...]
    caveats: tuple[str, ...]
    reused: str | None = None  # the label of the reviewed phrase written back without a call

    def to_json(self) -> dict:
        return {"phrase_id": self.phrase_id, "passed": self.passed, "flagged": self.flagged, "parsed": self.parsed,
                "tries": self.tries, "errors": list(self.errors), "caveats": list(self.caveats),
                "reused": self.reused}


@dataclass(frozen=True)
class Judged:
    folder: Path
    string: HymnString
    interpretation: Interpretation
    report: RoundTripReport
    page: Path
    syllables: SyllableCheck
    phrases: tuple[PhraseStatus, ...]


class _Flagged(HTMLParser):
    """Each `<figure>` with class `failed`, by its `data-phrase`, with the texts of its `<ul class="errors">` items."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: dict[str, list[str]] = {}
        self._phrase: str | None = None
        self._errors = False
        self._item: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "figure":
            self._phrase = a.get("data-phrase") if "failed" in classes else None
            self._errors, self._item = False, None
            if self._phrase is not None:
                self.found.setdefault(self._phrase, [])
        elif tag == "ul" and self._phrase is not None and "errors" in classes:
            self._errors = True
        elif tag == "li" and self._errors:
            self._item = []

    def handle_endtag(self, tag):
        if tag == "li" and self._item is not None:
            self.found[self._phrase].append("".join(self._item))
            self._item = None
        elif tag == "ul":
            self._errors = False
        elif tag == "figure":
            self._phrase, self._errors, self._item = None, False, None

    def handle_data(self, data):
        if self._item is not None:
            self._item.append(data)


def flagged_phrases(html: str) -> dict[str, tuple[str, ...]]:
    """The phrase ids the page flags (their figure carries class `failed`), each with its listed errors."""
    parser = _Flagged()
    parser.feed(html)
    parser.close()
    return {phrase_id: tuple(errors) for phrase_id, errors in parser.found.items()}


def judge(heard: Heard, writer: Writer, max_tries: int, folder: Path, progress: Progress | None = None) -> Judged:
    """The interpreter writes the string; then the round trip, the review page and the syllable check, with files
    under `folder`. The interpreter is never reused: replay makes it free. A call's LLMError passes through; anything
    else the interpreter raises becomes StageFailed naming it (it is the one node not run through `run_stage`).
    `progress`, if given, sees `start` and `done` events for the interpreter, the round trip and the render (never
    reused)."""

    def emit(event: str, stage: str) -> None:
        if progress is not None:
            progress({"event": event, "stage": stage, **({"reused": False} if event == "done" else {})})

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    given = interpreter_input(heard).model_dump(mode="json")
    write_json(folder / "hazzat_interpreter.in.json", given)
    emit("start", "hazzat_interpreter")
    try:
        interpretation = interpret(InterpreterInput.model_validate(given), writer, max_tries)
    except LLMError:
        raise
    except Exception as error:
        raise stages.StageFailed("hazzat_interpreter", error) from error
    try:
        string = HymnString.model_validate(interpretation.string.model_dump(mode="json"))
    except ValueError as error:
        raise ContractError(f"hazzat_interpreter: bad output: {error}") from error
    emit("done", "hazzat_interpreter")
    string_json = string.model_dump(mode="json")
    write_json(folder / "hazzat_interpreter.out.json", string_json)
    write_json(folder / "interpretation.json", {"phrases": [
        {"phrase_id": r.phrase_id, "notation": r.notation, "parsed": r.parsed, "passed": r.passed, "kept": r.kept,
         "reused": r.reused,
         "tries": [{"notation": t.notation, "parsed": t.parsed, "passed": t.passed, "errors": list(t.errors),
                    "caveats": list(t.caveats)} for t in r.tries]} for r in interpretation.phrases]})

    times_json = heard.times.model_dump(mode="json")
    emit("start", "round_trip_check")
    report_json, _ = stages.run_stage("round_trip_check", round_trip_check.NODE, {
        "string": string_json, "text": heard.text.model_dump(mode="json"),
        "pitch_track": heard.track.model_dump(mode="json"), "pulse_unit": heard.pulse.model_dump(mode="json"),
        "step_size": heard.step.model_dump(mode="json"), "syllable_times": times_json}, folder, fresh=True)
    emit("done", "round_trip_check")
    report = RoundTripReport.model_validate(report_json)
    page = folder / "page.html"
    emit("start", "render")
    stages.run_stage("render", render.NODE, {
        "string": string_json, "out_path": str(page), "report": report_json,
        "recording": {"path": heard.voice.path}, "syllable_times": times_json}, folder, fresh=True)
    emit("done", "render")
    html = page.read_text(encoding="utf-8")
    syllables = check_syllables(html, heard.text, heard.sounds)
    write_json(folder / "syllable_check.json", syllables.to_json())

    flagged = flagged_phrases(html)
    checks = {check.phrase_id: check for check in report.phrases}
    results = {result.phrase_id: result for result in interpretation.phrases}
    phrases = []
    for phrase in string.phrases:
        check, result = checks.get(phrase.phrase_id), results.get(phrase.phrase_id)
        phrases.append(PhraseStatus(
            phrase_id=phrase.phrase_id,
            passed=check is not None and check.passed,
            flagged=phrase.phrase_id in flagged,
            parsed=result is not None and result.parsed,
            tries=len(result.tries) if result is not None else 0,
            errors=tuple(check.errors) if check is not None else (),
            caveats=tuple(check.caveats) if check is not None else (),
            reused=result.reused if result is not None else None))
    return Judged(folder, string, interpretation, report, page, syllables, tuple(phrases))


def every_phrase_passes_or_is_flagged(judged: Judged) -> bool:
    """The Done-when's clause 1 (D14), on what the reviewer sees: each phrase passes the final round trip or the
    page flags it."""
    return all(p.passed or p.flagged for p in judged.phrases)


def serve_command(judged: Judged, heard: Heard, library: Path) -> str:
    """The command that serves the page for fixes, saved to `library`; the fixes name this audio file."""
    return shlex.join([
        sys.executable, "-m", "hymnstring.review",
        "--in", str((judged.folder / "render.in.json").resolve()),
        "--text", str((heard.folder / "text_prep.out.json").resolve()),
        "--library", str(Path(library).resolve()),
        "--recording", stages.audio_digest(heard.audio)])


def summary(heard: Heard | None, judged: Judged | None, *, status: str, message: str, live_calls: int,
            folder_calls: int, serve: str | None) -> dict:
    """What `summary.json` holds. An unfinished run (no `judged`) has only the status, message, string status and
    call counts."""
    data: dict = {"status": status, "message": message, "string_status": STRING_STATUS,
                  "live_calls": live_calls, "folder_calls": folder_calls}
    if heard is None or judged is None:
        return data
    data.update({
        "phrases": [p.to_json() for p in judged.phrases],
        "every_phrase_passes_or_is_flagged": every_phrase_passes_or_is_flagged(judged),
        "syllable_check": judged.syllables.to_json(),
        "catch_all": [[s.start_s, s.end_s] for s in heard.times.catch_all],
        "pulse_sections": [[s.start_s, s.end_s, s.half_note_s, s.confidence] for s in heard.pulse.sections],
        "step_sections": [[s.start_s, s.end_s, s.step_cents, s.confidence] for s in heard.step.sections],
        "patterns": len(heard.patterns.patterns),
        "page": str(judged.page),
        "serve": serve,
    })
    return data
