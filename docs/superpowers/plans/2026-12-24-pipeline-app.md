# Pipeline app Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A local web page that takes a recording and its Coptic text, runs the Slice C pipeline with a step-by-step status, and ends on the review page.

**Architecture:** `python -m hymnstring.app` serves one page on 127.0.0.1. The browser uploads the recording (raw bytes) and the text (a string); the server checks them, shows what a run can spend, and on a click starts `python -m hymnstring.slice_c` as a subprocess with a new `--progress FILE` flag. The page polls a status route built from that file. When the run finishes, the app starts the run's own review-server command and links to it.

**Tech Stack:** Python 3.12 standard library only (`http.server`, `subprocess`, `json`, `hashlib`, `webbrowser`); vanilla HTML, CSS and JavaScript. No new dependency.

**Spec:** the owner's request (2026-12-24): "make a UI to guide a user through the pipeline: a text and mp3 upload field, a step-by-step status update, then show the review page at the end." Design decisions below are the controller's rulings (owner inputs are unavailable; plans start without approval).

## Global Constraints

- Standard library only. No new dependency, no new licence.
- The server binds 127.0.0.1 only. Every request passes `hymnstring.review.server.check_origin(host, origin, port)`; anything else gets 403. Every response carries `Content-Security-Policy: frame-ancestors 'none'` and `Cross-Origin-Resource-Policy: same-origin`.
- JSON routes require `Content-Type: application/json`; the audio upload requires `Content-Type: application/octet-stream` (both force a CORS preflight, which this server never answers). Wrong type: 415.
- Uploads live under `work_dir() / "app"` (git-ignored). Never commit audio, uploads or anything under `work/`.
- Accepted recording suffixes, case-insensitive: `.mp3 .wav .flac .m4a .ogg`. Others: 400 `the recording must be .mp3, .wav, .flac, .m4a or .ogg`. Audio cap 300 MiB (413); text cap 256 KiB (413).
- Claude calls: a run that can call Claude starts only from a click on a button that names its cap. The cap is computed by the server from the estimate (the client never sends a number): pronunciation's missing words K, plus `MAX_TRIES` × lines for the Claude writer; K for rules only.
- Runs always use `HYMNSTRING_LLM=record` with `--max-calls <cap>` (recorded answers replay free; live calls never exceed the cap).
- Tests never call Claude, never set `HYMNSTRING_LLM`, and never run the real audio nodes or a real `hymnstring.slice_c` subprocess: they inject a fake launcher.
- The finished string is labelled with `hymnstring.slice_c.chain.STRING_STATUS` ("written by the chain, not reviewed by a cantor").
- The page shows no pitch, no BPM and no semitones. UI copy is plain English; no node names on screen except in a step's small secondary text.
- Exit codes of `hymnstring.slice_c` (unchanged): 0 done, 1 done with a check problem, 2 bad input or crash, 3 unfinished.

## Review Focus

1. Uploading the same recording and text again: the same job folder is used, finished stages are reused and recorded answers replay with no new calls.
2. A text with a title, verse number or Latin letter: the check step shows the command's line-naming message and nothing runs.
3. A usage limit mid-run (exit 3): the page says so and offers Resume, which relaunches with the calls left of the cap, never more.
4. Reloading the page, or a second tab, during a run: the live status comes back; a second Run or Check is refused (409) while one runs.
5. Ctrl-C on the app during a run: the pipeline gets SIGINT (so it logs its calls), the review server is stopped, and no child process is left.

---

### Task 1: `--progress FILE` on the Slice C command

**Files:**
- Create: `hymnstring/slice_c/progress.py`
- Modify: `hymnstring/slice_c/chain.py` (`hear`, `judge`), `hymnstring/slice_c/command.py` (`run_hymn`, `_parser`, `main`, module docstring)
- Test: `tests/test_slice_c_progress.py`

**Interfaces:**
- Produces (Tasks 2–3 rely on these exact names):
  - `STAGES: tuple[str, ...] = ("text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner", "note_onsets", "pulse_unit", "step_size", "pattern_miner", "hazzat_interpreter", "round_trip_check", "render")`
  - `Progress = Callable[[dict], None]`
  - `file_progress(path: Path) -> Progress`: appends one JSON object per line (UTF-8, `ensure_ascii=False`), flushed and closed per event, each with `"t": round(time.time(), 3)` added. Creates parent folders.
  - `class ProgressWriter` wrapping any `Writer` (`hymnstring.nodes.hazzat_interpreter.loop.Writer`): `write(request)` emits `{"event": "write", "stage": "hazzat_interpreter", "phrase": request.evidence.phrase_id, "try": len(request.tries) + 1}` then returns `inner.write(request)`.
  - Events: `{"event": "start", "stage": S}` before stage S; `{"event": "done", "stage": S, "reused": bool}` after it (`reused` is `not ran` from `run_stage`; always `false` for `hazzat_interpreter`, `round_trip_check`, `render`). A failed stage emits no `done`.
  - `hear(..., progress: Progress | None = None)`, `judge(..., progress: Progress | None = None)`, `run_hymn(..., progress: Progress | None = None)`; `run_hymn` wraps the writer in `ProgressWriter` when `progress` is given.
  - CLI: `--progress PATH` (ignored with `--estimate`). Without it nothing changes.

- [ ] **Step 1: Write the failing tests** in `tests/test_slice_c_progress.py`, reusing `tests/slice_c_helpers.py` (fixture text, recorded store, tiny WAV, stand-in audio nodes) the way `tests/test_slice_c_command.py` does:
  - `test_events_follow_the_stage_order`: a baseline run with `progress=` a list's `append` emits `start`/`done` pairs whose stages, in order, equal `STAGES`, with `write` events between `hazzat_interpreter`'s `start` and `done`, one per writer call, each naming a phrase id of the text and `try >= 1`.
  - `test_second_run_marks_reused_stages`: a second identical run reports `reused: true` for every stage from `text_prep` to `pattern_miner` and `false` for the last three.
  - `test_failed_stage_has_no_done`: with `step_size.NODE` made to raise (as `test_slice_c_command.py` does), the last `start` is `step_size` and no `done` for it exists.
  - `test_cli_progress_file`: `main([... "--interpreter", "baseline", "--progress", str(tmp/"p"/"progress.jsonl")])` exits 0 and every line of the file parses as JSON with a float `t`.
  - `test_no_progress_changes_nothing`: without `--progress` no file is written and the stdout equals the existing command's lines (compare with a run of the same args minus the flag).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_slice_c_progress.py -v -o addopts="" -p no:cacheprovider`. Expected: FAIL (no module `hymnstring.slice_c.progress`).
- [ ] **Step 3: Implement** `progress.py`, then thread `progress` through `hear`'s `stage()` closure, `judge` (interpreter, round trip, render) and `run_hymn`; add the flag to `_parser` and `main` and one line to the module docstring.
- [ ] **Step 4: Run** the new tests, then `tests/test_slice_c_command.py tests/test_slice_c_chain.py tests/test_slice_c_stages.py`, then the whole suite. Expected: all pass; no existing test edited.
- [ ] **Step 5: Commit** `Slice C: --progress FILE writes stage and phrase events`.

### Task 2: the job runner (`hymnstring/app/jobs.py`)

**Files:**
- Create: `hymnstring/app/__init__.py` (one-line docstring), `hymnstring/app/jobs.py`
- Test: `tests/test_app_jobs.py`

**Interfaces:**
- Consumes: Task 1's `STAGES` and event shapes; `chain.read_text(path, "greco_bohairic")`, `chain.check_audio`, `chain.InputError`, `chain.STRING_STATUS`; `command.pronunciation_calls_needed(text, store)`; `hazzat_interpreter.config.MAX_TRIES`; `hazzat_interpreter.store()`; `slice_a.run.work_dir()`; `text_prep.NODE` via `harness.run_node`.
- Produces (Task 3 relies on these exact names):
  - `AUDIO_SUFFIXES = (".mp3", ".wav", ".flac", ".m4a", ".ogg")`, `MAX_AUDIO_BYTES = 300 * 1024 * 1024`, `MAX_TEXT_BYTES = 256 * 1024`.
  - `LABELS: dict[str, str]`, one plain label per stage in `STAGES`: text_prep "Read the text", pronunciation "Work out how each word is pronounced", separation "Load the recording", pitch_contour "Track the melody", lyric_aligner "Find each syllable in the recording", note_onsets "Find where each note starts", pulse_unit "Measure the beat", step_size "Measure the step between notes", pattern_miner "Look for repeated patterns", hazzat_interpreter "Write the notation, line by line", round_trip_check "Check each line by playing it back", render "Build the review page".
  - `app_root() -> Path` = `work_dir() / "app"`.
  - `class JobError(ValueError)`: a message fit for the page.
  - `@dataclass(frozen=True) class Job: id: str; folder: Path; audio: Path; text: Path` with `run_folder` (`folder / "run"`), `progress_file` (`folder / "progress.jsonl"`), `log_file` (`folder / "run-log.txt"`).
  - `create_job(root: Path, upload: Path, audio_name: str, text: str) -> Job`: `JobError` for a bad suffix or an empty text; id = first 16 hex of sha256(f"{audio sha256}\n{text}"); moves the upload to `<root>/<id>/recording<suffix>` (deletes the upload if the folder already holds it) and writes `text.txt` (UTF-8, text exactly as given). Same audio and text → same job.
  - `@dataclass(frozen=True) class Estimate: lines: int; pronunciation_calls: int; claude_cap: int; rules_cap: int; claude_typical: int` (`claude_typical = pronunciation_calls + ceil(1.07 * lines)`).
  - `check_job(job: Job, store: Path) -> Estimate`: `JobError` carrying the `InputError` text (for example `the text: line 2: …`) for a bad text or a recording ffmpeg can't read. Runs only text prep and the audio probe; never the audio stages.
  - `class Runner(root: Path, *, store: Path, library: Path | None, python: str = sys.executable, launch: Callable[..., Any] = subprocess.Popen)` with a lock; at most one pipeline at a time:
    - `start(job: Job, writer: Literal["claude", "baseline"], estimate: Estimate) -> None`: `JobError("a run is already going")` while one runs. Deletes `progress_file`, opens `log_file` for stdout and stderr, launches `[python, "-m", "hymnstring.slice_c", "--audio", job.audio, "--text", job.text, "--out", job.run_folder, "--interpreter", writer, "--max-calls", cap, "--progress", job.progress_file] + (["--library", library] if library else [])` with `env = {**os.environ, "HYMNSTRING_LLM": "record"}`; cap is `estimate.claude_cap` or `estimate.rules_cap`.
    - `resume() -> None`: relaunches the last job and writer with `--max-calls` = cap − live calls of this job's runs since its first start in this Runner (from `run_folder/runs.jsonl` lines appended since then), floored at 0.
    - `cancel() -> None`: SIGINT; after 10 s, `terminate()`; after 5 s more, `kill()`.
    - `status() -> dict`: `{"state": "idle"|"running"|"done"|"unfinished"|"failed"|"cancelled", "job": id|None, "writer", "cap", "elapsed_s", "steps": [{"stage", "label", "state": "waiting"|"running"|"done"|"reused"|"failed", "seconds": float|None, "detail": str}], "message": str, "summary": dict|None, "review_url": str|None, "string_status": STRING_STATUS}`. Steps come from the progress file; the interpreter's `detail` is `line k of N` (k = distinct phrases seen in `write` events, N = `Estimate.lines`), with `, try t` when t > 1. Exit 0 or 1 → `done` (1 adds the log's problem lines to `message`); 2 → `failed`, the running step `failed`, `message` = the log's last non-empty lines (at most 5); 3 → `unfinished`, `message` = the log's `unfinished:` line; killed by our cancel → `cancelled`.
    - On `done`, the runner reads `run_folder/<writer>/summary.json`, keeps `{"lines", "passed", "flagged", "live_calls", "folder_calls"}` from it as `summary`, and starts the review server: `shlex.split(summary["serve"])` launched with stdout piped; the first stdout line (wait at most 20 s) is `review_url`. A failure there sets `message` and leaves `review_url` None; the state stays `done`.
    - `close() -> None`: cancels a running pipeline (as above) and terminates the review server. Starting a new job also terminates the previous review server.
- [ ] **Step 1: Write the failing tests** in `tests/test_app_jobs.py`. A fake launcher records the argv and env and returns a fake process (`poll`, `wait`, `returncode`, `send_signal`, `terminate`, `kill`, `stdout`) whose behaviour each test scripts (it writes progress lines, `runs.jsonl`, `summary.json`, log text). Tests:
  - `test_same_upload_same_job` and `test_bad_suffix_refused` (message exactly as in Global Constraints).
  - `test_check_names_the_bad_line`: a text whose second line is Latin gives `JobError` whose message starts `the text: line 2`.
  - `test_estimate_counts` with the recorded store from `tests/slice_c_helpers.py`: `pronunciation_calls == 0`, `claude_cap == MAX_TRIES * lines`, `rules_cap == 0`; with an empty store, `pronunciation_calls > 0` and both caps include it.
  - `test_start_argv_and_env`: argv as specified, `HYMNSTRING_LLM == "record"`, cap per writer; a second `start` while running raises `JobError`.
  - `test_steps_from_events`: scripted events give `done`, `reused`, `running` states and `line 2 of 3, try 2`.
  - `test_exit_codes`: 2 → `failed` with the log's last lines and the running step failed; 3 → `unfinished`; 0 → `done` with `summary` and the fake review server's first line as `review_url`.
  - `test_resume_uses_what_is_left`: cap 10, a run logging 4 live calls then exit 3 → resume's argv has `--max-calls 6`.
  - `test_cancel_sends_sigint` and `test_close_stops_children`.
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_app_jobs.py -v -o addopts="" -p no:cacheprovider`. Expected: FAIL (no module `hymnstring.app`).
- [ ] **Step 3: Implement** `hymnstring/app/jobs.py`. Read the progress file tolerantly: skip a last line that doesn't parse yet (it may be half-written).
- [ ] **Step 4: Run** the new tests, then the whole suite. Expected: all pass.
- [ ] **Step 5: Commit** `App: jobs, estimate and the pipeline runner`.

### Task 3: the server, the page and the how-to

**Files:**
- Create: `hymnstring/app/server.py`, `hymnstring/app/__main__.py`, `hymnstring/app/static/index.html`, `hymnstring/app/static/app.css`, `hymnstring/app/static/app.js`, `docs/app.md`
- Modify: `docs/slice-c.md` (one line pointing to `docs/app.md`), `README.md` (one line: how to start the app)
- Test: `tests/test_app_server.py`

**Interfaces:**
- Consumes: Task 2's `Runner`, `create_job`, `check_job`, `Job`, `Estimate`, `JobError`, `app_root`, the caps; `review.server.check_origin`.
- Produces:
  - `make_server(runner: Runner, root: Path, *, port: int = 0) -> ThreadingHTTPServer` (daemon threads).
  - Routes (all behind the origin check):
    - `GET /` → `index.html`; `GET /app.js`, `GET /app.css` → the static files with their types; others 404.
    - `POST /api/audio` (octet-stream; header `X-File-Name`, percent-encoded UTF-8; `Content-Length` required, else 411) streams the body to `<root>/.incoming/<random hex><suffix>` → `{"upload": "<token>"}`. Suffix check before reading the body; over the cap → 413 and the partial file deleted.
    - `POST /api/check` `{"upload", "text"}` → `create_job` + `check_job` → `{"job", "estimate": {lines, pronunciation_calls, claude_cap, rules_cap, claude_typical}}`; `JobError` → 400 `{"error"}`; unknown upload token → 404; while a run is going → 409.
    - `POST /api/run` `{"job", "writer"}` (writer `claude` or `baseline`, else 400) → 202; the server re-runs `check_job` to get the caps; 409 while running.
    - `GET /api/status` → `Runner.status()` with `Cache-Control: no-store`.
    - `POST /api/cancel`, `POST /api/resume` → 202 (409 when there is nothing to cancel or resume).
  - CLI: `python -m hymnstring.app [--port N] [--no-browser] [--library DIR]` (library default `work_dir() / "library"`, the folder the review page saves fixes to). Prints `http://127.0.0.1:<port>/`, opens it with `webbrowser.open` unless `--no-browser`; Ctrl-C calls `runner.close()` and exits 0.
- The page (`index.html`, `app.js`, `app.css`), four sections shown in turn, restored from `/api/status` on load:
  1. **Your hymn**: recording file input (`accept=".mp3,.wav,.flac,.m4a,.ogg,audio/*"`); text file input (`.txt`) that fills a textarea (FileReader, UTF-8), or paste into the textarea; one line of rules: "Greco-Bohairic Coptic, one hymn line per line. No title, verse numbers or Latin letters." Button **Check**. Shows the server's error under the form.
  2. **Before it runs**: "N lines. Pronunciation needs K Claude calls." Buttons **Write with Claude** ("about X calls, at most Y, on your Claude plan") and **Write with rules only** ("K Claude calls" or "no Claude calls"). A **Back** link.
  3. **Progress**: one row per step: waiting ○, running (spinner, seconds counting), done ✓ with seconds, reused ✓ "from an earlier run", failed ✗; the interpreter row shows its `detail`. Overall elapsed time. **Cancel** button. Polls `/api/status` every second while running.
  4. **Result**: done → "N lines written: P pass the playback check, F are flagged for review. Claude calls this run: C." plus `string_status`, and **Open the review page** as `<a target="_blank" rel="noopener">` to `review_url` (or the message if none). unfinished → the message and **Resume**. failed → the message in red and **Start again**. cancelled → "Cancelled." and **Start again**.
  - Text set with `textContent` only; no `innerHTML` with server or file data.
- [ ] **Step 1: Write the failing tests** in `tests/test_app_server.py`: the server on port 0 in a thread, with a `Runner` built on Task 2's fake launcher and `tmp_path` as root; requests via `http.client`:
  - `test_foreign_host_and_origin_refused` (403 for `Host: evil.example` and for `Origin: http://evil.example`).
  - `test_wrong_content_type_415`, `test_missing_length_411`, `test_audio_over_cap_413` (monkeypatch the cap small; the partial file is gone), `test_bad_suffix_400`.
  - `test_upload_check_run_status`: upload the tiny WAV from `tests/slice_c_helpers.py`, check with the fixture text (recorded store) → estimate as Task 2; run with `baseline` → 202 and the fake launcher saw `--max-calls 0`; status JSON has 12 steps with the Task 2 labels.
  - `test_check_bad_text_400` (the message starts `the text: line`), `test_run_while_running_409`, `test_unknown_upload_404`.
  - `test_page_has_the_fields`: `GET /` contains `type="file"` twice, a `textarea`, and the `accept` list; every response has both security headers.
  - `test_cli_no_browser_prints_address`: `main(["--no-browser", "--port", "0"])` run in a thread prints one `http://127.0.0.1:` line (stop it by shutting down the server it built; expose a hook or test `_serve` the way `tests/test_review_cli.py` does).
- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_app_server.py -v -o addopts="" -p no:cacheprovider`. Expected: FAIL.
- [ ] **Step 3: Implement** the server, the CLI and the three static files.
- [ ] **Step 4: Write `docs/app.md`**: how to start it; what each section and step means; that Claude calls use the owner's Claude Code login and the button names the cap; where files go (`work/app/<job>/`, reused when the same recording and text come back); Resume after a usage limit; that the strings are "written by the chain, not reviewed by a cantor"; limits (one run at a time, local only, the MMS aligner's CC-BY-NC 4.0 licence, the Slice C known limits by reference); and a short manual check list (upload, check, run, watch the steps, open the review page, play, reload mid-run, cancel). Add the pointer lines to `docs/slice-c.md` and `README.md`.
- [ ] **Step 5: Run** the new tests, then the whole suite. Expected: all pass.
- [ ] **Step 6: Commit** `App: local page to upload, run with step status and open the review page`.
