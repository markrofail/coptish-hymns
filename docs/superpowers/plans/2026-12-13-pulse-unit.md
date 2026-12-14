# Pulse Unit Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PLAN.md Phase 2 item 5. The `pulse_unit` node reads the `Voice`, the `PreparedText`, the `SyllableTimes` and the `NoteStarts`, and gives the half-note length of each section of the hymn. It works from note durations alone.

**Done when** (PLAN.md), on synthetic hymns at known tempos with up to 15% timing wobble: within 10% of the true unit in 95% of cases.

How that is measured:
- **The test hymns.** The owner chose this on 2026-12-13: longer test hymns, with tempo sections of about 60 notes or more, like a real verse, and the 95% bar kept.
  - Each test hymn has 1 to 3 tempo sections of 6 phrases each, which is about 80 notes per section.
  - Held-out seeds are 1000–1199, and dev seeds are 0–199.
- **The chain.** It runs as in the pipeline:
  1. the synthesiser, with up to 15% wobble and the pitch evaluation's noise, echo and sample-rate conditions;
  2. the pitch node;
  3. the onset node, with the true syllable times;
  4. this node.
- **The text.** It is built from the synthetic string: each phrase is a line, and each tempo section is a verse.
- **A case** is one true section. The node's unit for it is the time-weighted median of the units of the node's sections that overlap it. The case passes when that unit is within 10% of the true unit.
- **Reported beside the gate:**
  - the same run with the whole hymn as one verse, which tests how the node finds tempo changes by itself;
  - the same run on the true note starts, as an upper bound;
  - figures per condition and per wobble level.

**Architecture:**
- **Test hymns.** `random_hymn` gains an optional `phrases` count. Without it, every seed's hymn stays exactly as it is now.
- **Durations.** `pulse_unit/unit.py` turns note starts and breaths into durations. It finds the unit by maximum likelihood: each duration is a whole number of half notes (1–4) or a fast fraction of one (1/4, 1/3, 1/2 or 2/3), and fast fractions are given a lower prior.
- **Sections.** `pulse_unit/sections.py` cuts the text at verse starts and long pauses, keeps a cut only where the pace differs on either side, and looks inside long sections for a change of pace that needs stronger evidence. It uses per-duration log-likelihood tables with prefix sums, so long hymns stay fast.
- **The node.** `pulse_unit/__init__.py` returns sections that tile the recording, each with its unit and a confidence: how sure the node is that the unit isn't half or double the true one.
- **Scoring.** `pulse_unit/evaluate.py` builds the test hymns and their text, runs the chain, and scores each true section.

**Tech Stack:** Python 3.12, written in 3.11 syntax, with numpy 1.26.4. **No new dependency.**

**Spec:**
- **PLAN.md, Phase 2 item 5,** in the owner's words: "Estimates the half-note length per section from note durations… It defaults to one section per hymn, split at verse boundaries from text prep or at long pauses."
- **Owner decisions, 2026-12-13:**
  - "no need for cymbals", so there is no Beat This!, and `source` is always `note_durations`;
  - longer test hymns, scored on every true section, with the 95% bar kept;
  - the pace-change split, which was proposed before that and not objected to.
- **CONTEXT.md:**
  - section 1: lengths are "relative to each other within a hymn, or a part of it";
  - section 4: "Pulse unit… defaults to one section per hymn, split at verse boundaries from text prep or at long pauses".
- **Contracts, unchanged:**
  - `PulseInput`: `voice`, `text`, `syllable_times`, `note_starts`.
  - `PulseUnit`: `source`, plus `sections` of `PulseSection` (`start_s`, `end_s`, `half_note_s`, `confidence`). There is at least one section, in time order, with no overlaps.
  - `PreparedText.lines[*].verse_index` counts stanzas, which text prep takes from blank lines.
- **The synthesiser.**
  - `SynthSettings.sections`: tempo and step from `first_phrase` onward.
  - `timing_wobble`: each event's length is multiplied by 1 plus a uniform draw from ±wobble.
  - `GroundTruth.pulse_unit`: the true half note of each section, which is the setting even when the timing wobbles.

**Checked in a spike on this Mac (2026-12-13).** The scripts are in the session scratchpad under `pulse-spike/`. The figures below are within 10% of the true unit, with wobble of 0, 5, 10 and 15% by seed.
- **Today's random hymns, per tempo section** (median 18 notes):
  - the best estimator gets 89.6% of 337 sections;
  - it gets 94.4% of the sections that have at least two notes of 1 or 3 half notes. Without odd lengths, a half note and a full note can't be told apart.
- **A fit to a plain grid of 1–4 half notes,** taking the largest unit that fits almost as well as the best: 79%. Merging fast runs first: 73%. Both mostly land at half the true unit, because fast notes pull them there.
- **The likelihood estimator** in Task 2, with `SIG` 0.07 and its prior:
  - one hymn at one tempo (median 33 notes): 96.0%;
  - two hymns pooled at one tempo (median 69 notes): **99.5%**, and 100% at 15% wobble.
- **On the onset node's real output** (cached dev hymns, pairs pooled and rescaled to one tempo): 99.3%, against 99.7% on the true notes. The onset node's errors cost little at this size.
- **The real doxology:** its 4 verses average about 75 notes.

## Global Constraints

- Work on branch `pulse-unit`; never touch `main`.
- **No new dependency.** No Beat This!, no torch, no scipy. `pyproject.toml` and `requirements.lock` stay as they are. `PulseUnit.source` is always `"note_durations"`.
- **No change to any contract.**
- **Never use the step size,** which runs after the pulse unit. The node may use only its four inputs.
- **Hazzat lengths are relative.** The unit is the contract's half-note length in seconds, per section. Never round it to BPM or to a grid of tempos.
- **`random_hymn(seed)` must stay byte-identical** for every seed when `phrases` isn't given. The other nodes' held-out evaluations depend on it.
- **Held-out seeds.**
  - Tune only on seeds 0–199.
  - Seeds 1000–1199 are held out. Never synthesise them, look at them or tune on them, except in the final evaluation and the in-suite check on 1000–1023.
- **Never commit audio, weights or tasbeha.org text.** Tests write audio into `tmp_path`.
- **Tests never use the network.** Tests that run the pitch node take the `rmvpe_weights` fixture.
- **Code style.** Keep to Python 3.11 syntax and match the surrounding code: short docstrings, frozen dataclasses, settings in `config.py`, and `ContractError` for bad input, which exits 2.
- **Running tests.** Use `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider`. For exact counts, add `--junitxml=<file in .superpowers/sdd/…>` and read the XML.
- **Output files** go inside the plan's workspace or a `.superpowers/` folder that has its own `.gitignore`, never loose in `.superpowers/`.
- End every commit message with exactly these two lines:
  - `Co-Authored-By: <the model that wrote the commit> <noreply@anthropic.com>`
  - `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. **A section where a half note can't be told from a full one,** for example every note the same length. The node still gives a unit, but with a low confidence, not a confident wrong one (Task 2).
2. **Short real stanzas.** Neighbouring verses at the same pace are pooled into one section, not left as tiny sections with wild units (Task 3).
3. **A real tempo change inside one verse** is found. A steady verse isn't split by wobble or fast runs (Task 3).
4. **Too few notes** (none, or a handful). Exit 2 with a clear message, or one low-confidence section. Never a traceback or a NaN (Tasks 2 and 4).
5. **A long recording,** such as a 13-minute lesson with about 2000 notes. Sectioning stays fast, through prefix sums, not by re-fitting every candidate split from scratch (Task 3).

---

### Task 1: Longer random hymns for the pulse tests

**Files:**
- Modify: `hymnstring/synth/random_hymns.py` (`random_hymn`)
- Test: `tests/test_synth_random.py`

**Interfaces:**
- Produces: `random_hymn(seed: int, phrases: int | None = None) -> RandomHymn`.
  - With `phrases`, the hymn has exactly that many phrases, and no random draw decides how many.
  - Without it, behaviour is unchanged.
  - `phrases` must be at least 1, or it raises `ValueError`.

- [ ] **Step 1: Write the failing tests:**
  - `test_default_hymns_unchanged`: for seeds 0–49 and 1000–1049, `random_hymn(s)` equals `random_hymn(s, phrases=None)`. Also pin a fingerprint of today's output: the SHA-256 of the joined `string.model_dump_json()` for seeds 0–9, computed once on the base commit and written into the test as a constant.
  - `test_phrases_sets_the_count`: `random_hymn(s, phrases=n)` has `n` phrases for n in (1, 6, 18) and seeds 0–19, validates as a `HymnString`, and plans an event for every note.
  - `test_phrases_must_be_positive`: 0 and −1 raise `ValueError`.
- [ ] **Step 2: Run them, see them fail, implement, and run them green.**
- [ ] **Step 3: Commit:** "Let a random hymn have a set number of phrases, for longer test hymns".

---

### Task 2: The unit from note durations

**Files:**
- Create: `hymnstring/nodes/pulse_unit/config.py`, `hymnstring/nodes/pulse_unit/unit.py`
- Test: `tests/test_pulse_unit_unit.py`

**Interfaces:**
- **Produces, in `config.py`,** each with a one-line comment:
  - `LENGTHS = (1/4, 1/3, 1/2, 2/3, 1, 2, 3, 4)`: note lengths in half notes;
  - `PRIOR = (0.04, 0.04, 0.08, 0.04, 0.30, 0.30, 0.10, 0.10)`: their prior weights, normalised in code;
  - `SIG = 0.07`: the spread of a duration about `length × unit`, in natural-log units;
  - `UNIT_MIN_S = 0.08`, `UNIT_MAX_S = 1.2` and `GRID = 500` log-spaced candidate units;
  - `MIN_DURATION_S = 0.03`: shorter durations are dropped.
- **Produces, in `unit.py`:**
  - `durations(notes: NoteStarts, text_end_s: float) -> tuple[np.ndarray, np.ndarray]`: the start times and the durations, in time order.
    - A note lasts until the next note starts, cut at the start of a breath that begins in between. The last note lasts until `text_end_s`.
    - Each breath adds its own duration, at its start time.
    - Durations under `MIN_DURATION_S` are dropped.
  - `table(d: np.ndarray) -> np.ndarray`: the `[len(d), GRID]` log-likelihood of each duration under each candidate unit, `log Σ_k P_k · N(log d − log(L_k·u); 0, SIG)`, with the prior normalised.
  - `units() -> np.ndarray`: the candidate grid.
  - `UnitFit(half_note_s: float, log_likelihood: float, confidence: float)`, a frozen dataclass.
  - `fit(loglik: np.ndarray) -> UnitFit`: `loglik` is one summed log-likelihood per candidate unit, a 1-D array of length `GRID`, for example a segment's `table` rows summed over its durations. The argmax gives the unit, and `log_likelihood` is the maximum.
    - `confidence` is the posterior of that unit against half and double it: `1 / (1 + e^{LL(u/2) − LL(u)} + e^{LL(2u) − LL(u)})`, with each LL read at the nearest grid point. A missing neighbour (off the grid) counts as −∞.
  - `estimate(d: np.ndarray) -> UnitFit`, which is `fit(table(d).sum(axis=0))`. With no duration it raises `ValueError("no note durations")`.

- [ ] **Step 1: Write the failing tests,** each on hand-built durations:
  - **Exact multiples.** With u = 0.3: 6 durations of 1 unit, 6 of 2 units, 3 of 3 and 3 of 4, plus a fast run of 3 at 1/3 unit. The estimate is within 2% of 0.3, and the confidence is at least 0.9.
  - **Wobble.** The same list, each multiplied by a seeded draw from ±15%, 50 times. At least 48 estimates are within 10%.
  - **Octave guard.** Durations of 1, 2 and 4 units with a few 1/2-unit fast notes, at u = 0.25. The estimate is not 0.125.
  - **Can't tell half from full** (Review Focus 1). Twelve durations all at 0.6 s. The estimate is 0.3 or 0.6 within 2%, and the confidence is at most 0.6.
  - **`durations`.** Hand-built `NoteStarts`:
    - a breath between two notes cuts the first note at the breath's start and adds the breath's duration;
    - the last note ends at `text_end_s`;
    - a 0.02 s note is dropped.
  - **Empty.** `estimate(np.array([]))` raises `ValueError`.
  - **`table`.** It has `GRID` columns, and every row's largest value is finite.
- [ ] **Step 2: Run them, see them fail, implement, and run them green.**
- [ ] **Step 3: Commit:** "Find the half-note unit from note durations by likelihood, with a prior on note lengths".

---

### Task 3: Sections

**Files:**
- Modify: `hymnstring/nodes/pulse_unit/config.py`
- Create: `hymnstring/nodes/pulse_unit/sections.py`
- Test: `tests/test_pulse_unit_sections.py`

**Interfaces:**
- Consumes: Task 2's `durations`, `table`, `units`, `fit` and `UnitFit`.
- **Produces, in `config.py`,** each with a one-line comment:
  - `MIN_NOTES = 30`: the fewest durations a section may have;
  - `LONG_PAUSE_HALVES = 4.0`: a breath at least this many half notes long, by the whole text's unit, is a candidate cut;
  - `CUT_GAIN = 6.0`: the log-likelihood gain that keeps a cut at a verse start or a long pause;
  - `INNER_GAIN = 15.0`: the gain needed for a cut anywhere else, a change of pace inside a verse.
- **Produces, in `sections.py`:** `cut(starts: np.ndarray, rows: np.ndarray, candidates: Sequence[float]) -> list[int]`.
  - It returns the indices into `starts` where new sections begin, sorted and not counting 0.
  - `candidates` are the candidate cut times. The caller passes the verse starts and long-pause ends.
- **The algorithm.** This is an outline; its thresholds are tuned in Task 5.
  1. **Prefix sums.** Use `C = cumsum(rows, axis=0)` with a zero row first. The log-likelihood of durations `[i, j)` under every unit is `C[j] − C[i]`, so a segment's best fit is one `max`. Never re-fit a segment from its durations.
  2. **Cut at the candidates.** Snap each candidate time to the first duration starting at or after it. Drop duplicates, and drop any cut that would leave fewer than `MIN_NOTES` durations on either side; in that case merge the shorter side into its neighbour.
  3. **Merge where the pace is the same.** Repeatedly take the adjacent pair of segments with the smallest gain, `max(LL left) + max(LL right) − max(LL both)`, and merge them while that gain is under `CUT_GAIN`.
  4. **Find changes of pace inside segments.** In each segment with at least `2·MIN_NOTES` durations, find the index with at least `MIN_NOTES` durations on each side that gives the largest gain. Cut there if the gain is over `INNER_GAIN`, and repeat on both halves.
  5. With fewer than `2·MIN_NOTES` durations in all, return no cuts.

- [ ] **Step 1: Write the failing tests.** Durations are built from `units` and the length mix of Task 2's exact-multiples test. Each "verse" is 80 durations, and the wobble is seeded at ±10%.
  - **Two verses at different paces.** Units 0.25 and 0.40, with the candidate at the verse start, give one cut, at that index.
  - **Two verses at the same pace** (Review Focus 2). Both at 0.30, with the candidate between them, give no cut.
  - **Short stanzas.** Six stanzas of 20 durations, all at 0.30, with candidates at each stanza start, give no cut.
  - **A change of pace inside one verse** (Review Focus 3). 80 durations at 0.25, then 80 at 0.45, with no candidates, give one cut within 5 durations of 80.
  - **A steady verse.** 200 durations at 0.30 with ±15% wobble and fast runs, and no candidates, give no cut. This holds for 20 seeds.
  - **Too few.** 40 durations give no cut.
  - **Speed** (Review Focus 5). 2000 durations with 3 changes of pace and 40 candidates take under 5 s.
- [ ] **Step 2: Run them, see them fail, implement, and run them green.**
- [ ] **Step 3: Commit:** "Cut the hymn into sections: at verse starts and long pauses where the pace changes, and inside verses on strong evidence".

---

### Task 4: The node, the test hymns and the scoring

**Files:**
- Modify:
  - `hymnstring/nodes/pulse_unit/__init__.py`;
  - `tests/test_graph.py`: move the unbuilt-node test to `step_size`, with `fixtures/contracts/step_input.json`, and keep what it checks.
- Create: `hymnstring/nodes/pulse_unit/evaluate.py`
- Test: `tests/test_pulse_unit_node.py`, `tests/test_pulse_unit_evaluate.py`

**Interfaces:**
- Consumes: Tasks 1–3; `hymnstring.notation` (`parse_hymn` and `walk_chains`, for the syllables of each phrase); the `pitch_contour` and `note_onsets` nodes' `run`; `hymnstring.nodes.pitch_contour.evaluate.conditions`; and the synthesiser.
- **Produces, the node:**
  - `run(given: PulseInput) -> PulseUnit`, and `NODE = Node("pulse_unit", PulseInput, PulseUnit, run)`.
  - **Text span.** The text runs from the first syllable's start to the last syllable's end.
  - **Durations.** These are Task 2's `durations` with `text_end_s` set to the text's end, keeping only notes and breaths that start inside the text.
  - **Candidates:**
    - each verse start: the start time of the first syllable of each line whose `verse_index` differs from the line before;
    - the end of each breath at least `LONG_PAUSE_HALVES` × the whole text's unit long.
  - **Sections tile `[0, voice.duration_s]`.** Each internal boundary is the start time of the first duration of a new section.
  - **Each section's unit and confidence** come from `fit` over its durations, with `source = "note_durations"`.
  - **Errors.**
    - No syllables, or no durations, raises `ContractError("pulse_unit: no notes to measure the pulse from")`.
    - Fewer than 5 durations gives one section with confidence 0.
- **Produces, the evaluation:**
  - `test_hymn(seed: int) -> tuple[HymnString, SynthSettings]`.
    - S = 1 + seed % 3 sections, using `random_hymn(seed, phrases=6·S)`.
    - Sections start at phrases 0, 6 and 12, each with `half_note_s` drawn uniformly from 0.15–0.5 and `step_cents` from 80–240, from `random.Random(seed + 2_000_000)`.
    - The other settings come from `random_settings(seed, 6·S)`, then `conditions(seed)`'s rate, noise and echo.
    - `timing_wobble = (0, 0.05, 0.10, 0.15)[(seed // 8) % 4]`.
  - `synthetic_text(string: HymnString, settings: SynthSettings, one_verse: bool = False) -> PreparedText`.
    - Syllables come in the synthesiser's order, one word each, from the string's syllable lyrics.
    - Each phrase that starts a syllable is a line, and a phrase with no new syllable joins the line before.
    - `verse_index` is the phrase's tempo section, or 0 for every line when `one_verse` is set.
    - `fingerprint` is `"synthetic"`, and `tradition` is `"greco_bohairic"`.
  - `score(truth: PulseUnit, got: PulseUnit) -> list[float]`: for each true section, the time-weighted median, over the span, of the units of the overlapping `got` sections, divided by the true unit.
  - `hear(seed, folder, one_verse=False, true_notes=False) -> list[float]`. It sings the hymn, writes the WAV, runs the pitch node, then the onset node with the true syllable times (or uses the true `note_starts` when `true_notes`), then this node, and scores the result.
  - **CLI:** `python -m hymnstring.nodes.pulse_unit.evaluate --first-seed 1000 --count 200 [--one-verse] [--true-notes]`.
    - It prints the case count and the share within 10%, overall, by wobble level, by noise, by echo and by section count, plus a list of the misses' ratios.
    - The last line is `unit within 10% in at least 95% of sections: <share> PASS|FAIL`.
    - It exits 0 on PASS and 1 on FAIL.
- **Behaviour:** `AudioError` doesn't arise here, because the node doesn't read the audio. A contract failure exits 2 through the harness.

- [ ] **Step 1: Write the failing tests:**
  - **The node on hand-built input** (no model):
    - **Notes at two paces, in two verses:** two sections, each unit within 5% of its true one.
    - **Tiling:** the sections cover `[0, duration]` exactly, and the output validates as `PulseUnit`.
    - **Source:** `source == "note_durations"`.
  - **Too few** (Review Focus 4): no notes exits 2 through the CLI with the message; 3 notes give one section with confidence 0.
  - **`synthetic_text`:**
    - a 3-section `test_hymn(0)` text validates, has one line per phrase that starts a syllable, and has verse indices 0, 1 and 2;
    - with `one_verse`, all verse indices are 0;
    - its syllable count equals the true syllable times' count.
  - **`score`:** hand-built truth and output give the expected ratios. A `got` section boundary inside a true section uses the time-weighted median.
  - **The whole chain on one short hymn,** with `rmvpe_weights`: `test_hymn(3)` (one section) runs through `hear` and gives a ratio list of length 1.
  - **In-suite held-out check, fast:** for seeds 1000–1023 with `true_notes=True` (no audio, no models), at least 95% of the cases are within 10%.
  - **`test_graph.py`:** the unbuilt-node test now uses `step_size`.
- [ ] **Step 2: Run them, see them fail, implement, and run them green. Then run the whole suite.**
- [ ] **Step 3: Commit:** "Build the pulse unit node and its scoring on longer synthetic hymns".

---

### Task 5: Tune on the dev hymns, then the Done-when

**Files:**
- Modify: `hymnstring/nodes/pulse_unit/config.py` (the tuned values and their comments)
- Test: as needed for any value the tuning moves into a tested regime

**Steps:**
- [ ] **Step 1: Cache the dev hymns.**
  - The folder is `.superpowers/pulse-tuning/`, which needs its own `.gitignore` containing `*`.
  - For each of seeds 0–199, cache:
    - the onset node's `NoteStarts` and the true `NoteStarts`;
    - the true `PulseUnit`;
    - `synthetic_text` in both modes;
    - the voice's duration.
  - That is the whole chain once per seed. Use about 4 parallel processes if memory allows; RMVPE peaks at about 1.5 GB a process.
- [ ] **Step 2: Tune** `SIG`, `PRIOR`, `MIN_NOTES`, `LONG_PAUSE_HALVES`, `CUT_GAIN` and `INNER_GAIN` against the cache, by re-running only this node.
  - **The dev target:** at least 97% of true sections within 10%, in verse mode on the onset node's notes.
  - **Also report:** one-verse mode, the true notes, and each wobble level.
  - **Bounds:**
    - each `PRIOR` weight stays between 0.02 and 0.5;
    - `MIN_NOTES` stays between 20 and 60;
    - `INNER_GAIN` stays above `CUT_GAIN`;
    - nothing may use the step size, and nothing may be keyed to the synthesiser's tempo range of 0.15–0.5 s.
  - **Recording the result.** Write the chosen values into `config.py`, each comment giving its dev figure.
  - **If the target isn't reached,** stop at the best setting and report DONE_WITH_CONCERNS. Don't change the scoring.
- [ ] **Step 3: The Done-when, once:** `.venv/bin/python -m hymnstring.nodes.pulse_unit.evaluate --first-seed 1000 --count 200`.
  - Then run it with `--one-verse`, and then with `--true-notes`.
  - Put all three outputs in the report.
  - If the gate fails, report DONE_WITH_CONCERNS with the numbers. Never tune on these seeds.
- [ ] **Step 4: Run the whole suite and commit:** "Tune the pulse unit on dev hymns; held-out Done-when".

---

## After the tasks (controller)

1. **Done-when.** Report the held-out outputs from Task 5 Step 3, once.
2. **The real doxology.**
   - Run the node on the Conclusion of the Doxologies. Use its prepared text (`work/hymns/doxologies-conclusion/hymn_text.json` through text prep), the aligner's syllable times and the onset node's note starts, all in `work/aligner-check/`.
   - Report the sections, units and confidences, and whether the cuts fall at the 4 verse starts.
   - There is no ground truth, so this is a sanity check only. The half note should be plausible, from about 0.2 to 0.7 s, and the same across verses unless the cantor changes pace.
3. **Memory and the milestone report.**

## Calls to check

These are my calls, each with what it costs if it's wrong.

1. **The test hymns** are 1–3 tempo sections of 6 phrases each, about 80 notes per section, following your choice of longer hymns.
   - Cost: a real stanza shorter than about 30 notes is pooled with its neighbours, so a tempo change at one short stanza isn't found.
2. **The gate is verse mode:** each tempo section is a verse in the synthetic text, which is the spec's design. One-verse mode, where the node must find changes of pace by itself, is reported but not gated.
   - Cost: how well the node finds a tempo change inside a verse isn't held to a bar.
3. **A case is a true section.** The node's unit for it is the time-weighted median over the section's span, so a cut a few notes off doesn't fail a case.
   - Cost: a short wrongly-placed section inside a true one is hidden if it covers less than half the span.
4. **Fast notes are less likely than whole half notes.** The prior over note lengths is a modelling assumption about hazzat, and it is what stops the unit from landing at half its value.
   - Cost: a hymn sung mostly in fast runs may come out at double its unit.
5. **Cuts.** Verse starts and pauses of 4 half notes or more are candidate cuts, kept only where the pace differs. A cut anywhere else needs much stronger evidence.
   - Cost: a tempo change of under about 10–15% at a verse break is merged away, which is within the 10% tolerance anyway.
6. **Sections tile the whole recording,** including audio outside the text, so later nodes always find a unit.
   - Cost: the first and last sections reach into `catch_all` audio, which their units ignore.
7. **The confidence** is the chance that the unit isn't half or double the true one, which is the error that matters most.
   - Cost: it says nothing about a unit that is off by 20%.
8. **The in-suite check uses true note starts,** so it needs no audio or models and runs in seconds. The Done-when uses the whole chain.
   - Cost: the suite doesn't catch a regression that only the onset node's errors would expose.
9. **A dev target of 0.97,** a margin over the 0.95 bar.
   - Cost: Task 5 may stop with concerns even though 0.95 would have passed on the held-out hymns.
