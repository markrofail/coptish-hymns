# Separation Bypass Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PLAN.md Phase 2 item 1, version 1. The `separation` node passes the full mix through unchanged as the `Voice`, and every audio node gets one way to read audio files. Done when the bypass passes the full mix through unchanged. The plan's other criterion, pitch error within 10 cents for a separation backend, applies only to backends, and version 1 builds none.

**Architecture:**
- `hymnstring/audio/files.py` reads any audio file through ffmpeg, which is a system tool CLAUDE.md requires, not a Python dependency.
  - `probe` gives the sample rate and duration, from `ffprobe`.
  - `load` decodes to mono float32 at a chosen rate, through an `ffmpeg` pipe.
- The `separation` node uses `probe` and returns a `Voice` that points at the recording itself.
- The `demucs` and `roformer` backends are refused with a clear message.

**Tech Stack:** Python 3.12 (3.11 syntax), numpy, ffmpeg 7.1.1 and ffprobe on the PATH.

**Spec:**
- PLAN.md Phase 2 item 1, and its "Where each part runs".
- CLAUDE.md: "Version 1 skips separation… `bypass` (the default for now)… When bypassed, pitch and pulse run on the full mix", and "Install ffmpeg with Homebrew".
- `hymnstring/contracts/audio.py`: `Recording`, `Voice`, `SeparationBackend`.
- `hymnstring/contracts/inputs.py`: `SeparationInput`.

## Global Constraints

- Work on branch `separation`; never touch `main`.
- **No new Python dependency.** ffmpeg is called as a subprocess, with arguments as a list, never through a shell.
- **No change to any contract.**
- **Never commit audio.** Tests write their audio into `tmp_path`, from `hymnstring.synth.voice.write_wav` or a numpy sine wave.
- Keep to Python 3.11 syntax. Match the surrounding code: short docstrings, frozen dataclasses.
- Hazzat steps and lengths are relative; nothing here touches pitch.
- Run tests with `rtk proxy .venv/bin/python -m pytest`. For exact counts, use `--junitxml` and read the XML.
- End every commit message with a `Co-Authored-By:` line naming the model that wrote the commit, then exactly `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`.

## Review Focus

1. **A file ffmpeg can't read:** missing, empty, not audio, or video with no audio stream. Expect `AudioError` naming the file and ffmpeg's one-line reason, and exit 2 from the node, never a traceback.
2. **ffmpeg not installed.** Expect `AudioError` saying to install ffmpeg with Homebrew (`brew install ffmpeg`).
3. **A path with spaces, non-ASCII characters, or a leading `-`.** Expect it to read correctly, never parsed as an ffmpeg option or split by a shell.
4. **Stereo, or a sample rate other than the one asked for.** `load` gives mono at the asked rate, with the expected number of samples to within one.
5. **A non-bypass backend.** Expect the node to exit 2, saying the backend isn't built in version 1 and to use `bypass`.

---

### Task 1: Reading audio files

**Files:**
- Create: `hymnstring/audio/__init__.py`, `hymnstring/audio/files.py`
- Test: `tests/test_audio_files.py`

**Interfaces:**
- Produces, in `hymnstring/audio/files.py` (re-exported from `hymnstring.audio`):
  - `AudioError(Exception)`;
  - `AudioInfo(sample_rate_hz: int, duration_s: float, channels: int)`, a frozen dataclass;
  - `probe(path: Path) -> AudioInfo`;
  - `load(path: Path, sample_rate_hz: int) -> np.ndarray`, which returns a 1-D float32 array, mono, in -1 to 1.

**Behaviour:**
- **`probe`** runs `ffprobe -v error -select_streams a:0 -show_entries stream=sample_rate,channels:format=duration -of json -i <path>` and reads the JSON.
  - No audio stream, a missing field, or a non-zero exit is an `AudioError` naming the path, with ffprobe's last stderr line.
  - `duration_s` comes from `format.duration`.
- **`load`** runs `ffmpeg -v error -nostdin -i <path> -f f32le -ac 1 -ar <rate> -`, reading stdout into `np.frombuffer(..., dtype="<f4")`.
  - A non-zero exit, or no samples, is an `AudioError` naming the path.
- **Paths.** Pass the path as `str(path.resolve())`, so a leading `-` becomes `/…/-name`.
- **ffmpeg missing.** If `ffmpeg` or `ffprobe` isn't on the PATH (`shutil.which`), raise `AudioError("ffmpeg is not installed; install it with Homebrew: brew install ffmpeg")`.

- [ ] **Step 1: Write the failing tests** in `tests/test_audio_files.py`. Write audio into `tmp_path`:
  - **`probe` on a WAV:** a 1.5 s, 44100 Hz mono sine at 220 Hz, written with `write_wav`, gives `AudioInfo(44100, 1.5, 1)` (duration within 0.01 s).
  - **`probe` on stereo and FLAC:**
    - make a stereo WAV with Python's `wave` module, and check `channels == 2`;
    - make a FLAC copy with `ffmpeg -i in.wav out.flac` in the test, and check `probe` gives the same rate and duration as the WAV.
  - **`load` resamples:** the 44100 Hz sine, loaded at 16000 Hz, has `round(1.5 * 16000)` samples, within 1. Its dominant frequency is 220 Hz within 2 Hz: take the argmax of `np.fft.rfft` over the whole signal.
  - **`load` downmixes:** a stereo file whose two channels are +x and −x loads at its own rate as mono, near zero (max absolute value under 1e-4).
  - **Awkward paths:** a file named `-odd name ⲁ.wav` is probed and loaded correctly.
  - **`AudioError` naming the path for:** a missing file; an empty file; a text file renamed `.wav`. Each message contains the file name.
  - **ffmpeg missing:** with `monkeypatch` setting `shutil.which` to return `None` in the module, `probe` raises `AudioError` mentioning `brew install ffmpeg`.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Read audio files through ffmpeg"`.

### Task 2: The separation node's bypass

**Files:**
- Modify: `hymnstring/nodes/separation/__init__.py`
- Test: `tests/test_separation_node.py`

**Interfaces:**
- Consumes: `probe` and `AudioError` from Task 1; `SeparationInput`, `Voice`; `ContractError` and `Node` from `hymnstring.harness`.
- Produces: `run(given: SeparationInput) -> Voice`, and `NODE = Node("separation", SeparationInput, Voice, run)`.

**Behaviour:**
- **`backend == "bypass"`:** return `Voice(path=given.recording.path, sample_rate_hz=info.sample_rate_hz, duration_s=info.duration_s, backend="bypass", accompaniment_path=None)`, where `info = probe(Path(given.recording.path))`.
- **Any other backend:** raise `ContractError("separation: the <backend> backend isn't built in version 1; use bypass")`.
- **An `AudioError`:** becomes `ContractError(f"separation: {error}")`.
- **`tests/test_graph.py`:** its unbuilt-node test must use a node that is still unbuilt. If it uses `separation`, move it to another unbuilt node, such as `pitch_contour`, as the pronunciation milestone did.

- [ ] **Step 1: Write the failing tests** in `tests/test_separation_node.py`:
  - **Bypass:** on a WAV written into `tmp_path`, `run_node(NODE, {"recording": {"path": …}, "backend": "bypass"})` returns a `Voice` whose `path` is the input path unchanged, as a string, with `sample_rate_hz == 44100`, `duration_s` within 0.01 of the true length, `backend == "bypass"` and `accompaniment_path is None`.
  - **The audio file is unchanged:** its bytes are the same before and after.
  - **Exit 2 with no traceback**, running `python -m hymnstring.nodes.separation` as a subprocess, for each of:
    - `"backend": "demucs"`, with the message naming demucs and bypass;
    - a missing recording, with the message naming the file;
    - a text file given as the recording.
  - **The default backend:** a payload without `backend` is bypassed.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Pass the full mix through as the voice when separation is bypassed"`.
