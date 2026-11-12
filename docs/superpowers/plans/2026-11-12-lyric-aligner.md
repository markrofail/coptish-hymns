# Lyric Aligner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PLAN.md Phase 2 item 3. The `lyric_aligner` node reads the `Voice` and the `Sounds`, and gives each syllable's start, end and confidence, plus the audio that isn't in the text.

**Done when** (PLAN.md), against syllable starts the owner tapped by hand on the tap page (https://claude.ai/artifact/FYXz2annpMh1uLVZ3LUrWF), for Ibrahim Ayad's Conclusion of the Doxologies:
- the median start error is at most 100 ms;
- 90% of syllables land within 250 ms.

The text is sung between about 0:05 and 1:40 of the 183 s recording: 158 syllables in roughly 95 s, short of PLAN.md's 2 minutes. That is my call. 158 starts are enough for both figures, and a second piece can be added to the tap page if the owner wants the full 2 minutes.

**Architecture:**
- **Weights.** `hymnstring/models.py` gains the MMS aligner's ONNX file, kept in the cache outside the repo, fetched only on command, with its SHA-256 checked.
- **Emissions.** `mms.py` runs the graph over 30 s windows with 2 s of context either side, and gives log-probabilities every 20 ms for a blank, 27 letters and a star.
- **Alignment.** `ctc.py` finds the best CTC path through the emissions for a known token sequence, with numpy alone.
- **Syllables.** `align.py` builds the token sequence from `Sounds`, with a star at each end for audio not in the text, and turns the best path into `SyllableTimes`.
- **Node.** `__init__.py` runs it, behind `config.BACKEND`: `mms`, or `split`, the fallback that divides the recording evenly by syllable count.
- **Scoring.** `evaluate.py` scores the node against the owner's taps.

**Tech Stack:** Python 3.12, written in 3.11 syntax, with numpy 1.26.4 and onnxruntime 1.23.2, both already dependencies. ffmpeg 7.1.1. **No new dependency.**

**Spec:**
- PLAN.md Phase 2 item 3 and "Where each part runs".
- CLAUDE.md:
  - "Prefer ONNX routes".
  - "Keep model weights in a cache outside the repo".
  - "Keep the lighter fallbacks only as optional alternatives behind one config setting".
  - "The MMS aligner weights are licensed for non-commercial use only (CC-BY-NC 4.0)".
- **Owner decisions, 2026-11-12:**
  - Use the ONNX export on onnxruntime with a numpy aligner, and no PyTorch or torchaudio. Meta's download server's certificate had expired, and torchaudio's weights file is a pickle.
  - The ground truth is hand taps. tasbeha.org's lesson timings turned out to be made by the same MMS model, so they serve only as an agreement check.
- **Contracts:**
  - `hymnstring/contracts/inputs.py`: `AlignerInput` (`voice`, `sounds`).
  - `hymnstring/contracts/audio.py`: `SyllableTimes`, `SyllableTime`.
  - `hymnstring/contracts/base.py`: `TimeSpan`, `Score`.
  - `hymnstring/contracts/text.py`: `Sounds`. `SyllableSound.romanised` is already the aligner's alphabet, a–z and the apostrophe.

**The model, checked in a spike on this Mac (2026-11-12):**
- **Source.** onnx-community/mms-300m-1130-forced-aligner-ONNX, revision `2100fb247d8e43962eef24491597fbeb8b469531`, file `onnx/model.onnx`, 1262529881 bytes, SHA-256 `429e5d05c62acc8a9264db874a1b131e359fc626e40c253ac7b1fe52b11149b4`.
- **Provenance.** Meta's MMS-300M forced-alignment checkpoint, as served by torchaudio's `MMS_FA`. MahmoudAshraf converted it to Hugging Face format, and onnx-community exported that to ONNX.
- **Licence.** CC-BY-NC 4.0, the licence the owner approved.
- **Input and output:**
  - Input `input_values` is float32 `[1, N]` at 16 kHz. Normalise it to zero mean and unit variance first: `(x − mean) / sqrt(var + 1e-7)`.
  - Output `logits` is float32 `[1, T, 31]`, with `T = (N − 400) // 320 + 1`, checked for N from 400 to 99999. Frame `t` reads samples `[320t, 320t + 400)`.
  - Fewer than 400 samples crashes the graph.
- **Columns.**
  - Keep column 0 (blank) and columns 4–30. Columns 1–3 are `<pad>`, `</s>` and `<unk>`, which torchaudio also drops.
  - Take the log-softmax over the 28 that are kept, then append a star column of log-probability 0, as torchaudio does.
  - The resulting order is torchaudio's `MMS_FA` dictionary: `-aienoutsrmklgdhybpwcvjzf'qx*`. Index 0 is the blank, and 28 is the star.
- **Measured:**
  - **Agreement.** With a star at each end of the text, on 7 tasbeha lessons, our word starts land within 20 ms of tasbeha's for 82% of 243 words.
  - **Windows.** On the 183 s recording, 30 s windows with 2 s of context put 95.6% of syllable starts within 40 ms of 60 s windows with 4 s of context.
  - **Speed and memory.** 0.2 s of compute per second of audio with 4 threads. Peak memory is 2.4 GB at 30 s windows, against 3.2 GB at 60 s.

## Global Constraints

- Work on branch `lyric-aligner`; never touch `main`.
- **No new dependency.** No torch, torchaudio, transformers, scipy or librosa. `pyproject.toml` and `requirements.lock` stay as they are.
- **No change to any contract.**
- **Never commit audio, weights, taps, or tasbeha.org's text.**
  - Weights live under `HYMNSTRING_MODELS`, or `~/.cache/hymnstring/models` when it is unset.
  - Test audio is synthesised in `tmp_path`.
- **Tests never use the network.** Tests that need the weights take a `mms_weights` fixture. Like `rmvpe_weights`, it skips with the fetch command when the file is missing.
- Keep to Python 3.11 syntax, and match the surrounding code: short docstrings, frozen dataclasses, settings in `config.py`.
- Hazzat steps and lengths are relative. Nothing here touches pitch or tempo.
- Run tests with `rtk proxy .venv/bin/python -m pytest`. For exact counts, use `--junitxml` and read the XML.
- End every commit message with exactly these two lines:
  - `Co-Authored-By: <the model that wrote the commit> <noreply@anthropic.com>`
  - `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. **A text longer than the recording can hold.** It needs more frames than there are: every letter needs a frame, plus a blank between equal neighbours. The node must exit 2 with a message giving the seconds needed, not a traceback or a garbage path.
2. **Equal letters across a syllable boundary** (en-ni, em-ma, ef-fi). The path needs a blank between them, and each syllable still gets its own start.
3. **Audio that isn't in the text,** before and after the hymn. It goes to the stars and appears in `catch_all`. The first syllable isn't dragged back to 0 s, and the last isn't stretched to the end.
4. **Window edges.** These cases are covered:
   - a length that is an exact multiple of the window;
   - a tail under 1 s, which joins the window before it;
   - 400 to 719 samples, which is one frame;
   - under 400 samples, which is a clear error.
5. **Missing or damaged weights.** The node exits 2 with the fetch command, as `pitch_contour` does.

---

### Task 1: The best CTC path, in numpy

**Files:**
- Create: `hymnstring/nodes/lyric_aligner/ctc.py`
- Test: `tests/test_aligner_ctc.py`

**Interfaces:**
- Produces:
  - `class AlignError(ValueError)`: the recording and text can't be aligned.
  - `force_align(log_probs: np.ndarray, targets: Sequence[int], blank: int = 0, max_cells: int = 400_000_000) -> np.ndarray`.

**Behaviour.**
- `log_probs` is `[T, V]`. The result is an int array of length T: for each frame, the position in `targets` of the token emitted there, or −1 for a blank.
- The path maximises the summed log-probability over every CTC path that collapses to `targets`:
  - each token takes one or more consecutive frames, in order;
  - blanks may come anywhere;
  - equal adjacent tokens must have a blank between them.
- **Errors (`AlignError`):**
  - empty `targets`;
  - a target outside `[0, V)` or equal to `blank`;
  - `T < len(targets) + (equal adjacent pairs)`, with a message giving both numbers;
  - `T × (2·len(targets) + 1) > max_cells`, because the back-pointers would not fit.
- Use the usual extended-state dynamic programme: S = 2L + 1 states, a loop over frames that is vectorised over states, and int8 back-pointers.

- [ ] **Step 1: Write the failing tests:**
  - `test_matches_brute_force`: 200 random cases with seeded `np.random.default_rng`, T ≤ 7, V ≤ 4 and len(targets) ≤ 3. Enumerate every label sequence of length T over V, keep those whose collapse equals `targets`, and take the best score. The score of `force_align`'s path must equal it within 1e-9. Its collapse must equal `targets`, and each target position must appear in order with no gaps.
  - `test_equal_neighbours_get_a_blank`: targets `[1, 1]` with T = 3 gives positions `[0, -1, 1]`. With T = 2 it raises `AlignError`.
  - `test_too_short_message`: a text needing 12 frames against 10 raises, and the message contains "12" and "10".
  - `test_rejects_bad_targets`: empty targets, the blank as a target, and an index ≥ V each raise.
  - `test_max_cells`: a case just over `max_cells` raises, and one at it doesn't.
  - `test_star_absorbs_edges`: build log-probs where the letters peak at frames 10–14 of 30 and the star column is 0 everywhere. With targets `[star, a, b, c, star]`, the letters land inside 10–14 and frames 0–9 are star or blank.
- [ ] **Step 2: Run them, see them fail, implement, run them green.**
- [ ] **Step 3: Commit:** "Find the best CTC path through the emissions, in numpy".

---

### Task 2: MMS emissions every 20 ms

**Files:**
- Create: `hymnstring/nodes/lyric_aligner/config.py`, `hymnstring/nodes/lyric_aligner/mms.py`
- Modify: `hymnstring/models.py` (add `MMS_FA` to `KNOWN`), `tests/conftest.py` (the `mms_weights` fixture)
- Test: `tests/test_aligner_mms.py`, `tests/test_models.py`

**Interfaces:**
- Produces, in `config.py`: `BACKEND = "mms"`, `THREADS = 4`, `WINDOW_S = 30`, `CONTEXT_S = 2`, `RATE_HZ = 16000`, `HOP = 320`, `FIRST_FRAME = 400` and `MAX_CELLS = 400_000_000`. Each gets a one-line comment, as in `pitch_contour/config.py`.
- Produces, in `models.py`:
  - `MMS_FA = Weights("mms_fa", "mms_fa/model.onnx", URL, 1262529881, SHA, LICENCE)`, with the values above.
  - The URL is `https://huggingface.co/onnx-community/mms-300m-1130-forced-aligner-ONNX/resolve/2100fb247d8e43962eef24491597fbeb8b469531/onnx/model.onnx`.
  - The licence reads "CC-BY-NC 4.0 (non-commercial only): Meta's MMS-300M forced-alignment model (torchaudio MMS_FA), converted by MahmoudAshraf, ONNX export by onnx-community".
- Produces, in `mms.py`:
  - `LABELS = "-aienoutsrmklgdhybpwcvjzf'qx"`, `BLANK = 0` and `STAR = 28`.
  - `FRAME_S = 0.02`.
  - `frames(samples: int) -> int`.
  - `emissions(samples: np.ndarray, window_s: float | None = None) -> np.ndarray`, float32 `[frames(len(samples)), 29]`.
  - `_session()`, cached and wrapping load failures in `ModelError` with the fetch hint, as `rmvpe._session` does.
- Consumes: `ModelError`, `weights_path` and `models_root` from `hymnstring.models`, and `AlignError` from Task 1.

**Behaviour:**
- **Windows.** Window frame ranges tile `[0, T)`, `WINDOW_S` long; a tail under 50 frames joins the window before it.
- **What each window runs.** For frames `[g0, g1)`, run samples `[max(0, 320·g0 − 32000), min(N, 320·(g1 − 1) + 400 + 32000))`. Normalise them on their own, keep frames `g0 − first_run_frame` onwards, and drop columns 1–3. Then take the log-softmax in float64 and append the star column of zeros.
- **Short audio.** Under 400 samples raises `AlignError` ("too short to align: under 25 ms").

- [ ] **Step 1: Write the failing tests:**
  - **`test_frames`:** frames(399) = 0, frames(400) = 1, frames(719) = 1, frames(720) = 2, frames(16000) = 49.
  - **`test_windows_match_one_pass`.** Monkeypatch `_session` with a fake whose logits for each frame depend only on that frame's own 400 samples, in a way that survives normalisation (for example, a one-hot at the index of the frame's largest sample, mod 31).
    - On 20 s of seeded noise, `emissions(x, window_s=3)` equals `emissions(x, window_s=1000)` exactly.
    - Also cover a length that is an exact multiple of the window, and a tail of 30 frames.
  - **`test_short_audio_raises`:** 399 samples raise `AlignError`. 400 samples give one frame through the fake.
  - **`test_real_model_shape`,** with the `mms_weights` fixture, on 2 s of synthesised sung tone:
    - the shape is `(frames(32000), 29)`;
    - the log-sum-exp over the first 28 columns is 0 within 1e-4;
    - column 28 is all zeros.
  - **`test_damaged_weights`:** under a temporary `HYMNSTRING_MODELS` holding a sparse file of the right size (`truncate(MMS_FA.size)`, as `test_pitch_contour_node.py` does for RMVPE), loading fails with `ModelError` naming the fetch command. Clear the session cache before and after.
  - **In `test_models.py`:** `MMS_FA` is in `KNOWN`, and `python -m hymnstring.models check mms_fa` exits 2 with the fetch hint when the cache is empty.
- [ ] **Step 2: Run them, see them fail, implement, run them green.**
- [ ] **Step 3: Commit:** "Run the MMS aligner through onnxruntime: emissions every 20 ms, in windows".

---

### Task 3: Syllable times, and the node

**Files:**
- Create: `hymnstring/nodes/lyric_aligner/align.py`
- Modify: `hymnstring/nodes/lyric_aligner/__init__.py`, `tests/test_graph.py` (move the unbuilt-node test to `note_onsets` with `fixtures/contracts/onsets_input.json`)
- Test: `tests/test_aligner_align.py`, `tests/test_lyric_aligner_node.py`

**Interfaces:**
- Consumes: Task 1's `force_align` and `AlignError`; Task 2's `emissions`, `STAR`, `LABELS`, `FRAME_S` and `config`; `hymnstring.audio.load` and `AudioError`.
- Produces:
  - `targets_for(sounds: Sounds) -> tuple[list[int], list[int]]`: tokens and their owners. The sequence is the star, then each syllable's `romanised` letters as `LABELS` indices, then the star. Owners are −1 for a star and `syllable_index` for a letter.
  - `times_from_path(path: np.ndarray, targets: list[int], owners: list[int], log_probs: np.ndarray, frame_s: float) -> SyllableTimes`.
  - `split(duration_s: float, count: int) -> SyllableTimes`.
  - `run(given: AlignerInput) -> SyllableTimes`, and `NODE`.

**Behaviour:**
- **Start.** A syllable's `start_s` is the first frame where one of its letters is emitted, × `frame_s`.
- **End.** Its `end_s` is the first later frame where a token of another owner is emitted: the next syllable's first letter, or the closing star. When nothing follows, `end_s` is T × `frame_s`. So a syllable's held vowel and the blanks after it belong to it.
- **Confidence.** The mean of `exp(log_probs[t, token])` over the frames where its letters are emitted, clipped to [0, 1].
- **`catch_all`.** One `TimeSpan` per run of frames emitting a star, from its first frame to one past its last.
- **`split`.** It gives syllable i `[i·d/n, (i+1)·d/n]`, confidence 0, and an empty `catch_all`.
- **`run`:**
  - With no syllables, it raises `ContractError` ("nothing to align").
  - `BACKEND == "split"` uses `voice.duration_s`.
  - `BACKEND == "mms"` loads the voice at 16 kHz. Before loading the model, it checks that `frames(len(samples))` covers the tokens plus a blank between equal neighbours; if not, `AlignError` says how many seconds the text needs. Then it runs `emissions`, `force_align` (with `config.MAX_CELLS`) and `times_from_path`.
  - Any other backend is a `ContractError`.
  - `AudioError`, `ModelError` and `AlignError` become `ContractError("lyric_aligner: …")`, which exits 2.
- **Module docstring.** It states the conventions: frame-start times; a star at each end and none inside, because `AlignerInput` carries no line breaks; and that a syllable's end is the next one's start.

- [ ] **Step 1: Write the failing tests,** from hand-built log-probs and paths where possible, so no model is needed:
  - **`test_targets_for`:** two syllables, "en" and "ni", give targets `[28, 3, 4, 4, 2, 28]`. Owners are `[-1, 0, 0, 1, 1, -1]`.
  - **`test_times_from_path`:** a hand-written path over 20 frames with a leading and trailing star run gives the exact starts, ends, confidences and `catch_all` spans. The result validates as `SyllableTimes`.
  - **`test_equal_letters_across_boundary`:** "en", "ni" through `force_align` on built log-probs. The two syllables get distinct starts, and the first ends where the second starts.
  - **`test_split`:** 10 s and 4 syllables give spans of 2.5 s.
  - **`test_run_split_backend`:** monkeypatch `config.BACKEND` to "split", using `fixtures/contracts/aligner_input.json`.
  - **`test_run_mms_on_synth`,** with `mms_weights`:
    - synthesise about 4 s with `hymnstring.synth` into `tmp_path`, with Sounds of four syllables ("la", "ma", "na", "ya");
    - the output validates, has 4 syllables, has times within the audio, and `catch_all` lies outside every syllable.
  - **`test_text_too_long_exits_2`:** 0.5 s of audio and 60 syllables, through the CLI with `--in` and `--out`, and an empty `HYMNSTRING_MODELS`: the check comes before the model, so no weights are needed. Expect exit code 2 and a message about the seconds needed.
  - **`test_missing_weights_exits_2`:** an empty `HYMNSTRING_MODELS`, through the CLI. Expect exit code 2 and a stderr message containing `python -m hymnstring.models fetch mms_fa`.
  - **`test_unknown_backend`:** an unknown backend raises `ContractError`.
  - **`test_graph.py`:** the unbuilt-node test now uses `note_onsets`.
- [ ] **Step 2: Run them, see them fail, implement, run them green; then run the whole suite.**
- [ ] **Step 3: Commit:** "Build the lyric aligner node: syllable starts from MMS, with a star at each end".

---

### Task 4: Scoring against taps, and the docs

**Files:**
- Create: `hymnstring/nodes/lyric_aligner/evaluate.py`
- Modify:
  - `PLAN.md`: Phase 2 item 3, "Where each part runs", and the tap line in "What I need from you";
  - `CLAUDE.md`: the Gotchas line about torchaudio.
- Test: `tests/test_aligner_evaluate.py`

**Interfaces:**
- Consumes: the node's `run`; text prep's `prepare`; the pronunciation node's `run` (replay store from `HYMNSTRING_LLM_STORE`); the separation node's `run` with backend `bypass`, which builds the `Voice`.
- Produces:
  - `StartScore(count, median_error_s, signed_median_s, p90_error_s, within_250)`, a frozen dataclass.
  - `score_starts(times: SyllableTimes, taps: Sequence[float | None]) -> StartScore`. The error is predicted start minus tap. `None` taps are skipped. It raises `ValueError` when the lengths differ or no tap is left.
  - `passes(score: StartScore) -> bool`: median ≤ 0.100 and `within_250` ≥ 0.90.
  - `read_taps(path, text: PreparedText) -> list[float | None]` reads the tap page's document: `piece`, `fingerprint`, `taps`, `not_sung`. A `not_sung` index becomes `None`. It raises `ValueError` when the fingerprint or the syllable count doesn't match `text`.
  - CLI: `python -m hymnstring.nodes.lyric_aligner.evaluate --text HYMN_TEXT.json --recording AUDIO --taps TAPS.json [--out TIMES.json]`.
    - It prepares the text, pronounces it, builds the `Voice` through the separation bypass, and aligns with `config.BACKEND` and with `split` as the baseline.
    - It prints both scores, and the score over word-initial syllables only: those whose `word_index` differs from the syllable before.
    - Exit 0 on PASS and 1 on FAIL, judged on `config.BACKEND`'s score; 2 on bad input.

**The docs:**
- **PLAN.md, item 3.** The first sentence becomes: "MMS forced alignment on your computer: Meta's MMS aligner as an ONNX export on onnxruntime, with a numpy CTC aligner and a star token at each end for audio not in the text (owner's decision, 2026-11-12)." The table row "Lyric aligner" changes to match.
- **PLAN.md, the tap line.** It becomes: "syllable starts tapped on the tap page (https://claude.ai/artifact/FYXz2annpMh1uLVZ3LUrWF) for the Conclusion of the Doxologies, 158 syllables. tasbeha.org's word timings were made by the same MMS model, so they serve only as an agreement check." Leave it unticked.
- **CLAUDE.md.** Replace the torchaudio Gotchas line with: "The MMS aligner runs as an ONNX export on onnxruntime, with a numpy CTC aligner, so it needs no PyTorch (owner's decision, 2026-11-12). Don't add torchaudio for it: its forced-alignment API was removed in 2.9."

- [ ] **Step 1: Write the failing tests:**
  - `score_starts` on hand-made times and taps gives exact figures: errors of +0.02, −0.04, +0.30 and None give count 3, median 0.04, signed median 0.02 and `within_250` 2/3.
  - `passes` at the boundaries (0.100 and 0.90 pass; 0.1001 and 0.8999 fail).
  - `read_taps` rejects a wrong fingerprint and a wrong length, and maps `not_sung` to None.
  - A CLI run in-process (`main(argv)`):
    - inputs: the first line of `fixtures/text_prep/hand_counts.json` as the text, `HYMNSTRING_LLM_STORE=fixtures/llm`, synthesised audio in `tmp_path`, `config.BACKEND` monkeypatched to "split", and taps written from the split times;
    - expect exit 0 and a report naming both backends;
    - with taps shifted by 1 s, expect exit 1.
- [ ] **Step 2: Run them, see them fail, implement, run them green; edit PLAN.md and CLAUDE.md; run the whole suite.**
- [ ] **Step 3: Commit:** "Score the aligner against hand taps, and record the ONNX route".

---

## After the tasks (controller)

1. **The real score.**
   - Read the taps from the tap page's store (`taps/doxologies-conclusion`) into `work/aligner-check/doxologies-conclusion.taps.json`.
   - Run the evaluate CLI on `work/hymns/doxologies-conclusion/hymn_text.json` and the recording.
   - The Done-when is reported from this run, once, with both backends. The settings are fixed before the taps are read; they are never tuned on them.
2. **The agreement check.** Rerun the scratch tasbeha script through the node's own functions on the 7 local lessons. Expect at least 75% of word starts within 20 ms of tasbeha's (the spike gave 82%). If it comes in lower, our pipeline differs from the one tasbeha used, and that needs explaining before the score is trusted.
3. **A real run of the node** on the full recording: time, peak memory, and how much of the recording `catch_all` covers.
