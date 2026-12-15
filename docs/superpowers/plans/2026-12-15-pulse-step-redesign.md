# Pulse and step redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the pulse unit and step size behave on real singing (consistent across verses sung to one tune, sane sizes, a confidence that means something) while keeping their synthetic targets.

**Architecture:** The synthesiser gains four realism settings (pitch scatter, uneven levels, log-normal timing, tempo drift), all off by default. The pulse unit keeps its comb estimator but merges sections by gain per note and allows at most one inner cut. The step size takes a first guess from how held pitches cluster, then fits the comb only near it. Both confidences are replaced by signals that separate right from wrong estimates. Each node gets a `real` check on the Conclusion of the Doxologies.

**Tech Stack:** Python 3.12, numpy, pydantic contracts, pytest. No new dependencies.

**Spec:** PLAN.md Phase 2 items 5 and 6. The evidence is the spike report: /private/tmp/claude-501/s/698951005976/scratchpad/ps-spike/REPORT.md, with its scripts beside it (`realism.py`, `pulse_eval3.py`, `step_eval2.py`, `real.py`, `gains.py`). Owner rulings: on 2026-12-14 the owner had no hazzat ground truth and asked me to decide ("Can you unblock yourself"); the Phase 2 gate passed on 2026-12-15.

## Global Constraints

- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM." (CLAUDE.md)
- Tune on dev seeds 0–199 only. Run the final held-out check once, on seeds 1200–1399, with the final code. Never run 1000–1199 or 1400–1599 for this work. Task 5 (added after Task 4's check missed both 95% bars) runs its own single final check on seeds 1600–1799.
- No new dependencies. The KDE is plain numpy.
- Never commit audio, hymn text from `work/`, or anything else under `work/`. Real checks read from `work/` at run time only; the suite never needs them.
- With every realism setting at 0, synthesiser output stays byte-identical. The `random_hymn` fingerprint stays pinned (SHA-256 caaee3408a67…aa15), and existing synth tests pass unchanged.
- Contracts: `SynthSettings` gains four optional fields (owner-approved with this plan). `PulseUnit`, `PulseSection`, `StepSize` and `StepSection` keep their fields; only the meaning of `confidence` changes, documented in their docstrings.
- Every node still runs on its own from the command line: JSON in, JSON out.

## Review Focus

1. **Realism off means no change:** settings with all four new fields at 0 must give the same score, audio and ground truth as before. Test: an existing hymn's synthesis matches the pre-change bytes (Task 1).
2. **Very close levels:** a step of 40–60 c is near the KDE bandwidth, so clusters merge. Expected: the cluster guess is None or ignored and the full-grid comb decides, never a doubled step. Test: step 50 c, true inputs (Task 3).
3. **A section with one level or too few held notes:** `cluster_spacing` returns None, and the step falls back to today's behaviour (None when too few moves). Test in Task 3.
4. **One steady pace:** a long section at one pace with wobble must get no inner cut. Test in Task 2.
5. **Real check on a verse with too few notes:** the `real` checks print "too few" for that verse and do not crash or count it. Test with a truncated input (Tasks 2 and 3).

---

### Task 1: Synthesiser realism settings

**Files:**
- Modify: `hymnstring/contracts/synth.py` (`SynthSettings`)
- Modify: `hymnstring/synth/score.py` (`_cents`, `_wobbles`, new seed-stream constants)
- Create: `hymnstring/synth/realism.py`
- Test: `tests/test_synth_realism.py`

**Interfaces:**
- Produces: `SynthSettings.intonation_sd_cents: float = 0.0` (0–200), `level_unevenness: float = 0.0` (0–0.5), `timing_sd_log: float = 0.0` (0–1), `tempo_drift_sd_log: float = 0.0` (0–1).
- Produces: `realistic(settings: SynthSettings, seed: int) -> SynthSettings`, which draws σc ~ U(10, 30), unevenness 0.2, σt ~ U(0.05, 0.20) and tempo sd ~ U(0, 0.10) from `np.random.default_rng([seed, REALISM])`. It sets `timing_wobble` to 0, because log-normal timing replaces it.
- The ground truth's `half_note_s` and `step_cents` stay the section settings. With realism on they are the medians the singing scatters around.

- [ ] **Step 1: Write the failing tests**
  - `test_defaults_are_byte_identical`: synthesise `random_hymn(3)` before and after, by comparing against a hash computed on the base commit and pasted into the test, for the audio bytes and `GroundTruth.model_dump_json()`.
  - `test_intonation_scatter_spread`: one level held for 200 notes, `intonation_sd_cents=20` → the sd of the true note cents is in [16, 24].
  - `test_uneven_levels_keep_mean_step`: levels 0..40 in turn, `level_unevenness=0.2` → each adjacent spacing is within [0.8, 1.2]·step, and the mean over 40 levels is within 5% of step.
  - `test_timing_sd_log`: 300 equal-length notes, `timing_sd_log=0.1` → the sd of log durations is in [0.08, 0.12], and the median duration is within 3% of `half_note_s`·length.
  - `test_tempo_drift_is_slow`: `tempo_drift_sd_log=0.1` with `timing_sd_log=0` → the lag-1 autocorrelation of log durations is ≥ 0.8.
  - `test_realistic_draws_in_range_and_is_seeded`: the same seed gives the same settings; across seeds 0–49 every draw lies in its range; `timing_wobble == 0`.
  - `test_fields_validate`: negative values or values over the limits raise `ValidationError`.
- [ ] **Step 2: Run them to see them fail:** `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_synth_realism.py`. Expected: they fail on missing fields.
- [ ] **Step 3: Implement.**
  - In `_cents`, use level positions `U(level)`: the cumulative sum of 1 + u_k, with u_k ~ U(−unevenness, +unevenness) on stream `[seed, LEVELS]`, over levels −64..63. Then add N(0, σc) per note on stream `[seed, INTONATION]`. When both are 0, take the exact old path, with no RNG calls.
  - In `_wobbles`, multiply the existing factor by exp(x + N(0, σt)), where x is an AR(1) process with ρ = 0.95 and stationary sd `tempo_drift_sd_log`, on stream `[seed, TEMPO]`. When both are 0, keep the old path.
  - New stream constants go next to `TIMING`, with distinct values.
  - The spike's `realism.py` is a working prototype of both, done by monkeypatching.
- [ ] **Step 4: Run the new tests and the whole suite.** Expected: all pass, and the fingerprint test is untouched.
- [ ] **Step 5: Commit:** "Add optional realism to the synthesiser: pitch scatter, uneven levels, log-normal timing, tempo drift".

### Task 2: Pulse unit: merge by gain per note, one inner cut, new confidence, realism scoring, real check

**Files:**
- Modify: `hymnstring/nodes/pulse_unit/config.py`, `sections.py`, `unit.py`, `__init__.py`, `evaluate.py`
- Create: `hymnstring/nodes/pulse_unit/real.py`
- Test: `tests/test_pulse_unit_sections.py`, `tests/test_pulse_unit_unit.py`, `tests/test_pulse_unit_evaluate.py`, `tests/test_pulse_unit_real.py` (create or extend; keep existing tests unless a test pins replaced behaviour, and name each one you change in the report)

**Interfaces:**
- Consumes: `realistic` from Task 1.
- Produces:
  - `unit.table(d, sig: float = config.SIG) -> np.ndarray`;
  - `unit.split_half(d: np.ndarray) -> float`, the min/max of the two halves' units, or 0.0 when either half has fewer than `MIN_FOR_CONFIDENCE` durations;
  - `unit.fit_quality(d: np.ndarray, unit_s: float) -> float`, the mean per-note log-likelihood of the comb at that unit minus that of a log-normal fitted to d by maximum likelihood;
  - `unit.confidence(d, fit) -> float` in [0, 1], following `config.CONFIDENCE_RULE` ("split", "fit" or "min"), where "fit" maps fit quality by clip((q − FQ_LOW)/(FQ_HIGH − FQ_LOW), 0, 1);
  - `sections.cut(starts, rows, candidates)`, unchanged in signature, now fed rows from `table(d, config.SIG_CUT)`;
  - `evaluate.summary(ratios: list[float]) -> Summary` (w10, w20, octave share: a ratio within 10% of 2 or 1/2), `evaluate.main` with `--realism`, printing the summary and found/true section counts;
  - `real.run_chain(text: PreparedText, recording: Path, syllable_times: SyllableTimes) -> Chain`, a frozen dataclass of `pitch_track`, `note_starts` and `pulse` (the pitch node, note onsets on the given syllable times, then this node);
  - `real.check(text: PreparedText, chain: Chain, syllable_times: SyllableTimes) -> RealPulse` with `units_by_verse`, `ratio_max_min`, `median_note_halves_by_verse` and `split_half_whole`;
  - `real.main(argv) -> int` (exit 0 when the bars pass, 1 when not, 2 on bad input).
- Config:
  - remove `CUT_GAIN` and `INNER_GAIN`;
  - add `SIG_CUT = 0.10`, `CUT_GAIN_PER_NOTE = 0.10`, `INNER_GAIN_PER_NOTE = 0.30`, `MAX_INNER_CUTS = 1`;
  - add `CONFIDENCE_RULE = "fit"`, `FQ_LOW = -1.0` and `FQ_HIGH = 0.0`, as start values (Task 4 settles them).

- [ ] **Step 1: Write the failing tests**
  - `test_merge_uses_gain_per_note`: two candidate sections with the same pace, 60 and 30 notes with 10% wobble, cut at a verse start → merged into one.
  - `test_inner_cut_at_real_pace_change`: 50 notes at unit 0.2 s, then 50 at 0.4 s, with no candidate between → exactly one inner cut, within 3 notes of 50.
  - `test_no_inner_cut_on_one_pace` (Review Focus 4): 150 notes at one pace with 15% wobble → one section.
  - `test_at_most_one_inner_cut`: three paces in one verse → at most 2 sections.
  - `test_split_half_agreement`: an exact grid → ≥ 0.95; halves at 0.2 and 0.3 s → about 0.67; too few → 0.0.
  - `test_fit_quality_signs`: durations on an exact comb with 3% jitter → > −0.1; log-normal durations with sd 0.6 → < −0.5.
  - `test_confidence_rules`: each of "split", "fit" and "min" gives a value in [0, 1] as defined.
  - `test_summary_counts`: ratios [1.0, 1.15, 2.0, 0.5, 1.05] → w10 0.4, w20 0.6, octave 0.4.
  - `test_cli_realism_flag`: `main(["--first-seed","0","--count","1","--true-notes","--realism"])` runs and prints w10, w20, octave and found/true.
  - `test_real_check_too_few` (Review Focus 5): a hand-built input whose verse 2 has 3 notes → that verse is reported as "too few" and left out of the ratio.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
  - In `sections.py`, `_merge_same_pace` compares gain/(number of notes in the merged pair) with `CUT_GAIN_PER_NOTE`. `_inner` makes at most `MAX_INNER_CUTS` cuts per section, each needing gain/(notes) ≥ `INNER_GAIN_PER_NOTE`.
  - In `__init__.py`, build the second table at `SIG_CUT` for `cut`, keep `SIG` for each section's unit, and set confidence with `unit.confidence`.
  - The spike's P11 code is in `pulse_eval3.py` and `gains.py`.
  - `real.py` runs the pitch node, then note onsets on the given syllable times, then pulse. It reports per verse (from `text.lines[*].verse_index` and the syllable times) and prints the three bars from Task 4.
- [ ] **Step 4: Run these tests and the whole suite.** Expected: everything passes, with any changed old tests named in the report.
- [ ] **Step 5: Commit:** "Pulse unit: merge sections by gain per note, one inner cut, a confidence that separates right from wrong, realism scoring and a real check".

### Task 3: Step size: cluster-spacing guess, windowed comb, hit-share confidence, realism scoring, real check

**Files:**
- Modify: `hymnstring/nodes/step_size/config.py`, `step.py`, `__init__.py`, `evaluate.py`
- Create: `hymnstring/nodes/step_size/real.py`
- Test: `tests/test_step_size_step.py`, `tests/test_step_size_node.py`, `tests/test_step_size_evaluate.py`, `tests/test_step_size_real.py`

**Interfaces:**
- Consumes: `realistic` (Task 1) and `pulse_unit.real.run_chain` and `Chain` (Task 2), so the pitch and onset run is done once.
- Produces:
  - `step.cluster_spacing(held_cents: np.ndarray) -> float | None`: a Gaussian KDE with bandwidth `CLUSTER_BW_CENTS` on a 1-cent grid, peaks at least `CLUSTER_MIN_DENSITY` × the maximum, and the median spacing between adjacent peaks; None with fewer than 2 peaks or fewer than `MIN_INTERVALS` held notes;
  - `step.estimate(d: np.ndarray, held_cents: np.ndarray) -> StepFit | None`, which fits the comb only on grid steps within [g/`CLUSTER_WINDOW`, g·`CLUSTER_WINDOW`] for the cluster guess g, or on the full grid when g is None, and keeps the existing None rules (`MIN_INTERVALS`, `MAX_MOVE_STEPS`, grid edge);
  - `step.hit_share(d: np.ndarray, step_cents: float) -> float`: among moves ≥ `MOVE_MIN_CENTS`, the share within ±`HIT_TOL` × step of k × step for some k ≥ 1;
  - `StepFit.confidence = clip((hit − 0.5)/0.4, 0, 1)`;
  - `evaluate.summary` (w10, w20, None share, factor-2 share), `--realism`;
  - `real.main(argv)` and `real.check(...) -> RealStep`, with the whole-hymn step, the steps from verses 0–1 and 2–3, their max/min, and the median held move (≥ 25 c) in steps.
- Config:
  - `SIG_CENTS` 15 → 30 and `RESUNG_SHARE` 0.3 → 0.5;
  - add `CLUSTER_BW_CENTS = 18.0`, `CLUSTER_MIN_DENSITY = 0.15`, `CLUSTER_WINDOW = 1.15` and `HIT_TOL = 0.25`, as start values (Task 4 settles them).

- [ ] **Step 1: Write the failing tests**
  - `test_cluster_spacing_finds_levels`: held pitches at levels 0, 150, 300 and 450 c with N(0, 20) scatter, 15 notes each → 150 ± 10.
  - `test_cluster_spacing_none_for_one_level` (Review Focus 3): 30 notes on one level → None.
  - `test_estimate_falls_back_without_clusters`: with a None guess the result equals a full-grid fit.
  - `test_close_levels_not_doubled` (Review Focus 2): true step 50 c, 6 levels, scatter 8 c, true inputs → None, or within 10% of 50; never 90–110.
  - `test_hit_share`: moves exactly k·s → 1.0; uniform random moves → about 0.5 (in [0.35, 0.65] over 400 moves).
  - `test_confidence_from_hits`: hit 0.9 → 1.0, 0.5 → 0.0, 0.7 → 0.5.
  - `test_summary_counts_none_and_factor_two`: ratios with None entries → a correct None share and factor-2 share.
  - `test_cli_realism_flag`: `--true-inputs --realism --count 1` runs and prints the summary.
  - `test_real_check_too_few` (Review Focus 5): a half with too few moves → reported as "too few", not counted.
- [ ] **Step 2: Run them to see them fail.**
- [ ] **Step 3: Implement.**
  - `__init__.py` passes each section's held pitches to `estimate`.
  - The spike's S5 code is in `step_eval2.py`.
  - `real.py` calls `run_chain` once, then runs the step for the whole hymn and for each half by verse.
- [ ] **Step 4: Run these tests and the whole suite.** Expected: everything passes, with any changed old tests named.
- [ ] **Step 5: Commit:** "Step size: guess from held-pitch clusters, fit the comb near it, a hit-share confidence, realism scoring and a real check".

### Task 4: Tune on dev, check once on held-out, record the new Done-when

**Files:**
- Modify: both `config.py` files (tuned values, and comments with the dev figures, as today), both `__init__.py` docstrings ("Known limits"), PLAN.md Phase 2 items 5 and 6, `hymnstring/contracts/audio.py` (the meaning of `confidence` on `PulseSection` and `StepSection`)
- Create: none (the tuning caches go in `.superpowers/redesign-tuning/`, with its own `.gitignore` holding `*`)

- [ ] **Step 1: Dev tuning, seeds 0–199 only.**
  - Score each node plain (set A) and with `--realism` (set B).
  - Settle the start values in Tasks 2–3, one at a time, recording each move's dev figures in the config comments.
  - Choose `CONFIDENCE_RULE` (and `FQ_LOW`/`FQ_HIGH`) by the highest AUC on set B for telling sections within 10% from the rest, with ties going to the simpler rule. Report the AUC of every rule.
  - If the step's dev set-A share is under 0.955, also try the hybrid (the old full-grid comb when the hit share on the full grid is ≥ 0.9, otherwise the cluster-guided fit) and keep whichever has the higher set-A share while meeting the set-B bars.
- [ ] **Step 2: Real checks on the Conclusion.**
  - Run each `real` check with `--text work/hymns/doxologies-conclusion/hymn_text.json`, `--recording work/recordings/ibrahim-ayad-doxologies-conclusion-annual.mp3` and `--syllable-times work/aligner-check/doxologies-conclusion.syllable_times.json`.
  - Also run them on the lesson (`work/hymns/may-their-holy-blessing/…`, report only).
  - Record the numbers. If a Conclusion bar fails, tune on dev only. Never tune on the Conclusion beyond choosing between options already scored on dev.
- [ ] **Step 3: The final check, once, on seeds 1200–1399 with the final code.**
  - Run four evaluations: pulse plain, pulse `--realism`, step plain, step `--realism`.
  - Report every figure, pass or fail. Do not change code after this run, except docs and reporting.
- [ ] **Step 4: Update PLAN.md items 5 and 6.** Keep each existing Done-when and append:
  - Pulse: "…and, on synthetic hymns sung with realism (pitch scatter, uneven levels, log-normal timing and tempo drift), at least 75% within 10%, at least 88% within 20%, at most 2% octave errors, and no more sections found than true. On the Conclusion of the Doxologies, its four verses (one tune) get units within 10% of each other (max/min ≤ 1.10), the median note is 1–2 half notes in every verse, and the whole hymn's split-half agreement is at least 0.8."
  - Step: "…and, with realism, at least 65% within 10%, at least 85% within 20%, at most 2% with no step, and at most 2% off by a factor of 2. On the Conclusion, the steps of verses 1–2 and 3–4 agree within 15% (max/min ≤ 1.15), and the median held move is 1–2 steps."
- [ ] **Step 5: Docs.** Update "Known limits" in both nodes:
  - the units of real singing still spread about 1.4× on single verses;
  - which real unit is right needs a cantor;
  - the lesson recording fails the sanity bars (note onsets over-segment it);
  - confidence is ranked, not calibrated.

  Write the meaning of `confidence` into the two contract docstrings.
- [ ] **Step 6: Run the whole suite, then commit:** "Tune the pulse and step redesign on dev, record the held-out check and the new Done-when".

### Task 5: Step cuts its own sections where the step changes; pulse re-tuned for itself; fresh held-out

Added after Task 4 (ruling, 2026-12-15). Task 4's held-out check on seeds 1200–1399 missed both existing 95% bars: pulse plain 0.945, step plain chain 0.900. The step's miss is structural. The pulse now merges adjacent verses of like pace (the Conclusion needs it), and the synthesiser draws a step per tempo section, so a merged pair hides a step change: on dev the best a step per pulse section can score is 0.937, against 1.000 on the true pulse sections. Task 4's report (`.superpowers/sdd/2026-12-15-pulse-step-redesign/task-4-report.md`) has every figure; its caches and scripts are in `.superpowers/redesign-tuning/`.

**Files:**
- Create: `hymnstring/nodes/cuts.py` (shared change-point helpers), `tests/test_cuts.py`
- Modify: `hymnstring/nodes/pulse_unit/sections.py` (use `cuts`; behaviour unchanged), `hymnstring/nodes/step_size/__init__.py` (`run` cuts each pulse section where the step changes), `hymnstring/nodes/step_size/config.py` (three new settings), `hymnstring/nodes/step_size/real.py` (a bar on the node's own sections), `hymnstring/nodes/pulse_unit/config.py` (re-tuned cut settings), `hymnstring/contracts/audio.py` (`StepSize` docstring only), PLAN.md item 6, both nodes' "Known limits", both evaluate docstrings (seed ranges)
- Test: `tests/test_step_size_node.py`, `tests/test_cuts.py`, existing pulse tests unchanged

**Interfaces:**
- Produces, in `hymnstring/nodes/cuts.py`: `prefix(rows: np.ndarray) -> np.ndarray` (a zero row, then the cumulative sums down axis 0), `best_split(c: np.ndarray, i: int, j: int, min_items: int) -> tuple[float, int]` and `inner_cuts(c: np.ndarray, i: int, j: int, min_items: int, gain_per_item: float, max_cuts: int) -> list[int]`. These are today's `_best_split` and `_inner` from `pulse_unit/sections.py`, moved and made public, with the same arithmetic (gain per item of the piece being cut).
- Produces, in `step_size/config.py`: `MAX_STEP_CUTS: int`, `STEP_CUT_GAIN: float` (log-likelihood gain per interval), `MIN_CUT_INTERVALS: int`. `MAX_STEP_CUTS = 0` gives today's behaviour exactly.
- `StepSize` keeps its fields. Its sections still tile the pulse sections in time order, but a pulse section may now hold more than one step section. Docstring: "How big one level is, per pulse section, cut further where the step changes. Never a scale degree."
- Consumes: `step.table(d)` rows (per-interval log-likelihood over the step grid) and `step.estimate(d, held_cents)` unchanged.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_cuts.py::test_pulse_sections_unchanged_by_the_move`: for 20 random duration tables, `pulse_unit.sections.cut` gives the same cuts as before the move (compare against the pre-move function kept in the test as a copy, or a pinned list).
  - `test_step_cut_at_a_step_change`: held notes on a level walk with step 100 c for 60 notes, then 180 c for 60 notes, 8 c scatter, one pulse section, 20 seeds → two step sections in every seed; the boundary within 5 notes of the true change; each step within 10% of its true value.
  - `test_no_step_cut_on_one_step`: 150 held notes at 140 c, 8 c scatter, 20 seeds → one step section each.
  - `test_step_sections_tile_pulse_sections`: with two pulse sections and a step change inside the first, the output spans start at the first pulse start, end at the last pulse end, never cross a pulse boundary, and validate as `StepSize`.
  - `test_no_cuts_when_disabled`: `MAX_STEP_CUTS = 0` (monkeypatched) gives exactly one step section per pulse section, equal to today's output on the same input.
- [ ] **Step 2: Run them to see them fail** (`rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_cuts.py tests/test_step_size_node.py`).
- [ ] **Step 3: Implement.**
  - Move the helpers into `cuts.py` and import them in `pulse_unit/sections.py`. The pulse's dev figures and tests must not move.
  - In `step_size.run`, for each pulse section: take its held notes and intervals, `rows = table(d)`, `c = prefix(rows)`, and `inner_cuts(c, 0, len(d), MIN_CUT_INTERVALS, STEP_CUT_GAIN, MAX_STEP_CUTS)`. Each cut becomes a boundary at the start time of a held note at the cut. Each piece is then estimated with `estimate` as a section of its own. The first piece starts at the pulse section's start and the last ends at its end, so the step sections tile it.
  - In `step_size.real`, add the node's own sections on the Conclusion: run the node on the chain, print each section's span and step, and add a bar that the steps of all its sections agree within 15% (max/min ≤ 1.15; sections with None are left out and printed).
- [ ] **Step 4: Dev tuning, seeds 0–199 only.** Reuse Task 4's caches and scripts.
  - Pulse first, for itself. With the step no longer needing the pulse at the Conclusion's edge, choose `SIG_CUT` and `CUT_GAIN_PER_NOTE` for the pulse's own set-A share, among settings that keep every pulse bar on set B and keep the Conclusion one section with margin (it must still pass at `CUT_GAIN_PER_NOTE` 0.02 lower). Break down the pulse's set-A misses on dev by kind (merged true sections of different pace, octave errors, other), and try at most two targeted changes aimed at the biggest kind. Keep a change only if it raises set A and keeps every other bar.
  - Then the step's cuts on the chain with the chosen pulse sections: search `MAX_STEP_CUTS` ∈ {1, 2, 3}, `MIN_CUT_INTERVALS` ∈ {20, 30, 40} and a grid of `STEP_CUT_GAIN`. Report set A and B on the chain, `--true-pulse` and `--true-inputs` (cuts must not cost these more than 0.01), and the Conclusion's node sections.
  - Dev targets before the held-out run: pulse set A ≥ 0.965, step set-A chain ≥ 0.96, every set-B bar in PLAN.md items 5–6, and every Conclusion bar including the new one. If a target is not met, stop before Step 5 and report DONE_WITH_CONCERNS with the figures. Do not spend the held-out seeds.
- [ ] **Step 5: The final check, once, on seeds 1600–1799 with the final code.**
  - Run the four evaluations (pulse plain and `--realism`, step plain and `--realism`) and both real checks on the Conclusion (the lesson for the record).
  - Report every figure, pass or fail. Do not change code after this run, except docs and reporting. Never run seeds 1000–1599.
- [ ] **Step 6: Record it.**
  - PLAN.md item 6: append "On the Conclusion, the node's own step sections agree within 15% (max/min ≤ 1.15)."
  - Rewrite both nodes' "Known limits", both config comments and both evaluate docstrings with the new figures and seed ranges. Replace Task 4's held-out figures, keeping one line recording that seeds 1200–1399 were spent on Task 4's settings and what they gave.
  - `StepSize` docstring as above.
- [ ] **Step 7: Run the whole suite, then commit** in small commits (the move; the step cuts with tests; the tuning; the held-out and docs).
