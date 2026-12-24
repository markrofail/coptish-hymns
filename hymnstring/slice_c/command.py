"""The Slice C command: a recording and its Unicode Coptic text through every node to the review page (D3, D6, D7).

    python -m hymnstring.slice_c --audio PATH --text PATH [--tradition greco_bohairic|old_bohairic] [--out DIR]
        [--library DIR] [--store DIR] [--interpreter claude|baseline] [--max-calls N] [--estimate] [--fresh]
        [--progress FILE]

`--text` is a `HymnText` `.json`, or else a UTF-8 text file of Unicode Coptic, one hymn line per line. The stage files
and `runs.jsonl` go to `--out` (default `work_dir()/slice-c/<audio stem slug>`), and the interpreter's, the round
trip's, the page and `summary.json` to `<out>/<interpreter>/`. Claude answers replay from `--store` (default
`HYMNSTRING_LLM_STORE`, else `work_dir()/llm`).

Recording (HYMNSTRING_LLM=record) needs `--max-calls N`, the cap on this run's live calls, whenever a call could be
made: with `--interpreter claude`, or when pronunciation has words with no recording. Those words are counted from the
store after text prep and before any later stage. In replay, any such word leaves the run `unrecorded`; in record
mode, needing more of them than N is refused before any call. The interpreter's cap is N minus pronunciation's live
calls. `--estimate` prints what a run would spend and calls nothing. `--progress FILE` appends one JSON event per line (stage start and done, each writer call) as the
run goes; see `progress`.

Statuses: `done`; unfinished: `unrecorded` (no recording to replay), `limit` (a usage limit), `error` (another failed
call), `capped` (the cap refused a call); `crash` (anything else, naming the node). Every run that passes the input
checks adds a line to `<out>/runs.jsonl`, whose live calls add up to the folder's total.

Exit codes: 0 done, when the syllable check and "every phrase passes the round-trip check or is flagged" both hold;
1 done, when one fails, with each problem on its own line; 2 for a bad input, a refused guard or a crash, with the
message and no traceback; 3 unfinished: rerun the same command to resume (recorded answers replay free and stage
files are reused), passing `--max-calls` with what is left of the batch's cap. An unfinished run claims no page.
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from hymnstring.contracts import HymnText, PreparedText
from hymnstring.harness import ContractError, run_node
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.nodes import text_prep
from hymnstring.nodes.hazzat_interpreter import config as interpreter_config
from hymnstring.nodes.hazzat_interpreter import store as default_store
from hymnstring.nodes.hazzat_interpreter.evaluate import CallCapReached, CappedRecorder, estimate_from_inputs
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter
from hymnstring.pronounce.agent import PROMPT, SCHEMA, _request, words_of
from hymnstring.pronounce.letters import UnreadableLetter
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c.chain import (
    INTERPRETERS,
    Heard,
    InputError,
    Judged,
    check_audio,
    check_default_out,
    default_out,
    every_phrase_passes_or_is_flagged,
    hear,
    interpreter_input,
    judge,
    read_text,
    serve_command,
    summary,
)
from hymnstring.slice_c.progress import Progress, ProgressWriter, file_progress
from hymnstring.slice_c.stages import StageFailed

Status = Literal["done", "unrecorded", "limit", "error", "capped", "crash"]
UNFINISHED: tuple[Status, ...] = ("unrecorded", "limit", "error", "capped")
RUNS = "runs.jsonl"
ERROR_CHARS = 300  # a failed call's message is cut to this, on one line


def recording() -> bool:
    """Whether Claude calls would be recorded live (HYMNSTRING_LLM=record). Tests replace this, not the variable."""
    return os.environ.get("HYMNSTRING_LLM") == "record"


def make_recorder(store: Path, max_calls: int | None) -> CappedRecorder:
    """The interpreter's recorder: capped at `max_calls` live calls (None: no cap), recording when `recording()`.
    Tests replace this."""
    return CappedRecorder(Path(store), max_calls, mode="record" if recording() else "replay")


def _pronunciation_requests(text: PreparedText) -> set[str]:
    """The distinct requests the pronunciation node would send for the text: none when it refuses the text before
    any call (not Greco-Bohairic, or a letter no rule reads)."""
    if text.tradition != "greco_bohairic":
        return set()
    try:
        words = words_of(text)
    except UnreadableLetter:
        return set()
    return {_request(word) for word in words}


def _missing(requests: set[str], store: Path) -> int:
    recorder = Recorder(Path(store), mode="replay")
    return sum(not (Path(store) / f"pronunciation-{recorder.key(PROMPT, request, SCHEMA)[:16]}.json").exists()
               for request in requests)


def pronunciation_calls_needed(text: PreparedText, store: Path) -> int:
    """The live calls pronunciation would make: its distinct word requests with no recording in `store`, named as
    `Recorder.ask_json` names them (`pronunciation-<first 16 hex of the key>.json`)."""
    return _missing(_pronunciation_requests(text), store)


def _one_line(text: str, limit: int | None = None) -> str:
    line = " ".join(str(text).split())
    return line if limit is None or len(line) <= limit else line[: limit - 1] + "…"


def status_of(error: BaseException) -> tuple[Status, str]:
    """The status of a run that `error` stopped, and its message (D6). A ContractError whose `__cause__` is an
    LLMError (the pronunciation node wraps its call errors) takes the cause's status, with its own message, which
    names the node. Anything else is a crash, its message naming the node where it can."""
    cause = error
    if isinstance(error, ContractError) and isinstance(error.__cause__, LLMError):
        cause = error.__cause__
    if isinstance(cause, CallCapReached):
        return "capped", _one_line(error)
    if isinstance(cause, ReplayMiss):
        return "unrecorded", _one_line(error)
    if isinstance(cause, LLMError):
        if "limit" in str(cause).lower():
            return "limit", _one_line(error)
        return "error", _one_line(error, ERROR_CHARS)
    if isinstance(error, (StageFailed, ContractError)):
        return "crash", _one_line(error)
    return "crash", _one_line(f"{type(error).__name__}: {error}")


@dataclass(frozen=True)
class Outcome:
    status: Status
    message: str
    heard: Heard | None
    judged: Judged | None
    live_calls: int


def append_run(out: Path, record: dict) -> None:
    """One line of `<out>/runs.jsonl`, written in one piece."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / RUNS, "a", encoding="utf-8") as log:
        log.write(json.dumps(record, ensure_ascii=False) + "\n")


def folder_live_calls(out: Path) -> int:
    """The live calls of every run logged in `<out>/runs.jsonl` (0 with no log). A line that doesn't read is a
    ValueError naming the file and the line: a total that skipped it would undercount the calls spent."""
    path = Path(out) / RUNS
    if not path.is_file():
        return 0
    total = 0
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            total += int(json.loads(line)["live_calls"])
        except (ValueError, KeyError, TypeError) as error:
            raise ValueError(f"{path} line {number} doesn't read as a run ({type(error).__name__}: {error}); "
                             "fix or remove that line, keeping every run's live calls") from error
    return total


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_hymn(audio: Path, hymn_text: HymnText, out: Path, *, interpreter: str, store: Path, max_calls: int | None,
             library: Path | None = None, fresh: bool = False, progress: Progress | None = None) -> Outcome:
    """One run of the chain on the recording and its text. Raises InputError for a bad input or a refused guard
    (nothing is logged then); otherwise logs the run in `runs.jsonl`, writes `<out>/<interpreter>/summary.json` and
    returns the outcome, never raising for a failed call or a crash. An InputError found once the guards have passed
    (the library is read only after the audio stages) is a crash, so the live calls already made are logged. A
    KeyboardInterrupt is logged as a crash too, and then raised again."""
    out, store = Path(out), Path(store)
    if interpreter not in INTERPRETERS:
        raise InputError(f"the interpreter is one of {', '.join(INTERPRETERS)}, not {interpreter!r}")
    if max_calls is not None and max_calls < 0:
        raise InputError(f"--max-calls must be 0 or more, not {max_calls}")
    try:
        folder_live_calls(out)
    except ValueError as error:
        raise InputError(str(error)) from error
    record = recording()
    folder = out / interpreter
    started = _now()
    seen: dict = {}  # the prepared text and K, once text prep has run; "passed" once the guards have passed

    def guard(text: PreparedText) -> bool:
        needed = pronunciation_calls_needed(text, store)
        seen.update(text=text, needed=needed)
        if record and max_calls is None and (interpreter == "claude" or needed > 0):
            raise InputError(
                "recording live calls needs --max-calls N, the cap on this run's live calls: pronunciation needs "
                f"{needed}, and the claude interpreter up to {interpreter_config.MAX_TRIES} per phrase; "
                "nothing was called")
        if record and max_calls is not None and needed > max_calls:
            raise InputError(f"pronunciation needs {needed} live calls, more than --max-calls {max_calls}; "
                             "nothing was called")
        seen["passed"] = True
        (folder / "page.html").unlink(missing_ok=True)  # an earlier run's page is not this run's
        if not record and needed > 0:
            raise ReplayMiss(
                f"pronunciation: {needed} words have no recording; run with HYMNSTRING_LLM=record and --max-calls N "
                f"(N ≥ {needed} plus the interpreter's calls)")
        return needed > 0  # recording: run pronunciation even if its old output is there

    def pronunciation_calls() -> int:
        return seen["needed"] - pronunciation_calls_needed(seen["text"], store) if "needed" in seen else 0

    heard: Heard | None = None
    judged: Judged | None = None
    recorder: CappedRecorder | None = None
    status: Status = "done"
    message = ""
    interrupted: BaseException | None = None
    try:
        heard = hear(audio, hymn_text, out, store=store, library=library, fresh=fresh, after_text=guard,
                     progress=progress)
        if interpreter == "baseline":
            writer, max_tries = BaselineWriter(), 1
        else:
            cap = None if max_calls is None else max_calls - pronunciation_calls()
            recorder = make_recorder(store, cap)
            writer, max_tries = ClaudeWriter(recorder), interpreter_config.MAX_TRIES
        if progress is not None:
            writer = ProgressWriter(writer, progress)
        judged = judge(heard, writer, max_tries, folder, progress)
        message = f"{len(judged.phrases)} phrases written by the {interpreter} interpreter"
    except InputError as error:
        if not seen.get("passed"):
            raise
        status, message, judged = "crash", _one_line(error), None
    except Exception as error:  # noqa: BLE001 - a failed call or a crash is the run's status, not a traceback
        status, message = status_of(error)
        judged = None
    except KeyboardInterrupt as error:  # still log the live calls spent, then stop
        status, message, judged, interrupted = "crash", "interrupted (KeyboardInterrupt)", None, error

    live_calls = pronunciation_calls() + (recorder.calls if recorder is not None else 0)
    append_run(out, {"started": started, "finished": _now(), "interpreter": interpreter, "status": status,
                     "message": message, "live_calls": live_calls, "max_calls": max_calls, "recording": record})
    serve = None
    if judged is not None and heard is not None:
        serve = serve_command(judged, heard, library if library is not None else work_dir() / "library")
    write_json(folder / "summary.json", summary(heard, judged, status=status, message=message, live_calls=live_calls,
                                                folder_calls=folder_live_calls(out), serve=serve))
    if interrupted is not None:
        raise interrupted
    return Outcome(status, message, heard, judged, live_calls)


def estimate_lines(audio: Path, hymn_text: HymnText, out: Path, *, store: Path, library: Path | None,
                   calls_per_phrase: float, output_per_call: int, chars_per_token: float) -> list[str]:
    """What a Claude run would spend, calling nothing. Pronunciation's words are counted from the store; with all of
    them recorded, the chain runs up to the interpreter's input (replay only) and the interpreter's first-try prompts
    are sized; otherwise only its phrases are counted. The most one run can spend is pronunciation's calls plus
    MAX_TRIES per phrase."""
    check_audio(audio)
    text = PreparedText.model_validate(run_node(text_prep.NODE, hymn_text.model_dump(mode="json")))
    requests = _pronunciation_requests(text)
    needed = _missing(requests, store)
    lines = [f"pronunciation: {needed} live calls needed ({len(requests)} distinct words, "
             f"{len(requests) - needed} recorded)"]
    if needed == 0:
        heard = hear(audio, hymn_text, out, store=store, library=library)
        phrases = len(heard.text.lines)
        lines.extend(estimate_from_inputs([interpreter_input(heard)], f"interpreter: {Path(audio).name}",
                                          calls_per_phrase, output_per_call, chars_per_token))
    else:
        phrases = len(text.lines)
        lines.append(f"interpreter: {phrases} phrases (the text's lines); "
                     "prompt sizes need pronunciation recorded first")
    lines.append(f"most one run can spend: {needed + interpreter_config.MAX_TRIES * phrases} calls")
    return lines


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hymnstring.slice_c",
        description="Run a recording and its Unicode Coptic text through every node to the review page.")
    parser.add_argument("--audio", type=Path, required=True, help="the recording, in any format ffmpeg reads")
    parser.add_argument("--text", type=Path, required=True,
                        help="a HymnText .json, or a UTF-8 text file of Unicode Coptic, one hymn line per line")
    parser.add_argument("--tradition", choices=["greco_bohairic", "old_bohairic"], default="greco_bohairic",
                        help="the tradition of a plain text file (a .json carries its own)")
    parser.add_argument("--out", type=Path, help="the hymn's folder; default <work>/slice-c/<audio stem slug>")
    parser.add_argument("--library", type=Path,
                        help="the hymn library to look the text up in (off when not given); fixes saved from the "
                             "page go here, else to <work>/library")
    parser.add_argument("--store", type=Path, help="recordings folder; default HYMNSTRING_LLM_STORE, else <work>/llm")
    parser.add_argument("--interpreter", choices=INTERPRETERS, default="claude")
    parser.add_argument("--max-calls", type=int, default=None,
                        help="cap on this run's live Claude calls; needed to record whenever a call could be made")
    parser.add_argument("--estimate", action="store_true",
                        help="print what a Claude run would spend; calls nothing")
    parser.add_argument("--calls-per-phrase", type=float, default=1.07, help="estimate: calls per phrase (B4's rate)")
    parser.add_argument("--output-per-call", type=int, default=1500,
                        help="estimate: output tokens per call (Slice B's measured mean)")
    parser.add_argument("--chars-per-token", type=float, default=3.0, help="estimate: characters per input token")
    parser.add_argument("--fresh", action="store_true", help="run every stage again")
    parser.add_argument("--progress", type=Path, help="append stage and phrase events to this file, one JSON per line")
    return parser


def _spans(spans) -> str:
    return ", ".join(f"{s.start_s:.1f}-{s.end_s:.1f} s" for s in spans) or "none"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        hymn_text = read_text(args.text, args.tradition)
        out = Path(args.out if args.out is not None else default_out(args.audio)).resolve()
        if args.out is None:
            check_default_out(out, args.audio)
        store = Path(args.store) if args.store is not None else default_store()
        if args.estimate:
            for line in estimate_lines(args.audio, hymn_text, out, store=store, library=args.library,
                                       calls_per_phrase=args.calls_per_phrase, output_per_call=args.output_per_call,
                                       chars_per_token=args.chars_per_token):
                print(line)
            return 0
        outcome = run_hymn(args.audio, hymn_text, out, interpreter=args.interpreter, store=store,
                           max_calls=args.max_calls, library=args.library, fresh=args.fresh,
                           progress=file_progress(args.progress) if args.progress is not None else None)
        folder_calls = folder_live_calls(out)
    except (InputError, ContractError, StageFailed, LLMError, OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 2

    calls = f"live calls: this run {outcome.live_calls}; all runs of this folder {folder_calls}"
    if outcome.status == "crash":
        print(f"crash: {outcome.message}", file=sys.stderr)
        print(calls, file=sys.stderr)
        return 2
    if outcome.status in UNFINISHED:
        print(f"unfinished: {outcome.status}: {outcome.message}")
        if outcome.status == "unrecorded":
            print("to record the missing answers, run the same command with HYMNSTRING_LLM=record and "
                  f"--max-calls N (see --estimate); this folder's runs have made {folder_calls} live calls")
        else:
            print("rerun the same command to resume: recorded answers replay free and stage files are reused; "
                  f"this folder's runs have made {folder_calls} live calls, so pass --max-calls with what is left")
        return 3

    heard, judged = outcome.heard, outcome.judged
    serve = serve_command(judged, heard, args.library if args.library is not None else work_dir() / "library")
    phrases = judged.phrases
    clause = every_phrase_passes_or_is_flagged(judged)
    print("status: done")
    print(f"phrases: {len(phrases)}; passed the round trip: {sum(p.passed for p in phrases)}; "
          f"flagged on the page: {sum(p.flagged for p in phrases)}; "
          f"written by the fallback: {sum(not p.parsed for p in phrases)}")
    print(f"reused from the library (same recording): {sum(p.reused is not None for p in phrases)} phrases")
    print(f"every phrase passes the round-trip check or is flagged: {'yes' if clause else 'no'}")
    print(f"syllable check: {'ok' if judged.syllables.ok else 'problems'}, "
          f"{judged.syllables.syllables_checked} syllables")
    print(f"audio not in the text: {_spans(heard.times.catch_all)}")
    print(calls)
    print(f"page: {judged.page.resolve()}")
    print(f"to fix phrases and save them: {serve}")
    if judged.syllables.ok and clause:
        return 0
    for problem in judged.syllables.problems:
        print(problem)
    for p in phrases:
        if not (p.passed or p.flagged):
            print(f"phrase {p.phrase_id} fails the round-trip check but the page does not flag it")
    return 1
