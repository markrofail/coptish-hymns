"""The app's job runner: uploads become jobs, a job is checked, and one pipeline runs at a time through an injected
launcher (a fake here: no real subprocess, no Claude, no audio nodes)."""

import io
import json
import signal
import subprocess
import threading
import types
import time
from pathlib import Path

import pytest

from hymnstring.app import jobs
from hymnstring.app.jobs import Estimate, Job, JobError, Runner, check_job, create_job
from hymnstring.nodes.hazzat_interpreter.config import MAX_TRIES
from hymnstring.slice_c.chain import STRING_STATUS
from hymnstring.slice_c.progress import STAGES
from hymnstring.text import prepare

from tests.slice_c_helpers import fixture_text, recorded_store, tiny_wav

REVIEW_URL = "http://127.0.0.1:5555/"
SERVE = "python -m hymnstring.review --string 'a b' --recording x.wav"
ESTIMATE = Estimate(lines=3, pronunciation_calls=1, claude_cap=10, rules_cap=1, claude_typical=5)


class FakeProc:
    """Stands in for a `Popen`: runs until the test calls `finish`."""

    def __init__(self, stdout: str = ""):
        self.done = threading.Event()
        self.returncode: int | None = None
        self.signals: list[int] = []
        self.group_signals: list[int] = []
        self.terminated = self.killed = False
        self.on_sigint: int | None = None
        self.on_terminate: int | None = None
        self.stdout = io.StringIO(stdout)

    def finish(self, code: int) -> None:
        self.returncode = code
        self.done.set()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.done.wait(timeout):
            raise subprocess.TimeoutExpired("fake", timeout)
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)
        if self.on_sigint is not None:
            self.finish(self.on_sigint)

    def terminate(self):
        self.terminated = True
        if self.on_terminate is not None:
            self.finish(self.on_terminate)

    def kill(self):
        self.killed = True
        if not self.done.is_set():
            self.finish(-9)


def group_signal(proc: FakeProc, sig: int) -> None:
    """Stands in for `os.killpg`: records the signal sent to the process group, and acts on the fake as the
    matching signal would."""
    proc.group_signals.append(sig)
    if sig == signal.SIGINT:
        proc.send_signal(sig)
    elif sig == signal.SIGTERM:
        proc.terminate()
    else:
        proc.kill()


class Launcher:
    """Records each call; a pipeline command gets the next of `pipelines`, the review command `review`."""

    def __init__(self):
        self.calls: list[tuple[list[str], dict]] = []
        self.pipelines: list[FakeProc] = []
        self.review = FakeProc(REVIEW_URL + "\n")
        self.review.on_terminate = -15

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        if "hymnstring.slice_c" in argv:
            proc = FakeProc()
            self.pipelines.append(proc)
            return proc
        return self.review

    def pipeline_argvs(self):
        return [argv for argv, _ in self.calls if "hymnstring.slice_c" in argv]


@pytest.fixture
def launcher():
    return Launcher()


@pytest.fixture
def runner(tmp_path, launcher):
    run = Runner(tmp_path / "app", store=tmp_path / "llm", library=None, launch=launcher, signal_group=group_signal,
                 term_after_s=0.05, kill_after_s=0.05, review_wait_s=1.0)
    yield run
    run.close()


@pytest.fixture
def job(tmp_path) -> Job:
    folder = tmp_path / "app" / "j1"
    folder.mkdir(parents=True)
    return Job("j1", folder, folder / "recording.wav", folder / "text.txt")


def events(job: Job, *lines: dict) -> None:
    with job.progress_file.open("a", encoding="utf-8") as out:
        for line in lines:
            out.write(json.dumps({"t": 100.0, **line}) + "\n")


def log(job: Job, text: str) -> None:
    with job.log_file.open("a", encoding="utf-8") as out:
        out.write(text)


def run_line(job: Job, live: int) -> None:
    job.run_folder.mkdir(parents=True, exist_ok=True)
    with (job.run_folder / "runs.jsonl").open("a", encoding="utf-8") as out:
        out.write(json.dumps({"live_calls": live}) + "\n")


def summary_file(job: Job, writer: str = "claude") -> None:
    folder = job.run_folder / writer
    folder.mkdir(parents=True, exist_ok=True)
    phrases = [{"passed": True, "flagged": False}, {"passed": False, "flagged": True}, {"passed": True, "flagged": False}]
    (folder / "summary.json").write_text(json.dumps({
        "status": "done", "message": "", "live_calls": 4, "folder_calls": 6, "phrases": phrases, "serve": SERVE,
        "extra": "dropped"}), encoding="utf-8")


def finished(runner: Runner) -> dict:
    assert runner.wait(5), "the run never finished"
    return runner.status()


def by_stage(status: dict) -> dict:
    return {step["stage"]: step for step in status["steps"]}


# ---- jobs

def upload(tmp_path: Path, data: bytes = b"audio bytes") -> Path:
    path = tmp_path / "incoming.bin"
    path.write_bytes(data)
    return path


def test_same_upload_same_job(tmp_path):
    root = tmp_path / "jobs"
    first = create_job(root, upload(tmp_path), "Hymn.MP3", "ⲁⲃⲅ\n")
    second = create_job(root, upload(tmp_path), "again.mp3", "ⲁⲃⲅ\n")
    assert second == first and len(first.id) == 16 and int(first.id, 16) >= 0
    assert first.audio == root / first.id / "recording.mp3" and first.audio.read_bytes() == b"audio bytes"
    assert first.text.read_bytes() == "ⲁⲃⲅ\n".encode("utf-8")
    assert not (tmp_path / "incoming.bin").exists()
    assert sorted(p.name for p in first.folder.iterdir()) == ["recording.mp3", "text.txt"]
    other = create_job(root, upload(tmp_path), "hymn.mp3", "ⲁⲃⲅⲇ\n")
    assert other.id != first.id
    assert first.run_folder == first.folder / "run" and first.progress_file.name == "progress.jsonl"
    assert first.log_file.name == "run-log.txt"


def test_bad_suffix_refused(tmp_path):
    path = upload(tmp_path)
    with pytest.raises(JobError) as error:
        create_job(tmp_path / "jobs", path, "hymn.txt", "ⲁⲃⲅ")
    assert str(error.value) == "the recording must be .mp3, .wav, .flac, .m4a or .ogg"


def test_empty_text_refused(tmp_path):
    with pytest.raises(JobError, match="text"):
        create_job(tmp_path / "jobs", upload(tmp_path), "hymn.mp3", "  \n ")


def test_app_root_is_under_the_work_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    assert jobs.app_root() == tmp_path / "app"


def test_labels_cover_every_stage():
    assert list(jobs.LABELS) == list(STAGES)
    assert jobs.LABELS["text_prep"] == "Read the text"
    assert jobs.LABELS["render"] == "Build the review page"


# ---- check

def made(tmp_path, text: str) -> Job:
    wav = tiny_wav(tmp_path / "in.wav", 0.5)
    return create_job(tmp_path / "jobs", wav, "in.wav", text)


def test_check_names_the_bad_line(tmp_path):
    first = fixture_text().text.splitlines()[0]
    job = made(tmp_path, f"{first}\nhello world")
    with pytest.raises(JobError) as error:
        check_job(job, tmp_path / "llm")
    assert str(error.value).startswith("the text: line 2")
    assert "\n" not in str(error.value)


def test_check_refuses_a_recording_ffmpeg_cannot_read(tmp_path):
    bad = tmp_path / "bad.wav"
    bad.write_bytes(b"not audio at all")
    job = create_job(tmp_path / "jobs", bad, "bad.wav", fixture_text().text)
    with pytest.raises(JobError):
        check_job(job, tmp_path / "llm")


def test_estimate_counts(tmp_path):
    hymn = fixture_text()
    prepared = prepare(hymn)
    job = made(tmp_path, hymn.text)
    full = check_job(job, recorded_store(tmp_path, prepared))
    lines = len(prepared.lines)
    assert full.lines == lines and lines > 0
    assert (full.pronunciation_calls, full.rules_cap) == (0, 0)
    assert full.claude_cap == MAX_TRIES * lines
    assert full.claude_typical == -(-107 * lines // 100)

    empty = check_job(job, tmp_path / "empty-store")
    calls = empty.pronunciation_calls
    assert calls > 0 and empty.rules_cap == calls
    assert empty.claude_cap == calls + MAX_TRIES * lines
    assert empty.claude_typical == calls + -(-107 * lines // 100)


# ---- runner

def test_start_argv_and_env(runner, launcher, job, tmp_path):
    runner.start(job, "claude", ESTIMATE)
    argv, kwargs = launcher.calls[0]
    assert argv == [jobs.sys.executable, "-m", "hymnstring.slice_c", "--audio", str(job.audio), "--text", str(job.text),
                    "--out", str(job.run_folder), "--interpreter", "claude", "--max-calls", "10",
                    "--progress", str(job.progress_file)]
    assert kwargs["env"]["HYMNSTRING_LLM"] == "record"
    assert kwargs["stderr"] == subprocess.STDOUT and kwargs["start_new_session"] is True
    assert kwargs["stdout"].closed  # the parent's copy is closed once the child has its own
    with pytest.raises(JobError, match="a run is already going"):
        runner.start(job, "baseline", ESTIMATE)
    assert runner.status()["state"] == "running" and runner.status()["cap"] == 10
    launcher.pipelines[0].finish(3)
    assert runner.wait(5)

    library = tmp_path / "library"
    other = Runner(tmp_path / "app", store=tmp_path / "llm", library=library, python="py", launch=launcher, signal_group=group_signal)
    other.start(job, "baseline", ESTIMATE)
    argv = launcher.pipeline_argvs()[-1]
    assert argv[0] == "py" and argv[argv.index("--interpreter") + 1] == "baseline"
    assert argv[argv.index("--max-calls") + 1] == "1"
    assert argv[-2:] == ["--library", str(library)]
    launcher.pipelines[-1].finish(0)
    other.close()


def test_start_clears_an_old_progress_file(runner, launcher, job):
    events(job, {"event": "start", "stage": "text_prep"})
    runner.start(job, "claude", ESTIMATE)
    assert not job.progress_file.exists()
    assert all(step["state"] == "waiting" for step in runner.status()["steps"])


def test_steps_from_events(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    events(job,
           {"event": "start", "stage": "text_prep"}, {"event": "done", "stage": "text_prep", "reused": False},
           {"event": "start", "stage": "pronunciation"}, {"event": "done", "stage": "pronunciation", "reused": True},
           *[line for stage in STAGES[2:9] for line in ({"event": "start", "stage": stage},
                                                         {"event": "done", "stage": stage, "reused": False})],
           {"event": "start", "stage": "hazzat_interpreter", "t": time.time() - 5},
           {"event": "write", "stage": "hazzat_interpreter", "phrase": "p1", "try": 1},
           {"event": "write", "stage": "hazzat_interpreter", "phrase": "p2", "try": 1},
           {"event": "write", "stage": "hazzat_interpreter", "phrase": "p2", "try": 2})
    with job.progress_file.open("a", encoding="utf-8") as out:
        out.write('{"event": "start", "stage": "round_tr')  # half written: skipped
    status = runner.status()
    steps = by_stage(status)
    assert [s["stage"] for s in status["steps"]] == list(STAGES)
    assert steps["text_prep"]["state"] == "done" and steps["text_prep"]["seconds"] == 0.0
    assert steps["text_prep"]["label"] == "Read the text"
    assert steps["pronunciation"]["state"] == "reused"
    assert steps["pitch_contour"]["state"] == "done"
    assert steps["hazzat_interpreter"]["state"] == "running"
    assert steps["hazzat_interpreter"]["detail"] == "line 2 of 3, try 2"
    assert 4 < steps["hazzat_interpreter"]["seconds"] < 60
    assert steps["round_trip_check"]["state"] == "waiting" and steps["round_trip_check"]["seconds"] is None
    with job.progress_file.open("a", encoding="utf-8") as out:
        out.write("\n")  # the half line is now a whole (and unreadable) one
    events(job, {"event": "write", "stage": "hazzat_interpreter", "phrase": "p3", "try": 1})
    assert by_stage(runner.status())["hazzat_interpreter"]["detail"] == "line 3 of 3"
    launcher.pipelines[0].finish(3)
    runner.wait(5)


def test_exit_two_fails_the_running_step(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    events(job, {"event": "start", "stage": "text_prep"}, {"event": "done", "stage": "text_prep", "reused": False},
           {"event": "start", "stage": "pronunciation"})
    log(job, "one\n\ntwo\nthree\nfour\nfive\nsix\n\n")
    launcher.pipelines[0].finish(2)
    status = finished(runner)
    assert status["state"] == "failed"
    assert status["message"] == "two\nthree\nfour\nfive\nsix"
    assert by_stage(status)["pronunciation"]["state"] == "failed"
    assert by_stage(status)["text_prep"]["state"] == "done"
    assert status["review_url"] is None and status["summary"] is None


def test_exit_three_is_unfinished(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    log(job, "status: x\nunfinished: limit: usage limit reached\nrerun the same command\n")
    launcher.pipelines[0].finish(3)
    status = finished(runner)
    assert status["state"] == "unfinished"
    assert status["message"] == "unfinished: limit: usage limit reached"
    assert launcher.review.terminated is False and len(launcher.calls) == 1


def test_exit_zero_is_done_with_the_review_page(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    log(job, "status: done\n")
    launcher.pipelines[0].finish(0)
    status = finished(runner)
    assert status["state"] == "done" and status["message"] == ""
    assert status["summary"] == {"lines": 3, "passed": 2, "flagged": 1, "live_calls": 4, "folder_calls": 6}
    assert status["review_url"] == REVIEW_URL
    assert status["string_status"] == STRING_STATUS
    argv, kwargs = launcher.calls[-1]
    assert argv == ["python", "-m", "hymnstring.review", "--string", "a b", "--recording", "x.wav"]
    assert kwargs["stdout"] == subprocess.PIPE


def test_exit_one_is_done_and_names_the_problems(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    log(job, "status: done\npage: /x\nto fix phrases and save them: python -m hymnstring.review\n"
             "syllable 4 has no time\nphrase p2 fails the round-trip check but the page does not flag it\n")
    launcher.pipelines[0].finish(1)
    status = finished(runner)
    assert status["state"] == "done" and status["review_url"] == REVIEW_URL
    assert status["message"] == ("syllable 4 has no time\n"
                                 "phrase p2 fails the round-trip check but the page does not flag it")


def test_a_review_server_that_never_speaks(tmp_path, launcher, job):
    launcher.review.stdout = io.StringIO("")
    runner = Runner(tmp_path / "app", store=tmp_path, library=None, launch=launcher, signal_group=group_signal, review_wait_s=0.2,
                    kill_after_s=0.05)
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    launcher.pipelines[0].finish(0)
    status = finished(runner)
    assert status["state"] == "done" and status["review_url"] is None
    assert "review page" in status["message"]
    assert launcher.review.terminated
    runner.close()


def test_resume_uses_what_is_left(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    run_line(job, 4)
    launcher.pipelines[0].finish(3)
    assert finished(runner)["state"] == "unfinished"
    runner.resume()
    argv = launcher.pipeline_argvs()[1]
    assert argv[argv.index("--max-calls") + 1] == "6"
    assert argv[argv.index("--interpreter") + 1] == "claude"
    assert runner.status()["state"] == "running"
    run_line(job, 6)
    launcher.pipelines[1].finish(3)
    finished(runner)
    runner.resume()
    assert launcher.pipeline_argvs()[2][launcher.pipeline_argvs()[2].index("--max-calls") + 1] == "0"
    launcher.pipelines[2].finish(3)


def test_resume_counts_only_runs_since_the_first_start(runner, launcher, job):
    run_line(job, 9)  # an earlier batch, before this Runner started the job
    runner.start(job, "claude", ESTIMATE)
    run_line(job, 3)
    launcher.pipelines[0].finish(3)
    finished(runner)
    runner.resume()
    argv = launcher.pipeline_argvs()[1]
    assert argv[argv.index("--max-calls") + 1] == "7"
    launcher.pipelines[1].finish(3)


def test_resume_needs_an_unfinished_job(runner):
    with pytest.raises(JobError):
        runner.resume()


def test_cancel_sends_sigint(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    proc = launcher.pipelines[0]
    proc.on_sigint = 0  # even a clean exit after our SIGINT is a cancel
    runner.cancel()
    status = finished(runner)
    runner.close()  # waits for the escalation
    assert proc.signals == [signal.SIGINT] and not proc.terminated
    assert proc.group_signals == [signal.SIGINT, signal.SIGKILL]  # the last kill reaches any grandchild
    assert status["state"] == "cancelled" and status["review_url"] is None
    assert len(launcher.calls) == 1


def test_cancel_escalates_to_terminate_then_kill(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    proc = launcher.pipelines[0]
    runner.cancel()
    assert finished(runner)["state"] == "cancelled"
    runner.close()
    assert proc.group_signals == [signal.SIGINT, signal.SIGTERM, signal.SIGKILL]
    assert proc.terminated and proc.killed and proc.returncode == -9

    runner.closed = False  # reopened, to run the second half on the same runner
    runner.start(job, "claude", ESTIMATE)
    proc = launcher.pipelines[1]
    proc.on_terminate = -15
    runner.cancel()
    finished(runner)
    runner.close()
    assert proc.group_signals == [signal.SIGINT, signal.SIGTERM, signal.SIGKILL]
    assert proc.terminated and proc.returncode == -15  # it died on SIGTERM; the final group kill still went out


def test_close_stops_children(tmp_path, launcher, job):
    runner = Runner(tmp_path / "app", store=tmp_path, library=None, launch=launcher, signal_group=group_signal, term_after_s=0.05,
                    kill_after_s=0.05)
    runner.start(job, "claude", ESTIMATE)
    pipeline = launcher.pipelines[0]
    pipeline.on_sigint = -2
    runner.close()
    assert pipeline.group_signals == [signal.SIGINT, signal.SIGKILL] and pipeline.returncode == -2

    other = Job("j2", job.folder.parent / "j2", job.folder.parent / "j2" / "r.wav", job.folder.parent / "j2" / "t.txt")
    other.folder.mkdir()
    runner = Runner(tmp_path / "app", store=tmp_path, library=None, launch=launcher, signal_group=group_signal)
    runner.start(other, "claude", ESTIMATE)
    summary_file(other)
    launcher.pipelines[1].finish(0)
    finished(runner)
    runner.close()
    assert launcher.review.terminated and launcher.review.stdout.closed


def test_a_new_job_stops_the_old_review_server(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    launcher.pipelines[0].finish(0)
    finished(runner)
    assert not launcher.review.terminated
    runner.start(job, "claude", ESTIMATE)
    assert launcher.review.terminated
    assert runner.status()["review_url"] is None
    launcher.pipelines[1].finish(3)


def test_idle_status(runner):
    status = runner.status()
    assert status["state"] == "idle" and status["job"] is None and status["review_url"] is None
    assert status["elapsed_s"] == 0.0 and status["string_status"] == STRING_STATUS
    assert [s["stage"] for s in status["steps"]] == list(STAGES)


def test_real_group_signal_targets_the_process_group(monkeypatch):
    sent = []
    monkeypatch.setattr(jobs.os, "killpg", lambda pgid, sig: sent.append((pgid, sig)))
    jobs._signal_group(types.SimpleNamespace(pid=4242), signal.SIGINT)
    assert sent == [(4242, signal.SIGINT)]

    def gone(pgid, sig):
        raise ProcessLookupError

    monkeypatch.setattr(jobs.os, "killpg", gone)
    jobs._signal_group(types.SimpleNamespace(pid=4242), signal.SIGKILL)  # an exited group is not an error


def test_cancel_while_the_review_server_starts_wins(tmp_path, launcher, job):
    entered, release = threading.Event(), threading.Event()

    class Slow(io.StringIO):
        def readline(self, *args):
            entered.set()
            release.wait(5)
            return REVIEW_URL + "\n"

    launcher.review.stdout = Slow()
    runner = Runner(tmp_path / "app", store=tmp_path, library=None, launch=launcher, signal_group=group_signal,
                    term_after_s=0.05, kill_after_s=0.05, review_wait_s=5.0)
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    launcher.pipelines[0].finish(0)
    assert entered.wait(5)
    runner.cancel()
    release.set()
    status = finished(runner)
    assert status["state"] == "cancelled" and status["review_url"] is None and status["summary"] is None
    assert launcher.review.terminated
    runner.close()


def test_status_does_not_wait_for_the_old_review_server(tmp_path, launcher, job):
    runner = Runner(tmp_path / "app", store=tmp_path, library=None, launch=launcher, signal_group=group_signal,
                    kill_after_s=5.0)
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    launcher.pipelines[0].finish(0)
    finished(runner)
    launcher.review.on_terminate = None  # it ignores terminate: stopping it takes the whole kill wait
    starter = threading.Thread(target=runner.start, args=(job, "claude", ESTIMATE), daemon=True)
    starter.start()
    begun = time.monotonic()
    while not launcher.review.terminated and time.monotonic() - begun < 5:
        time.sleep(0.01)
    assert launcher.review.terminated and starter.is_alive()
    asked = time.monotonic()
    runner.status()
    assert time.monotonic() - asked < 0.5
    launcher.review.finish(-15)
    starter.join(5)
    assert not starter.is_alive()
    launcher.pipelines[1].finish(3)
    runner.close()


def test_resume_is_refused_unless_the_run_did_not_finish(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    with pytest.raises(JobError, match="already going"):
        runner.resume()
    summary_file(job)
    launcher.pipelines[0].finish(0)
    assert finished(runner)["state"] == "done"
    with pytest.raises(JobError, match="did not finish"):
        runner.resume()
    assert len(launcher.pipeline_argvs()) == 1

    runner.start(job, "claude", ESTIMATE)
    launcher.pipelines[1].finish(2)
    assert finished(runner)["state"] == "failed"
    with pytest.raises(JobError, match="did not finish"):
        runner.resume()


def test_resume_after_cancel_uses_the_calls_left(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    run_line(job, 4)
    launcher.pipelines[0].on_sigint = -2
    runner.cancel()
    assert finished(runner)["state"] == "cancelled"
    runner.resume()
    argv = launcher.pipeline_argvs()[1]
    assert argv[argv.index("--max-calls") + 1] == "6"
    launcher.pipelines[1].finish(3)


@pytest.mark.parametrize("error", [FileNotFoundError(2, "No such file or directory", "python"),
                                   ValueError("embedded null byte")])
def test_a_launch_that_fails_leaves_the_runner_startable(runner, launcher, job, error):
    events(job, {"event": "start", "stage": "text_prep"})
    real = launcher.__call__
    boom = {"on": True}

    def flaky(argv, **kwargs):
        if boom["on"]:
            raise error
        return real(argv, **kwargs)

    runner.launch = flaky
    with pytest.raises(JobError, match="could not start"):
        runner.start(job, "claude", ESTIMATE)
    assert runner.status()["state"] == "idle"
    boom["on"] = False
    runner.start(job, "claude", ESTIMATE)  # not refused as "already going"
    assert runner.status()["state"] == "running"
    launcher.pipelines[0].finish(3)


def test_a_summary_without_a_review_command(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    path = job.run_folder / "claude" / "summary.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["serve"]
    path.write_text(json.dumps(data), encoding="utf-8")
    launcher.pipelines[0].finish(0)
    status = finished(runner)
    assert status["state"] == "done" and status["review_url"] is None and status["summary"]["lines"] == 3
    assert status["message"] == "the run finished but gave no review command"


def test_a_failed_start_keeps_the_calls_window(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    run_line(job, 4)
    launcher.pipelines[0].finish(3)
    finished(runner)
    real = launcher.__call__

    def boom(argv, **kwargs):
        raise ValueError("embedded null byte")

    runner.launch = boom
    with pytest.raises(JobError, match="could not start"):
        runner.start(job, "claude", ESTIMATE)  # would move the window past the 4 calls if it were not restored
    assert runner._first_lines[job.id] == 0
    runner.launch = real
    runner.resume()
    argv = launcher.pipeline_argvs()[1]
    assert argv[argv.index("--max-calls") + 1] == "6"
    launcher.pipelines[1].finish(3)


def test_close_stops_later_starts(runner, launcher, job):
    runner.close()
    with pytest.raises(JobError):
        runner.start(job, "claude", ESTIMATE)
    assert launcher.pipeline_argvs() == []


def test_calls_left_in_status(runner, launcher, job):
    assert runner.status()["calls_left"] is None
    runner.start(job, "claude", ESTIMATE)
    run_line(job, 4)
    assert runner.status()["calls_left"] is None  # only a run that stopped can resume
    launcher.pipelines[0].finish(3)
    assert finished(runner)["calls_left"] == 6
    runner.resume()
    assert runner.status()["calls_left"] is None
    launcher.pipelines[1].on_sigint = -2
    runner.cancel()
    assert finished(runner)["calls_left"] == 6


def test_resume_clears_the_old_progress_file(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    launcher.pipelines[0].finish(3)
    finished(runner)
    events(job, {"event": "start", "stage": "text_prep"})
    runner.resume()
    assert not job.progress_file.exists()
    launcher.pipelines[1].finish(3)


def test_trailing_whitespace_makes_no_new_job(tmp_path):
    root = tmp_path / "jobs"
    a = create_job(root, upload(tmp_path), "h.mp3", "ⲁⲃⲅ  \nⲇⲉ")
    b = create_job(root, upload(tmp_path), "h.mp3", "ⲁⲃⲅ\nⲇⲉ\n\n  \n")
    c = create_job(root, upload(tmp_path), "h.mp3", "ⲁⲃⲅ\r\n\r\nⲇⲉ\r\n")
    assert a == b and a.text.read_bytes() == "ⲁⲃⲅ\nⲇⲉ\n".encode("utf-8")
    assert c.id != a.id and c.text.read_text(encoding="utf-8") == "ⲁⲃⲅ\n\nⲇⲉ\n"  # inner blank lines stay


def test_an_unexpected_error_in_the_watcher_ends_the_run(runner, launcher, job):
    runner.start(job, "claude", ESTIMATE)
    summary_file(job)
    real = launcher.__call__

    def boom(argv, **kwargs):
        raise RuntimeError("odd")

    runner.launch = boom
    launcher.pipelines[0].finish(0)
    status = finished(runner)
    runner.launch = real
    assert status["state"] == "failed" and "odd" in status["message"]
    runner.start(job, "claude", ESTIMATE)  # not stuck on "already going"
    launcher.pipelines[1].finish(3)
