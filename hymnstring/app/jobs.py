"""The app's core without HTTP: uploads become jobs, a job is checked (text prep and an audio probe only), and one
Slice C pipeline runs at a time as a subprocess, started through an injected `launch` callable (a `Popen` in real
use). `Runner.status()` never blocks: it reads the progress file the command appends to. A watcher thread per run
waits for the pipeline to exit, then reads its summary and starts the review server (also through `launch`).
Jobs live in `<root>/<id>/`: `recording.<suffix>`, `text.txt`, `progress.jsonl`, `run-log.txt` and `run/`."""

import hashlib
import json
import math
import os
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from hymnstring import harness
from hymnstring.contracts import PreparedText
from hymnstring.harness import ContractError
from hymnstring.nodes import text_prep
from hymnstring.nodes.hazzat_interpreter.config import MAX_TRIES
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c.chain import STRING_STATUS, InputError, check_audio, read_text
from hymnstring.slice_c.command import pronunciation_calls_needed
from hymnstring.slice_c.progress import STAGES

AUDIO_SUFFIXES = (".mp3", ".wav", ".flac", ".m4a", ".ogg")
MAX_AUDIO_BYTES = 300 * 1024 * 1024
MAX_TEXT_BYTES = 256 * 1024
CANCEL_TERM_S = 10.0   # after SIGINT, wait this long, then terminate
CANCEL_KILL_S = 5.0    # after terminate, wait this long, then kill
REVIEW_WAIT_S = 20.0   # how long the review server has to print its address
LOG_LINES = 5

LABELS: dict[str, str] = {
    "text_prep": "Read the text",
    "pronunciation": "Work out how each word is pronounced",
    "separation": "Load the recording",
    "pitch_contour": "Track the melody",
    "lyric_aligner": "Find each syllable in the recording",
    "note_onsets": "Find where each note starts",
    "pulse_unit": "Measure the beat",
    "step_size": "Measure the step between notes",
    "pattern_miner": "Look for repeated patterns",
    "hazzat_interpreter": "Write the notation, line by line",
    "round_trip_check": "Check each line by playing it back",
    "render": "Build the review page",
}
PROBLEMS_AFTER = "to fix phrases and save them:"  # the command prints problem lines after this line (exit 1)


def app_root() -> Path:
    return work_dir() / "app"


class JobError(ValueError):
    """A message fit for the page."""


def _one_line(message: object) -> str:
    return " ".join(str(message).split())


@dataclass(frozen=True)
class Job:
    id: str
    folder: Path
    audio: Path
    text: Path

    @property
    def run_folder(self) -> Path:
        return self.folder / "run"

    @property
    def progress_file(self) -> Path:
        return self.folder / "progress.jsonl"

    @property
    def log_file(self) -> Path:
        return self.folder / "run-log.txt"


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def normalise_text(text: str) -> str:
    """Trailing whitespace off every line and no blank lines at the end, so a pasted text and a file of it are one job."""
    lines = [line.rstrip() for line in text.splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines) + "\n" if lines else ""


def create_job(root: Path, upload: Path, audio_name: str, text: str) -> Job:
    """The job for this recording and text: the same pair always gives the same job. Moves `upload` into it (or
    deletes `upload` if the job already holds the recording) and writes the text normalised (`normalise_text`)."""
    suffix = Path(audio_name).suffix.lower()
    if suffix not in AUDIO_SUFFIXES:
        raise JobError("the recording must be .mp3, .wav, .flac, .m4a or .ogg")
    text = normalise_text(text)
    if not text.strip():
        raise JobError("the text is empty")
    upload = Path(upload)
    job_id = hashlib.sha256(f"{_digest(upload)}\n{text}".encode("utf-8")).hexdigest()[:16]
    folder = Path(root) / job_id
    folder.mkdir(parents=True, exist_ok=True)
    audio = folder / f"recording{suffix}"
    if audio.exists():
        upload.unlink(missing_ok=True)
    else:
        shutil.move(str(upload), audio)
    text_path = folder / "text.txt"
    text_path.write_bytes(text.encode("utf-8"))
    return Job(job_id, folder, audio, text_path)


@dataclass(frozen=True)
class Estimate:
    lines: int
    pronunciation_calls: int
    claude_cap: int
    rules_cap: int
    claude_typical: int


def check_job(job: Job, store: Path) -> Estimate:
    """What the job would cost. Runs only the recording probe and text prep; `JobError` names a bad recording or the
    first bad line of the text (`the text: line 2: …`)."""
    try:
        return _check(job, store)
    except JobError:
        if not job.run_folder.exists():  # a job that never ran leaves nothing behind
            shutil.rmtree(job.folder, ignore_errors=True)
        raise


def _check(job: Job, store: Path) -> Estimate:
    try:
        check_audio(job.audio)
        hymn_text = read_text(job.text, "greco_bohairic")
        prepared = harness.run_node(text_prep.NODE, hymn_text.model_dump(mode="json"))
    except InputError as error:
        raise JobError(_one_line(error)) from error
    except ContractError as error:
        raise JobError(f"the text: {_one_line(error).removeprefix('text_prep: ')}") from error
    text = PreparedText.model_validate(prepared)
    lines = len(text.lines)
    calls = pronunciation_calls_needed(text, Path(store))
    return Estimate(lines=lines, pronunciation_calls=calls, claude_cap=calls + MAX_TRIES * lines, rules_cap=calls,
                    claude_typical=calls + math.ceil(1.07 * lines))


@dataclass
class _Run:
    """One launch of the pipeline, as the runner tracks it (guarded by the runner's lock)."""
    job: Job
    writer: str
    cap: int
    estimate: Estimate
    proc: Any
    started: float
    state: str = "running"
    ended: float | None = None
    message: str = ""
    summary: dict | None = None
    review_url: str | None = None
    cancelled: bool = False
    watcher: threading.Thread | None = field(default=None, repr=False)


def _read_events(path: Path) -> list[dict]:
    """The progress lines that parse; a half-written line (the last) is skipped."""
    try:
        raw = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    events = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def _signal_group(proc: Any, sig: int) -> None:
    """Sends `sig` to the process group `proc` leads (it was launched with `start_new_session`)."""
    try:
        os.killpg(proc.pid, sig)
    except (ProcessLookupError, PermissionError):
        pass


def _log_lines(job: Job) -> list[str]:
    try:
        return job.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


class Runner:
    """At most one pipeline at a time. `launch(argv, **kwargs)` is `subprocess.Popen` in real use."""

    def __init__(self, root: Path, *, store: Path, library: Path | None, python: str = sys.executable,
                 launch: Callable[..., Any] = subprocess.Popen, term_after_s: float = CANCEL_TERM_S,
                 kill_after_s: float = CANCEL_KILL_S, review_wait_s: float = REVIEW_WAIT_S,
                 signal_group: Callable[[Any, int], None] | None = None):
        self.root, self.store, self.library, self.python, self.launch = Path(root), Path(store), library, python, launch
        self.term_after_s, self.kill_after_s, self.review_wait_s = term_after_s, kill_after_s, review_wait_s
        self.signal_group = signal_group or _signal_group
        self._lock = threading.RLock()  # guards the state `status()` reads; never held while waiting on a process
        self._ops = threading.Lock()  # serialises start and resume
        self._run: _Run | None = None
        self._review: Any = None
        self._first_lines: dict[str, int] = {}  # job id -> lines of runs.jsonl when this Runner first started it
        self._stoppers: list[threading.Thread] = []
        self.closed = False  # set by `close()`; nothing launches after it

    # -- starting

    def start(self, job: Job, writer: Literal["claude", "baseline"], estimate: Estimate) -> None:
        cap = estimate.claude_cap if writer == "claude" else estimate.rules_cap
        with self._ops:
            self._begin(job, writer, cap, estimate, batch_cap=cap, fresh=True)

    def resume(self) -> None:
        """Relaunches the last job after an unfinished or cancelled run, with what is left of its cap: the live calls
        this Runner's runs of the job have made since it first started the job count against it."""
        with self._ops:
            with self._lock:
                self._refuse_if_running()
                last = self._run
                if last is None:
                    raise JobError("there is nothing to resume")
                if last.state not in ("unfinished", "cancelled"):
                    raise JobError("only a run that did not finish can be resumed")
                left = self._calls_left(last)
            self._begin(last.job, last.writer, left, last.estimate, batch_cap=last.cap, fresh=False)

    def _calls_left(self, run: _Run) -> int:
        """The cap less the live calls this Runner's runs of the job have made since it first started the job."""
        spent = sum(int(line.get("live_calls") or 0)
                    for line in self._run_lines(run.job)[self._first_lines.get(run.job.id, 0):])
        return max(0, run.cap - spent)

    def _refuse_if_running(self) -> None:
        if self._run is not None and self._run.state == "running":
            raise JobError("a run is already going")

    @staticmethod
    def _run_lines(job: Job) -> list[dict]:
        return _read_events(job.run_folder / "runs.jsonl")

    def _begin(self, job: Job, writer: str, max_calls: int, estimate: Estimate, *, batch_cap: int,
               fresh: bool) -> None:
        with self._lock:
            if self.closed:
                raise JobError("the app is shutting down")
            self._refuse_if_running()
        self._stop_review()  # waits on a process, so not under the lock
        argv = [self.python, "-m", "hymnstring.slice_c", "--audio", str(job.audio), "--text", str(job.text),
                "--out", str(job.run_folder), "--interpreter", writer, "--max-calls", str(max_calls),
                "--progress", str(job.progress_file)]
        if self.library:
            argv += ["--library", str(self.library)]
        with self._lock:
            before = self._first_lines.get(job.id)
            try:
                if fresh:
                    self._first_lines[job.id] = len(self._run_lines(job))
                job.progress_file.unlink(missing_ok=True)  # a resumed run's steps are timed from its own start
                job.folder.mkdir(parents=True, exist_ok=True)
                with job.log_file.open("w", encoding="utf-8") as log:
                    # its own process group, so a cancel reaches `claude -p` and ffmpeg too
                    proc = self.launch(argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       env={**os.environ, "HYMNSTRING_LLM": "record"}, start_new_session=True)
            except Exception as error:  # Popen raises OSError and ValueError alike
                if before is None:
                    self._first_lines.pop(job.id, None)
                else:
                    self._first_lines[job.id] = before
                raise JobError(f"the pipeline could not start: {_one_line(error)}") from error
            run = _Run(job, writer, batch_cap, estimate, proc, time.monotonic())
            run.watcher = threading.Thread(target=self._watch, args=(run,), daemon=True)
            self._run = run
            run.watcher.start()

    # -- ending

    def _watch(self, run: _Run) -> None:
        try:
            self._watch_run(run)
        except Exception as error:  # the run must end in some state, or every Run and Check answers 409 for good
            with self._lock:
                if run.state == "running":
                    run.state, run.ended = "failed", time.monotonic()
                    run.message = f"the app lost track of the run: {_one_line(error) or type(error).__name__}"
                    run.summary, run.review_url = None, None
            try:
                self._stop_review()
            except Exception:
                pass

    def _watch_run(self, run: _Run) -> None:
        code = run.proc.wait()
        with self._lock:
            cancelled = run.cancelled
        state, message, summary, url = "cancelled", "", None, None
        if not cancelled:
            state, message = self._end_state(run.job, code)
            if state == "done":
                summary, url, extra = self._finish_done(run)
                message = "\n".join(part for part in (message, extra) if part)
        with self._lock:
            if run.cancelled:  # a cancel that came while we were finishing wins
                state, message, summary, url = "cancelled", "", None, None
            run.state, run.message, run.summary, run.review_url = state, message, summary, url
            run.ended = time.monotonic()
        if state == "cancelled":
            self._stop_review()

    @staticmethod
    def _end_state(job: Job, code: int) -> tuple[str, str]:
        lines = _log_lines(job)
        if code in (0, 1):
            if code == 0:
                return "done", ""
            after = [i for i, line in enumerate(lines) if line.startswith(PROBLEMS_AFTER)]
            return "done", "\n".join(line for line in lines[after[-1] + 1:] if line.strip()) if after else ""
        if code == 3:
            found = [line for line in lines if line.startswith("unfinished:")]
            return "unfinished", found[-1] if found else "the run did not finish"
        tail = [line for line in lines if line.strip()][-LOG_LINES:]
        return "failed", "\n".join(tail) or f"the run stopped with exit code {code}"

    def _finish_done(self, run: _Run) -> tuple[dict | None, str | None, str]:
        path = run.job.run_folder / run.writer / "summary.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            phrases = data["phrases"]
            summary = {"lines": len(phrases), "passed": sum(bool(p["passed"]) for p in phrases),
                       "flagged": sum(bool(p["flagged"]) for p in phrases), "live_calls": data["live_calls"],
                       "folder_calls": data["folder_calls"]}
            serve = shlex.split(data["serve"]) if data.get("serve") else []
        except (OSError, ValueError, KeyError, TypeError) as error:
            return None, None, f"the run finished but its summary could not be read: {_one_line(error)}"
        if not serve:
            return summary, None, "the run finished but gave no review command"
        url, problem = self._start_review(serve)
        return summary, url, problem

    def _start_review(self, argv: list[str]) -> tuple[str | None, str]:
        try:
            proc = self.launch(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        except OSError as error:
            return None, f"the review page could not start: {_one_line(error)}"
        first: list[str] = []
        reader = threading.Thread(target=lambda: first.append(proc.stdout.readline()), daemon=True)
        reader.start()
        reader.join(self.review_wait_s)
        url = first[0].strip() if first else ""
        with self._lock:
            self._review = proc
        if url.startswith("http"):
            return url, ""
        self._stop_review()
        return None, "the review page did not start" + (f": {url}" if url else "")

    # -- stopping

    def cancel(self) -> None:
        """SIGINT to the pipeline's process group now (the command logs its calls); SIGTERM and SIGKILL follow if
        it stays up."""
        with self._lock:
            run = self._run
            if run is None or run.state != "running" or run.cancelled:
                return
            run.cancelled = True
            self.signal_group(run.proc, signal.SIGINT)
            stopper = threading.Thread(target=self._escalate, args=(run.proc,), daemon=True)
            self._stoppers.append(stopper)
        stopper.start()

    def _escalate(self, proc: Any) -> None:
        """After SIGINT: SIGTERM to the group if the leader stays up, then a final SIGKILL to the group however the
        leader went, so a child that ignored or outlived it (`claude -p`, ffmpeg) is not left behind."""
        try:
            proc.wait(timeout=self.term_after_s)
        except subprocess.TimeoutExpired:
            self.signal_group(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=self.kill_after_s)
            except subprocess.TimeoutExpired:
                pass
        self.signal_group(proc, signal.SIGKILL)

    def _stop_review(self) -> None:
        with self._lock:
            proc, self._review = self._review, None
            if self._run is not None:
                self._run.review_url = None
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=self.kill_after_s)
            except subprocess.TimeoutExpired:
                proc.kill()
        if proc.stdout is not None:
            proc.stdout.close()

    def close(self) -> None:
        """Stops the pipeline (as `cancel` does, waiting for it) and the review server; nothing starts afterwards."""
        with self._ops:  # an in-flight start finishes first, so its run is the one cancelled below
            with self._lock:
                self.closed = True
        self.cancel()
        with self._lock:
            stoppers, run = list(self._stoppers), self._run
        for stopper in stoppers:
            stopper.join()
        if run is not None and run.watcher is not None:
            run.watcher.join(timeout=self.review_wait_s + 5)
        self._stop_review()

    def wait(self, timeout: float | None = None) -> bool:
        """Waits for the current run to be finalised (its end state set); True once it has. For tests and shutdown."""
        with self._lock:
            run = self._run
        if run is None:
            return True
        if run.watcher is not None:
            run.watcher.join(timeout)
        with self._lock:
            return run.state != "running"

    # -- status

    def status(self) -> dict:
        with self._lock:
            run = self._run
            snapshot = None if run is None else (run.job, run.writer, run.cap, run.estimate, run.started, run.state,
                                                 run.ended, run.message, run.summary, run.review_url)
            left = self._calls_left(run) if run is not None and run.state in ("unfinished", "cancelled") else None
        if snapshot is None:
            return self._status("idle", None, None, None, 0.0, [], "", None, None, None)
        job, writer, cap, estimate, started, state, ended, message, summary, url = snapshot
        elapsed = round((ended if ended is not None else time.monotonic()) - started, 1)
        steps = self._steps(_read_events(job.progress_file), estimate.lines, state)
        return self._status(state, job.id, writer, cap, elapsed, steps, message, summary, url, left)

    @staticmethod
    def _status(state, job_id, writer, cap, elapsed, steps, message, summary, url, left) -> dict:
        if not steps:
            steps = [{"stage": s, "label": LABELS[s], "state": "waiting", "seconds": None, "detail": ""}
                     for s in STAGES]
        return {"state": state, "job": job_id, "writer": writer, "cap": cap, "elapsed_s": elapsed, "steps": steps,
                "message": message, "summary": summary, "review_url": url, "calls_left": left,
                "string_status": STRING_STATUS}

    @staticmethod
    def _steps(events: list[dict], lines: int, run_state: str) -> list[dict]:
        """A step still running when the run has ended is `failed` after a crash and `waiting` otherwise (an
        unfinished or cancelled run will pick it up again)."""
        begun: dict[str, float] = {}
        finished: dict[str, dict] = {}
        phrases: set[str] = set()
        last_try = 1
        for event in events:
            stage = event.get("stage")
            if event.get("event") == "start":
                begun[stage] = event.get("t", 0.0)
                finished.pop(stage, None)
            elif event.get("event") == "done":
                finished[stage] = event
            elif event.get("event") == "write":
                phrases.add(event.get("phrase"))
                last_try = event.get("try", 1)
        out = []
        for stage in STAGES:
            state, seconds, detail = "waiting", None, ""
            if stage in finished:
                state = "reused" if finished[stage].get("reused") else "done"
                seconds = round(finished[stage].get("t", 0.0) - begun.get(stage, finished[stage].get("t", 0.0)), 1)
            elif stage in begun:
                state = "running"
                seconds = round(max(0.0, time.time() - begun[stage]), 1)
                if run_state == "failed":
                    state = "failed"
                elif run_state in ("unfinished", "cancelled"):
                    state = "waiting"
            if stage == "hazzat_interpreter" and phrases:
                detail = f"line {len(phrases)} of {lines}" + (f", try {last_try}" if last_try > 1 else "")
            out.append({"stage": stage, "label": LABELS[stage], "state": state, "seconds": seconds,
                        "detail": detail})
        return out


def clear_incoming(root: Path) -> None:
    """Uploads left by an earlier app that stopped mid-upload."""
    shutil.rmtree(Path(root) / ".incoming", ignore_errors=True)
