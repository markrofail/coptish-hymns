# Pitch Contour Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PLAN.md Phase 2 item 2. The `pitch_contour` node reads the `Voice` and gives pitch every 10 ms with a confidence, from RMVPE through onnxruntime, plus the vibratos it finds, each with a rate and a width.

**Done when** (PLAN.md), on synthetic steps, glides and vibrato at several speeds and noise levels:
- the median pitch error is under 20 cents;
- at least 90% of planted vibratos are found;
- under 5% of the reported vibratos are false alarms.

**Architecture:**
- **Audio.** `hymnstring/audio/files.py` loads the voice at 16 kHz mono. Task 1 first fixes the parked faults in `decoded_duration`.
- **Weights.** `hymnstring/models.py` keeps model weights in a cache outside the repo, and fetches them only on an explicit command, checking their SHA-256.
- **Tracking.** `rmvpe.py` runs the ONNX graph over 60 s windows and decodes its salience into f0 and confidence.
- **Vibrato.** `vibrato.py` finds vibrato in the f0 track with numpy alone.
- **Scoring.** `evaluate.py` scores the node on synthetic hymns against the synthesiser's true values.

**Tech Stack:**
- Python 3.12, written in 3.11 syntax, with numpy 1.26.4.
- **New:** onnxruntime 1.23.2, MIT, which has a cp312 macOS x86_64 wheel. Its dependencies are coloredlogs and humanfriendly (MIT), flatbuffers (Apache-2.0), protobuf, sympy and mpmath (BSD). None of these licences is new to the project.
- ffmpeg 7.1.1.

**Spec:**
- PLAN.md Phase 2 item 2, and "Where each part runs" (RMVPE on this computer).
- CLAUDE.md:
  - "Prefer ONNX routes".
  - "Keep model weights in a cache outside the repo".
  - "Keep the lighter fallbacks only as optional alternatives behind one config setting".
  - "Never quantise to semitones, absolute pitches or BPM".
- `hymnstring/contracts/audio.py`: `Voice`, `PitchTrack`, `Vibrato`.
- `hymnstring/synth/` and its `GroundTruth`: the true pitch track, and each planted vibrato as a `Vibrato` span over its note. The docstring of `random_hymns.py` says some planted vibratos are shorter than two cycles.

**The model, checked in a spike on this Mac (2026-11-12):**
- **Source.** Scicom-intl/rmvpe-onnx, revision `df25b8a1296f183d0bd8ddabeb616f0dcbf26d54`, file `rmvpe.onnx`, 185845903 bytes, SHA-256 `648e1a7bf3795f39498841d35c2a100ab4997c045e7d5ed555b02aef0f3dfa32`.
- **Licence.** MIT. The weights are RVC-Project's `rmvpe.pt`, from Dream-High/RMVPE (Apache-2.0).
- **Input and output.** Input `audio` is float32 `[1, N]` at 16 kHz. Output `salience` is float32 `[1, T, 360]`, with `T = N // 160 + 1`, and frame `i` centred at `i × 10 ms`. The mel front end is inside the graph, computed in fp32.
- **Decoding:**
  - `CENTS = 1997.3794084376191 + 20 × arange(360)`, in cents above 10 Hz.
  - Take the argmax bin. Average `CENTS` over the 9 bins around it (clipped to 0–359), weighted by salience clamped at 0 or above.
  - `f0 = 10 × 2^(cents / 1200)`.
  - The confidence is the frame's maximum salience. A frame is voiced when that is over 0.35.
- **Measured:**
  - **Accuracy.** On 18 synthetic hymns, clean, with noise at 10 dB plus echo, and with noise at 0 dB, the median error is 1.4 cents, the 90th percentile 4.3 cents, and voicing is right in about 99% of frames.
  - **Speed.** With 4 threads, 0.03 s of compute per second of audio.
  - **Memory.** A 183 s file peaks at 1.5 GB.
  - **Windows.** 60 s windows with 2 s of context either side match a whole pass to a median of 0.01 cents (99% of frames within 0.4 cents).
  - **Empty audio.** It crashes the graph's reflect pad. One sample is enough.

## Global Constraints

- Work on branch `pitch-contour`; never touch `main`.
- **Exactly one new dependency, `onnxruntime==1.23.2`.**
  - Add it to `pyproject.toml`.
  - Add it and its new dependencies to `requirements.lock`, at the versions pip installs: coloredlogs 15.0.1, flatbuffers 25.12.19, humanfriendly 10.0, mpmath 1.3.0, protobuf 7.36.2, sympy 1.14.0.
  - Install it into `.venv` with `.venv/bin/pip install onnxruntime==1.23.2`.
  - Nothing else: no librosa, soundfile, scipy or torch.
- **No change to any contract.**
- **Never commit audio or weights.**
  - Weights live under `HYMNSTRING_MODELS`, or `~/.cache/hymnstring/models` when it is unset.
  - Tests write audio into `tmp_path`, or keep it in memory.
- **Tests never use the network.**
  - Tests that need the RMVPE weights use one shared fixture. It skips with a reason naming `python -m hymnstring.models fetch rmvpe` when the weights are missing.
  - On this Mac the weights are already in the cache.
- **Pitch stays relative and continuous.** f0 is in Hz as measured, and cents are only differences. Never round to semitones or to a scale.
- **Path convention** (`hymnstring/audio/__init__.py`): paths in contracts pass through exactly as given, and a relative path is relative to the node's working directory.
- Keep to Python 3.11 syntax: no PEP 695. Match the surrounding code: short docstrings, frozen dataclasses, `ContractError` for bad input and exit 2.
- **Tests.** Run them with `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider`. For exact counts, add `--junitxml=…` and read the XML.
- End every commit message with exactly these two lines:
  - `Co-Authored-By: <the model that wrote the commit> <noreply@anthropic.com>`
  - `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. **Missing or damaged weights:**
   - A missing file, a truncated file, or one with the wrong SHA-256 gives `ModelError`, which names the file and the fetch command. The node exits 2 with no traceback.
   - An interrupted fetch never leaves a partial file at the model's path.
2. **Very short or empty audio.**
   - Audio shorter than one hop, even one sample, gives a track of `N // 160 + 1` frames.
   - Empty audio is already an `AudioError` from `load`, and becomes exit 2.
3. **A long recording,** such as a 13-minute lesson:
   - It runs in windows, so memory doesn't grow with length.
   - The seams don't move the track: 99% of frames are within 1 cent of a whole pass.
   - A short tail is folded into the window before it.
4. **Stereo, 44.1 kHz or MP3 input** is decoded to 16 kHz mono, and the frame count follows the decoded length.
5. **Quick alternating notes, glides and steps aren't vibrato.** The false-alarm figure is scored on random hymns, which contain fast passages. A silence splits a vibrato span.

---

### Task 1: Close the parked faults in `decoded_duration`

These are the separation review's parked findings A to D (ledger: Important A and Minors B, C and D).

**Files:**
- Modify: `hymnstring/audio/files.py` (`decoded_duration`)
- Test: `tests/test_audio_files.py`

**Interfaces:** Unchanged.

**Behaviour:**
- **A. No deadlock on a long stderr.** ffmpeg's stderr goes to an unnamed temporary file (`tempfile.TemporaryFile`), never a pipe. It is read after the process exits, for the error message.
- **B. Kill on interruption.** If anything is raised while reading stdout (`KeyboardInterrupt` included), kill ffmpeg before leaving, then re-raise.

- [ ] **Step 1: Write the failing tests:**
  - **A.** Monkeypatch `files._decode_command` to return `[sys.executable, "-c", "import sys; sys.stderr.write('x' * 300000); sys.stdout.buffer.write(bytes(32000))"]`. `decoded_duration` on any existing file returns 1.0 (32000 bytes / 4 / 8000 Hz) within 10 s. Run it in a thread, and fail if `join(10)` leaves it alive.
  - **B.** Monkeypatch `_decode_command` to a Python child that writes stdout forever. Make the read loop raise: for example, wrap `subprocess.Popen` so its `stdout.read` raises `KeyboardInterrupt` on the second call. Assert `KeyboardInterrupt` reaches the caller, and that the child has exited (`poll()` is not None) when it does.
  - **C.** The existing ffmpeg-missing test also covers `decoded_duration`. Parametrise it over `probe`, `load` and `decoded_duration`.
  - **D.** The VBR MP3 test also asserts that `probe(path).duration_s` is more than 1 s away from the decoded length, so the test shows why the decoded length is used.
- [ ] **Step 2: Run them to see A and B fail, then implement.** C and D pass already: they strengthen the tests.
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Never let ffmpeg's stderr stall decoded_duration, and kill ffmpeg when interrupted"`.

### Task 2: Model weights, outside the repo

**Files:**
- Create: `hymnstring/models.py`, `tests/test_models.py`
- Modify: `pyproject.toml`, `requirements.lock`

**Interfaces:**
- **`ModelError(Exception)`.**
- **`Weights`,** a frozen dataclass with these fields:
  - `name: str`;
  - `relative_path: str`;
  - `url: str`;
  - `size: int`;
  - `sha256: str`;
  - `licence: str`.
- **`RMVPE`.** `Weights("rmvpe", "rmvpe/rmvpe.onnx", <the Spec's revision-pinned resolve URL>, 185845903, "648e1a7b…", "MIT: RVC-Project rmvpe.pt, from Dream-High/RMVPE (Apache-2.0); ONNX export by Scicom-intl")`. Give the URL and the SHA-256 in full.
- **`KNOWN = {"rmvpe": RMVPE}`.**
- **`models_root() -> Path`:** `HYMNSTRING_MODELS`, else `~/.cache/hymnstring/models`.
- **`weights_path(weights: Weights) -> Path`:**
  - Returns the cached file when it exists with the right size.
  - Otherwise raises `ModelError(f"{weights.name} weights missing or incomplete at {path}; fetch them with: python -m hymnstring.models fetch {weights.name}")`.
  - It never hashes and never downloads, so it stays fast.
- **`fetch(weights: Weights) -> Path`:**
  - Downloads with `urllib.request`, which also accepts a `file://` URL, sending User-Agent `hymnstring (model fetch)`.
  - Streams into a temporary file in the same folder, hashing as it goes.
  - Checks size and SHA-256, then `os.replace`s the temporary file onto the path.
  - On any failure it removes the temporary file and raises `ModelError` naming the URL and what was wrong.
  - It does nothing when the file is already there and verifies.
- **`verify(weights: Weights) -> Path`:** hashes the cached file, and raises `ModelError` on a mismatch.
- **The CLI.** `python -m hymnstring.models fetch NAME` and `python -m hymnstring.models check NAME`.
  - Each prints the path and exits 0.
  - On `ModelError` it prints the message to stderr and exits 2.
  - An unknown name lists the known ones and exits 2.

- [ ] **Step 1: Write the failing tests,** each with `HYMNSTRING_MODELS` pointing into `tmp_path`, and a small source file served by a `file://` URL in a test `Weights`:
  - `fetch` then `weights_path` gives the file, with the same bytes.
  - A wrong SHA-256 or size makes `fetch` raise `ModelError`. Nothing is left at the path, and no temporary file is left in the folder.
  - A missing URL behaves the same way.
  - `weights_path` on a missing or truncated file raises `ModelError` whose message contains `python -m hymnstring.models fetch`.
  - `verify` catches a same-size file with one byte changed.
  - The CLI: `check` on a missing file exits 2 with the fetch hint on stderr and no traceback. `fetch nosuch` exits 2 and lists `rmvpe`.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Add the dependency.**
  - Add `onnxruntime==1.23.2` to `pyproject.toml`'s dependencies.
  - Add it, with the six versions from Global Constraints, to `requirements.lock`, in alphabetical order.
  - Run `.venv/bin/pip install onnxruntime==1.23.2`, and check that `.venv/bin/python -c "import onnxruntime, numpy; print(onnxruntime.__version__, numpy.__version__)"` prints `1.23.2 1.26.4`.
- [ ] **Step 4: Run the whole suite and commit:** `git commit -m "Keep model weights in a cache outside the repo, fetched and checked on request"`.

### Task 3: RMVPE: pitch every 10 ms

**Files:**
- Create: `hymnstring/nodes/pitch_contour/config.py`, `hymnstring/nodes/pitch_contour/rmvpe.py`, `tests/test_pitch_rmvpe.py`
- Modify: `tests/conftest.py` (the shared `rmvpe_weights` fixture)

**Interfaces:**
- **`config.py`,** the one place for the node's settings:
  - `BACKEND = "rmvpe"`: the setting a lighter fallback would hide behind, per CLAUDE.md;
  - `VOICING_THRESHOLD = 0.35`;
  - `THREADS = 4`;
  - `WINDOW_S = 60`;
  - `CONTEXT_S = 2`;
  - `RATE_HZ = 16000`;
  - `HOP = 160`.
- **`decode(salience: np.ndarray) -> tuple[np.ndarray, np.ndarray]`:**
  - Takes salience of shape `[T, 360]`.
  - Returns `(f0_hz, confidence)`, both `[T]` float64.
  - `f0_hz` is NaN where `confidence <= VOICING_THRESHOLD`.
  - `confidence` is clipped to 0–1.
- **`salience(samples: np.ndarray) -> np.ndarray`:**
  - Takes 16 kHz mono float32 samples and returns `[N // 160 + 1, 360]`.
  - Runs in windows of `WINDOW_S`, each with `CONTEXT_S` of audio either side, keeping each window's own frames.
  - A tail shorter than 1 s (100 frames) is folded into the window before it.
  - Every window passed to the graph has at least one sample.
- **`track(samples: np.ndarray) -> tuple[np.ndarray, np.ndarray]`:** `decode(salience(samples))`.
- **The session.** One `onnxruntime.InferenceSession` per process, built lazily from `weights_path(RMVPE)` with `THREADS` intra-op threads and the CPU provider. `functools.cache` is fine.

- [ ] **Step 1: Write the failing tests:**
  - **`decode`, with no model:**
    - A salience that is 1.0 at bin 100 and 0 elsewhere gives `f0 = 10 × 2^((1997.379… + 2000) / 1200)` within 1e-6 relative, and confidence 1.0.
    - Equal salience at bins 100 and 101 gives the midpoint in cents.
    - A frame whose maximum is 0.2 gives NaN f0 and confidence 0.2.
    - A peak at bin 0 or 359 doesn't index out of range.
    - Salience above 1 or below 0 is clipped in the confidence.
  - **With the model** (`rmvpe_weights` fixture):
    - A 220 Hz sine at 16 kHz, 2 s, amplitude 0.3, tracks within 10 cents in its middle second.
    - The frame count is `N // 160 + 1` for N = 1, 159, 160, 32000 and 32001.
  - **Seams.** 150 s of synthetic singing: `random_hymn` seeds joined, or one long `SynthSettings` hymn at 16 kHz. Windowed `salience` with `WINDOW_S` 60 agrees with one whole pass: voicing agrees in at least 99.5% of frames, and 99% of frames voiced in both are within 1 cent. Pass the whole-pass settings in through a parameter or monkeypatch, without changing the module default.
  - **A short tail.** For a length that leaves a 0.3 s tail, the tail is folded in and no window is empty.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Track pitch every 10 ms with RMVPE through onnxruntime, in 60 s windows"`.

### Task 4: Vibrato, found in the pitch track

**Files:**
- Create: `hymnstring/nodes/pitch_contour/vibrato.py`, `tests/test_pitch_vibrato.py`

**Interfaces:**
- **`find_vibrato(f0_hz: np.ndarray, hop_s: float) -> tuple[Vibrato, ...]`:**
  - Takes f0 with NaN where silent.
  - Returns non-overlapping spans in time order.
  - `rate_hz` is the span's median window rate.
  - `width_cents` is its median peak-to-peak width.
- **`VibratoScore(planted: int, measurable: int, found: int, reported: int, false_alarms: int)`,** a frozen dataclass, with properties `recall` (found / measurable) and `false_alarm_rate` (false_alarms / reported, 0 when nothing is reported).
- **`score_vibrato(truth: tuple[Vibrato, ...], got: tuple[Vibrato, ...]) -> VibratoScore`:**
  - A planted span is **measurable** when it lasts at least two cycles of its own rate (`2 / rate_hz`).
  - It is **found** when the reported spans together cover at least half of it.
  - A reported span is a **false alarm** when less than half of it lies inside the union of all planted spans, measurable or not.
  - So reporting a planted span too short to measure is never a false alarm, and missing one never costs recall.

**The detector:** an outline. Its thresholds are tuned in Step 3; nothing else is left open.
1. **Cents and runs.** Turn f0 into cents above 10 Hz. Bridge silent gaps of at most 3 frames by linear interpolation. Split the track into runs at longer gaps; a vibrato never spans a silence.
2. **Windows.**
   - Slide a window of `WINDOW_S` seconds through each run, in steps of `STEP_S`. Start with a window of 0.4 s and a step of 0.02 s.
   - Subtract the window's least-squares line from it, leaving the residual.
   - Take the normalised autocorrelation of the residual over lags for 3–9 Hz.
   - Its highest peak gives the rate (`1 / (lag × hop)`, refined by fitting a parabola through the peak) and the periodicity `ρ`.
   - The width is `2√2 × std(residual)`: peak to peak, for a sinusoid.
3. **Accept** a window when all three hold:
   - `ρ ≥ RHO`;
   - `MIN_WIDTH ≤ width ≤ MAX_WIDTH`;
   - its pitch moves like a sine, not by steps: under `MAX_STEEP` of its frame-to-frame changes exceed `STEEP × width × π × rate × hop`. That bound is the steepest a sine of that width and rate can move; a step between quick notes moves faster.
4. **Spans.** The frames of accepted windows form spans. Merge spans less than one cycle apart. Drop a span shorter than two cycles of its rate.
5. **Tunables.** `WINDOW_S`, `STEP_S`, `RHO`, `MIN_WIDTH`, `MAX_WIDTH`, `STEEP` and `MAX_STEEP` are module constants, each with a comment saying how it was chosen.

- [ ] **Step 1: Write the failing tests:**
  - **`score_vibrato`,** on hand-built spans: found at exactly half covered; a span too short to measure is neither required nor a false alarm; two adjacent planted spans are found by one reported span; a reported span 40% inside planted vibrato is a false alarm.
  - **Hand-made tracks,** at a hop of 0.01:
    - 2 s of steady pitch: no vibrato.
    - 2 s of a 5.5 Hz, 100-cent peak-to-peak sine on a held note: one span covering at least 90% of it, rate within 0.3 Hz, width within 15%.
    - The same at 4.5 Hz with 60 cents, and at 6.5 Hz with 140 cents: found.
    - Quick alternating notes 0.1 s long, 150 cents apart, with 0.04 s slides: no vibrato.
    - A glide of 300 cents over 0.5 s: no vibrato.
    - A sine broken by 0.2 s of silence: two spans, or none for a half too short.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Tune on synthetic hymns, and keep the held-out seeds for Task 5.**
  - Tune the constants on the RMVPE tracks of `random_hymn` seeds 0–199, made with Task 5's conditions (write a tuning script under `.superpowers/`, not committed).
  - Seeds 1000–1199 are held out: never look at them while tuning.
  - Write the constants into `vibrato.py`, with the dev-set recall and false-alarm rate in their comments.
  - If no setting reaches recall ≥ 0.92 and a false-alarm rate ≤ 0.03 on the dev seeds, stop and report DONE_WITH_CONCERNS with the best trade-offs found. Don't loosen the scoring rules.
- [ ] **Step 4: Run the whole suite and commit:** `git commit -m "Find vibrato in the pitch track: periodic, sine-like swings of 3 to 9 Hz"`.

### Task 5: The node, and its score on synthetic hymns

**Files:**
- Modify: `hymnstring/nodes/pitch_contour/__init__.py`
- Create: `hymnstring/nodes/pitch_contour/evaluate.py`, `tests/test_pitch_contour_node.py`
- Modify: `tests/test_graph.py` (its unbuilt-node test must use a node that is still unbuilt)

**Interfaces:**
- **`run(voice: Voice) -> PitchTrack`.** `NODE = Node("pitch_contour", Voice, PitchTrack, run)`.
- **`evaluate.py`:**
  - `conditions(seed: int) -> SynthSettings`.
  - `PitchScore(frames: int, median_cents: float, p90_cents: float, voiced_recall: float, voiced_false_alarm: float)`, a frozen dataclass.
  - `score_pitch(truth: PitchTrack, got: PitchTrack) -> PitchScore`.
  - `evaluate(seeds: range) -> tuple[PitchScore, VibratoScore]`, pooled over the seeds.
  - CLI: `python -m hymnstring.nodes.pitch_contour.evaluate --first-seed 1000 --count 200`, printing pitch and vibrato figures overall and per condition. It ends with one line per Done-when criterion, with its number and `PASS` or `FAIL`.

**Behaviour:**
- **`run`:**
  - `BACKEND` other than `rmvpe` raises `ContractError("pitch_contour: the <b> backend isn't built in version 1; use rmvpe")`.
  - Loads `voice.path` as given (the path convention) with `load(path, RATE_HZ)`.
  - `track`s the samples, then `find_vibrato(f0, 0.01)`.
  - Returns `PitchTrack(hop_s=0.01, f0_hz=<None where NaN>, confidence=…, vibrato=…)`.
  - `AudioError` and `ModelError` become `ContractError(f"pitch_contour: {error}")`, so the node exits 2.
- **`conditions(seed)`:**
  - Starts from `random_settings(seed, phrases)` with `hop_s=0.01`.
  - `sample_rate_hz` is 16000, except 44100 for every fifth seed, to test resampling.
  - Noise: none, 20, 10 or 0 dB, by `seed % 4`.
  - Echo: `echo_rt60_s=1.2` on odd seeds.
- **`score_pitch`:**
  - The median and 90th percentile of |1200·log2(got/true)| over frames voiced in both. Truth frame i and node frame i are both at i × 10 ms.
  - Voiced recall: the share of truth-voiced frames that are voiced.
  - Voiced false alarm: the share of truth-silent frames that are voiced.
- **`tests/test_graph.py`:** move `test_unbuilt_node_stops_after_checking_its_input` to another unbuilt node that has an example input in `fixtures/contracts/`, keeping what it checks.

- [ ] **Step 1: Write the failing tests** (those needing the model use `rmvpe_weights`):
  - **The node on a synthetic hymn** (seed 3, clean, at 16 kHz, written with `write_wav` into `tmp_path`):
    - the output passes `PitchTrack` validation;
    - it has `N // 160 + 1` frames;
    - its median error against the truth is under 20 cents.
  - **The same hymn at 44.1 kHz, in stereo** (duplicate the channel): the same frame count as the decoded length at 16 kHz gives, and the same median within 1 cent.
  - **CLI.** `python -m hymnstring.nodes.pitch_contour --in voice.json` on that WAV exits 0, and prints JSON that validates as a `PitchTrack`.
  - **Exit 2, with no traceback, for:**
    - a missing audio file;
    - a text file given as audio;
    - weights missing, with `HYMNSTRING_MODELS` pointing at an empty `tmp_path`; the message names the fetch command.
  - **`score_pitch`,** with no model: hand-made tracks give the expected median, recall and false alarm. A frame silent in either track is left out of the error.
  - **Done when, on a small held-out sample.** `evaluate(range(1000, 1024))` has a median under 20 cents, vibrato recall at least 0.9, and a false-alarm rate under 0.05.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the full Done-when evaluation:** `.venv/bin/python -m hymnstring.nodes.pitch_contour.evaluate --first-seed 1000 --count 200`. Put its output in the report. If any criterion fails, report DONE_WITH_CONCERNS with the numbers; don't tune on these seeds.
- [ ] **Step 4: A smoke run on the real recording,** which is never committed. Run the node's CLI on `work/recordings/ibrahim-ayad-doxologies-conclusion-annual.mp3`, through a `Voice` JSON written into `tmp`. Report:
  - the frame count;
  - the share of voiced frames;
  - the median f0 and its 5th to 95th percentile range;
  - how many vibratos were found, with their median rate and width;
  - the wall time.
- [ ] **Step 5: Run the whole suite and commit:** `git commit -m "Build the pitch contour node: RMVPE pitch every 10 ms, and its vibratos"`.
