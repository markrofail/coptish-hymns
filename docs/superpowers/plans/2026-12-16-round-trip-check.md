# Round-trip check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the round-trip check (PLAN.md Phase 3 item 1). It checks a string's syllables against the text, redraws the string as a pitch line and compares it with the recording phrase by phrase, compares motifs across chains, and refits the step. Its report says which phrases the interpreter must redo and which doubts belong to the step or pulse nodes instead.

**Architecture:**
- The node `round_trip_check` runs in this order:
  1. An exact text check.
  2. A redraw. Each syllable's notes fill its aligned time span in proportion to length. The line's height is the hymn level times the step of the phrase's step section, with one offset per chain within a step section and one slow drift per hymn.
  3. Three statistics per phrase: the longest off stretch, the median error and the join jump. These are judged in steps and half notes, never in semitones or absolute pitch.
  4. A motif check across chains in the same step section.
  5. A step refit per step section, giving drift.
  6. A hymn-wide duration check against the pulse unit.
- Failures the interpreter can act on go in `errors`. Doubts about the node inputs go in two new fields that default to empty.
- The thresholds come from a spike and are confirmed on dev seeds before one held-out run.

**Tech Stack:** Python 3.12, numpy, pydantic contracts, pytest. No new dependencies.

**Spec:** PLAN.md Phase 3 item 1, and CONTEXT.md ("Round-trip check" in the node list; sections 2–3 for chains, motifs and levels). The evidence and working prototype are in `.superpowers/rt-spike/` (git-ignored):
- `REPORT.md` is round 1.
- `results/round2.txt` is round 2.
- `rt.py`, `check.py` and `faults.py` are the prototype. Port from it rather than redesigning.

The owner can't supply hazzat judgements (2026-12-14), so the design calls are mine. The owner approves this plan, including the two items marked **(owner approval)**.

## Global Constraints

- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM." (CLAUDE.md)
- **Seeds.** Tune on dev seeds 0–199 only. Choose thresholds on 0–99 and confirm them on 100–199. Dev is 0–599 (the first plan said 0–199). Seeds 1000–2199 are spent. The final held-out run was 2200–2399, once, with the final code. Three held-out runs were made: 1800–1999 and 2000–2199 each missed a bar and were spent, and 2200–2399 passed. Never run a spent range as held-out.
- No new dependencies. Never commit audio, weights, API keys, anything under `work/`, or tasbeha.org text.
- **Synthesiser output unchanged.** It stays byte-identical. The `random_hymn` fingerprint (SHA-256 caaee3408a67…aa15) and the realism byte-identity test pass unchanged.
- **Other nodes unchanged.** The pulse and step nodes are not changed. The two evaluate scripts' plain output on dev seeds 0–2 stays byte-identical.
- **Contracts (owner approval).** Two fields are added, each defaulting to empty, so every existing example and caller still validates:
  - `PhraseCheck.caveats: tuple[NonEmpty, ...] = ()`: what limits this phrase's check, which is not a fault in the string;
  - `RoundTripReport.notes: tuple[NonEmpty, ...] = ()`: hymn-level findings, including the resolution statement.

  Nothing else in any contract changes.
- **Error strings.** Every string in `PhraseCheck.errors` starts with one of `text: `, `pitch: `, `join: ` or `motif: `, so the interpreter can tell kinds apart.
- **The node.** It runs on its own from the command line, JSON in and JSON out (`python -m hymnstring.nodes.round_trip_check`).
- **Done-when (owner approval).** PLAN.md item 1's Done-when is restated by Task 4 Step 5. The current wording, "every planted fault fails", can't be met by any pitch comparison: a missing re-sung note on the same level redraws an identical line.

## Review Focus

1. **A string whose syllables don't match the text.** This includes a different count, so syllable times can't be mapped. Expected: no crash. Text errors go on the phrases involved, a note says the pitch wasn't checked, and the other phrases pass with a caveat saying so. Test in Task 1.
2. **A phrase with no voiced frames** (only pauses, or the track is silent there). Expected: `pitch_error_cents` is None, the phrase passes with a caveat that there was no pitch to check, and there is no division by zero. Test in Task 3.
3. **A step section with `step_cents` None.** Expected: the phrase takes a neighbouring section's step. With no neighbour, it is unchecked for pitch, with a caveat, and its `StepCheck` has drift None. Test in Task 2.
4. **A pitch track that ends before the last syllable.** It must be short by more than `TRACK_SLACK_S` = 0.5 s. Expected: `ContractError` naming both times, as the step node does. Test in Task 3.
5. **A one-phrase hymn, or a chain of one phrase.** Expected: no join statistic and no crash. A motif with one occurrence is never compared. Test in Task 3.

---

### Task 1: Contract fields, the text check and the node's skeleton

**Files:**
- Modify: `hymnstring/contracts/judgement.py` (`PhraseCheck.caveats`, `RoundTripReport.notes`), `fixtures/contracts/round_trip_report.json` (add one caveat and one note so the example exercises them).
- Create: `hymnstring/nodes/round_trip_check/text.py`, `hymnstring/nodes/round_trip_check/config.py`.
- Modify: `hymnstring/nodes/round_trip_check/__init__.py` (`run` replaces `not_built`; it does only the text check in this task).
- Modify: `hymnstring/nodes/pulse_unit/evaluate.py` (`synthetic_text` writes plain and silent letters only, as text prep would).
- Test: `tests/test_round_trip_text.py`, `tests/test_contracts.py` (the new fields).

**Interfaces:**
- Produces: `written_syllables(hymn: Hymn) -> list[tuple[str, int]]`. It returns each lyric syllable's NFC text with `added` letters left out, plus the index of the phrase it sits in, in sung order. Use `walk_chains` events.
- Produces: `text_errors(hymn: Hymn, text: PreparedText) -> dict[int, list[str]]`, phrase index to `"text: …"` errors. Use a `difflib.SequenceMatcher` over the two syllable lists. Each error names the text's syllable indices and words and the string's.
- Produces: `config.TRACK_SLACK_S = 0.5`.

- [ ] **Step 1: Write the failing tests.**
  - `test_written_syllables_drop_added_letters`: a phrase with ⲧ<+ⲉ>ⲛ and <-ϩ>ⲁ gives ["ⲧⲛ", "ϩⲁ"] (silent kept, added dropped).
  - `test_correct_string_has_no_text_errors`: `random_hymn(3)` and `synthetic_text` of it give `{}`.
  - `test_each_lyric_fault_is_named`. Dropping, changing, duplicating or swapping two different adjacent syllables gives at least one error on the phrase holding the change. Every error starts with `"text: "`.
  - `test_run_text_failure_reports_and_skips_pitch`: a dropped syllable gives a report where that phrase fails with a text error, every other phrase passes with the caveat `"pitch not checked: the string's syllables don't match the text"`, and `notes` says the same once.
  - `test_new_fields_default_empty`: old JSON without `caveats`/`notes` still validates.
  - `test_synthetic_text_plain_evaluate_unchanged`: the pulse and step evaluates' per-section ratios on seeds 0–1 are equal before and after. Compare against values pinned in the test, recorded on the base commit.
- [ ] **Step 2:** Run `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_round_trip_text.py tests/test_contracts.py`. They fail.
- [ ] **Step 3:** Implement. Port `text_check` from `.superpowers/rt-spike/rt.py`.
- [ ] **Step 4:** Run the focused tests, then the whole suite.
- [ ] **Step 5: Commit:** "Round-trip check: contract fields, the text check and the node's skeleton".

### Task 2: The redraw, the fit and the step refit

**Files:**
- Modify: `hymnstring/notation/flatten.py` (add `chain_offsets`, moved from `synth/score._chain_offsets`), `hymnstring/synth/score.py` (import it; output byte-identical).
- Create: `hymnstring/nodes/round_trip_check/redraw.py`, `hymnstring/nodes/round_trip_check/steps.py`.
- Modify: `hymnstring/nodes/round_trip_check/config.py`.
- Test: `tests/test_round_trip_redraw.py`.

**Interfaces:**
- Produces: `flatten.chain_offsets(walked: list[ChainedPhrase]) -> dict[int, int]`. It is the same function under a public name.
- Produces: `redraw.Redraw`, a frozen dataclass:

  | Field | Type | What it holds |
  |---|---|---|
  | `t` | ndarray | frame times |
  | `measured` | ndarray | cents, NaN when unvoiced |
  | `predicted` | ndarray | cents in the hymn frame, NaN in pauses |
  | `phrase` | ndarray | phrase index per frame, −1 outside |
  | `unit` | ndarray | offset-unit id per frame |
  | `step_of_phrase` | tuple[float \| None, ...] | |
  | `unit_of_phrase` | tuple[float, ...] | pulse unit per phrase |
  | `snapped` | tuple[bool, ...] | |
  | `residual` | ndarray | measured − predicted − offset − drift, octave-folded |
  | `note_spans` | tuple | |
  | `motif_spans` | tuple | |

- Produces: `redraw.draw(hymn: Hymn, track: PitchTrack, syllable_times: SyllableTimes, pulse: PulseUnit, step: StepSize) -> Redraw`.
- Produces: `steps.refit(rd: Redraw, step: StepSize) -> tuple[StepCheck, ...]`, one per input step section, in time order.
- Settings in `config.py`, starting values from the spike:

  | Setting | Value |
  |---|---|
  | `DRIFT_CAP_CENTS_PER_S` | 0.6 |
  | `FOLD_CENTS` | 900 |
  | `SNAP_MIN_LOG` | 0.15 |
  | `SNAP_MARGIN` | 0.7 |
  | `MERGE_LOG` | 0.05 |
  | `REFIT_MIN_NOTES` | 6 |

- [ ] **Step 1: Write the failing tests.** Use `synthesise(...).truth` for the pitch track, syllable times, pulse unit and step size. Use no audio model, and keep each test hymn a few phrases long.
  - `test_chain_offsets_moved_unchanged`: the synthesiser fingerprint test passes, and `chain_offsets` equals the old function's output on `random_hymn(0..9)`.
  - `test_correct_string_redraws_close`: on a plain short hymn with true inputs, the median |residual| over voiced frames is under 0.1 step.
  - `test_layout_follows_syllable_times`: each syllable's first note starts at its syllable time. The notes inside a syllable split its span in proportion to length × the unit of their phrase.
  - `test_offset_per_chain_within_section`: two chains whose true offsets differ by any amount both fit, with residual median under 0.1 step.
  - `test_step_change_not_carried_across_sections`: a chain crossing a step change, as in round 1's fix. The residual after the change stays under 0.1 step.
  - `test_snap_to_neighbour_section`: shifting the true step boundary one phrase late makes that phrase snap (`snapped` True) and fit.
  - `test_sections_within_5_percent_merge`: two step sections at 150 and 155 c form one offset unit.
  - `test_octave_jump_folded`: adding +1200 c to 10 frames of the measured track leaves those residuals under 0.1 step.
  - `test_step_none_takes_neighbour` (Review Focus 3). A section with `step_cents` None takes the neighbour's step. With no neighbour, its phrases are excluded from `residual`, and their `StepCheck` has `estimated_cents` None and drift None.
  - `test_refit_drift`: with true inputs, every `StepCheck.drift_cents` is within 5% of the estimate. With the step given ×1.25, every section's |drift| / estimate > 0.15.
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement by porting `events_of`, `layout`, `redraw`, `snap_sections`, `fit` and `step_refit` from `.superpowers/rt-spike/rt.py`. Look the step and the pulse unit up by time:
  - a phrase takes the pulse section and the step section that hold most of its time;
  - a syllable that crosses a pulse change uses each phrase's own unit.

  Fit one robust offset per unit (a chain within one merged step section), plus one hymn-wide linear drift capped at `DRIFT_CAP_CENTS_PER_S`.
- [ ] **Step 4:** Run the focused tests and the whole suite. The synthesiser tests must be unchanged.
- [ ] **Step 5: Commit:** "Round-trip check: redraw the string, fit it to the pitch track and refit the step".

### Task 3: The phrase rule, motifs, pulse, caveats and the full node

**Files:**
- Create: `hymnstring/nodes/round_trip_check/compare.py`.
- Modify: `hymnstring/nodes/round_trip_check/__init__.py` (the full `run`, with module docstring and "Known limits"), `hymnstring/nodes/round_trip_check/config.py`.
- Test: `tests/test_round_trip_check.py`.

**Interfaces:**
- Consumes: Task 1's `text_errors` and Task 2's `draw` and `refit`.
- Produces: `compare.phrase_stats(rd: Redraw) -> list[PhraseStats]`, where `PhraseStats` is a frozen dataclass with these fields:

  | Field | Type | What it holds |
  |---|---|---|
  | `run_half_notes` | float \| None | longest stretch of voiced frames more than `RUN_BAD_STEPS` off, with time tolerance `RUN_TIME_TOL` half notes and gaps of up to 2 frames bridged, in half notes |
  | `med_steps` | float \| None | median \|residual\| over voiced frames, in steps |
  | `join_steps` | float \| None | jump of the signed median residual from the previous phrase of the same chain and unit; None for a chain's first phrase |
  | `med_cents` | float \| None | |

- Produces: `compare.motif_pairs(rd: Redraw) -> list[MotifPair]`, where `MotifPair` is a frozen dataclass with `label: int`, `phrases: tuple[int, int]`, `same_section: bool` and `d_steps: float`.
- Produces: `compare.pulse_mismatch(hymn: Hymn, syllable_times: SyllableTimes, pulse: PulseUnit) -> float`. It returns the hymn's median |log(phrase span / (written length × unit))|.
- Settings, starting values from the spike's round 2:

  | Setting | Value |
  |---|---|
  | `RUN_HALF_NOTES` | 1.25 |
  | `RUN_BAD_STEPS` | 0.5 |
  | `RUN_TIME_TOL` | 0.25 |
  | `MED_STEPS` | 0.4 |
  | `JOIN_STEPS` | 0.3 |
  | `MOTIF_STEPS` | 0.35 (same step section only) |
  | `DRIFT_SUSPECT` | 0.15 |
  | `PULSE_SUSPECT` | 0.35 |
  | `RESOLUTION_HALF_NOTES` | 10 |

- **`run(given: RoundTripInput) -> RoundTripReport`:**
  1. Check the track's length: shorter than the last syllable's end − `TRACK_SLACK_S` raises `ContractError`.
  2. Run the text check. On failure, stop as in Task 1.
  3. Call `draw`, then `refit`, which gives `steps`.
  4. A phrase fails with `"pitch: …"` when its run or med is over the bar. The message gives the statistic, its value, the bar and the time span.
  5. It fails with `"join: …"` when the join is over the bar.
  6. Each same-section motif pair over `MOTIF_STEPS` fails both its phrases with `"motif: …"`, naming the label and the other phrase. Cross-section pairs only go in `notes`.
  7. Caveats per phrase:
     - its step section drifts over `DRIFT_SUSPECT`;
     - it was snapped to the neighbouring section's step;
     - it has no pitch to check;
     - it had no step.
  8. Notes:
     - `"pulse unit suspect: …"` when the pulse mismatch is over `PULSE_SUSPECT`;
     - always the resolution: "Checks changes of 10 half notes of line or more; smaller changes, and changes that leave the pitch line the same (such as a missing re-sung note), are not verified."
  9. `pitch_error_cents` is `med_cents`.

- [ ] **Step 1: Write the failing tests.** Use synthetic truth inputs, as in Task 2.
  - `test_correct_string_passes`: every phrase passes; `steps` has one entry per step section; `notes` holds the resolution.
  - `test_wrong_step_fault_fails`: change one move by one level so that at least 12 half notes of line shift. That phrase or a later one in its chain fails, with an error starting `"pitch: "`.
  - `test_join_fault_fails`: change a phrase's join by 2 levels → `"join: "` error.
  - `test_motif_fault_fails`: shift a motif occurrence in a later chain by 1 level within one step section. Both phrases fail with `"motif: "`.
  - `test_wrong_pulse_is_a_note_not_a_failure`: given the pulse ×2, every phrase passes and `notes` has a `"pulse unit suspect"` entry.
  - `test_wrong_step_is_a_caveat`: given the step ×1.25, the caveats name the drift.
  - `test_silent_phrase_passes_with_caveat` (Review Focus 2).
  - `test_short_track_raises` (Review Focus 4).
  - `test_one_phrase_hymn` (Review Focus 5): no join statistic, no crash.
  - `test_cli_json_round_trip`: `python -m hymnstring.nodes.round_trip_check` on a small input JSON file writes a valid `RoundTripReport`.
- [ ] **Step 2:** Run the tests. They fail.
- [ ] **Step 3:** Implement by porting `phrase_stats`, `longest_run`, `motif_check` and `duration_stats` from the prototype.
- [ ] **Step 4:** Run the focused tests and the whole suite.
- [ ] **Step 5: Commit:** "Round-trip check: the phrase rule, motif check, pulse and step caveats, and the node".

### Task 4: Fault planter, evaluation, dev tuning, the held-out check and the Done-when

**Files:**
- Create: `hymnstring/nodes/round_trip_check/faults.py`, `hymnstring/nodes/round_trip_check/evaluate.py`.
- Modify: `hymnstring/nodes/round_trip_check/config.py` (tuned values, with dev figures in comments, one setting moved at a time), `hymnstring/nodes/round_trip_check/__init__.py` (Known limits), PLAN.md (Phase 3 item 1's Done-when; the "What I need from you" line on cantor-approved strings).
- Test: `tests/test_round_trip_faults.py`, `tests/test_round_trip_evaluate.py`.

**Interfaces:**
- Produces: `faults.plant(hymn: Hymn, kind: str, seed: int, count: int) -> list[Planted]`.
  - Kinds: `step1`, `step2`, `drop`, `merge`, `swap`, `motif1`, `motif2`, `lyric_drop`, `lyric_change`, `lyric_dup`, `lyric_swap`.
  - `Planted` holds the faulted `Hymn`, the kind and the site.
  - Only valid faults are kept (the notation validator passes). A fault that leaves the string unchanged, such as swapping two identical syllables, is never planted.
- Produces: `faults.size_half_notes(true: Hymn, faulted: Hymn, syllable_times: SyllableTimes, pulse: PulseUnit, step: StepSize) -> float`. It is the longest stretch, in half notes, where the two redraws differ by at least half a step after each unit's common shift is removed. A motif fault is size 0.
- Produces: `evaluate.py` CLI with these flags:
  - `--first-seed` (no default, so a held-out range is never run by accident);
  - `--count`;
  - `--inputs {true,node}`;
  - `--realism`;
  - `--jobs`.

  It prints:
  - correct hymns failing, and the failing phrases traced to node errors (those that pass with true inputs);
  - the catch share per kind and per size bin (<2, 2–4, 4–10, ≥10 half notes);
  - motif catch for same-section pairs;
  - text-fault catch;
  - drift and pulse sanity (step ×1.25/×0.8 and pulse ×2/×0.5 flagged);
  - a verdict per Done-when bar, with the exit code from those bars.

  Node inputs come from the pitch node, onset node, pulse node and step node on the synthesised audio, as the step evaluate runs them. Reuse its caching pattern.

- [ ] **Step 1: Write the failing tests.**
  - Each fault kind changes the string and passes the validator on `random_hymn(0..4)`.
  - `size_half_notes` is 0 for the true string and positive for a `step1` fault on a long note.
  - The evaluate's verdict lines and exit code come from the bars. Test with a stubbed summary, no audio.
- [ ] **Step 2: Implement.** Port `.superpowers/rt-spike/faults.py` and the spike's sizing (`a10.py`).
- [ ] **Step 3: Dev tuning, seeds 0–199 only.**
  - Choose thresholds on 0–99 and confirm them on 100–199. Report both halves.
  - Keep the spike's values unless a move helps on both halves. Record each setting's dev figures in its comment.
  - Plain, true inputs: the target is 0 correct hymns failing, ≥ 95% of faults of size ≥ 2 caught, 100% of size ≥ 12, ≥ 99% of same-section motif faults, and 100% of text faults.
  - Plain, node inputs: report the correct hymns failing and confirm that each one passes with true inputs.
  - Realism, true and node inputs: report the operating point only.
  - If a plain, true-inputs target is missed on dev, stop and report before the held-out run.
- [ ] **Step 4: The held-out check, once, on seeds 1800–1999, with the final code.**
  - Run plain with true inputs, plain with node inputs, and realism with node inputs.
  - Report every figure. After this run, change only docs and reporting.
- [ ] **Step 5: Record the results.**
  - Replace PLAN.md item 1's "Done when" with:

    > Done when, on plain synthetic hymns with the true step, pulse and syllable times: no correct string fails; every text fault fails; at least 99% of motif faults with another occurrence in the same step section fail; at least 95% of pitch faults that move 2 or more half notes of the line by a level fail, and every one that moves 12 or more. With the step and pulse nodes' outputs, the same fault shares hold, and every correct string that fails passes with the true step and pulse (a node error, reported as a caveat or note). Wrong step and pulse inputs are flagged (step ×1.25 and ×0.8 by drift, pulse ×2 and ×0.5 by the duration note). The report states its resolution. With realism, the operating point is reported, not judged.

  - Write "Known limits" in the node docstring:
    - the resolution;
    - pitch-identical faults, such as a missing re-sung note on the same level;
    - the realism operating point (the share of correct hymns flagged on dev);
    - no real recording has a correct string yet, so the thresholds are untested on real singing; a cantor-approved string for the Conclusion of the Doxologies is the first real test;
    - a pulse unit that can't follow a slowing singer (the Midnight Doxology's median note rises from 1.43 to 2.06 half notes) reaches this check as a duration mismatch.
  - In PLAN.md "What I need from you", add an unticked line: "Phase 3: one cantor-approved string for a real hymn (the Conclusion of the Doxologies), as the round-trip check's first real test."
- [ ] **Step 6: Run the whole suite, then commit** in small commits (faults and evaluate; tuning; held-out and docs).

### Task 5 (added by ruling, 2026-12-16): fix the held-out misses, then a fresh held-out check

The held-out run on 1800–1999 (code df6ef5f) missed two bars.
- **Plain, true inputs:** 4/200 correct hymns failed.
  - 1862 p2 (step 84 c), 1886 p12 (102 c) and 1926 p3 (105 c) failed the median bar at 0.47, 0.41 and 0.45 steps. Tracker noise in cents is large relative to a small step.
  - 1885 p7 snapped to the previous section's step at a step change (103 c instead of 150 c) and fails by 1.29 steps.
- **Plain, node inputs:** a deliberately halved pulse was flagged in only 195/200 hymns. Only one of the five (1839) had a node pulse that was already double.

Every fault-catch bar passed. Seeds 1800–1999 are now spent: they can serve as regression cases, never as held-out.

**Seeds.**
- Dev becomes 0–599: 0–199 as before, plus 200–599, which have never been used.
- Choose on 0–299 and confirm on 300–599.
- The fresh held-out range is 2000–2199, run once on the final code after review.
- Never run 1000–1799 again.

**Bars.** The Done-when bars stay as ruled in the ledger, including the big-fault bar at 10 and node-input catch judged over hymns whose correct string passes.

**Steps.**
1. Diagnose. On correct hymns with true inputs over dev 0–599, measure phrase median and run errors in steps against the section's step size. Also diagnose 1885's snap, the dev exact-track seed 197 snap, and the four unflagged halved-pulse hymns.
2. Fix, with no absolute pitches, semitones or BPM, and TDD:
   - make the median and run rules robust to tracker noise at small steps, relative to the hymn itself (for example, against the hymn's own noise level) rather than to cents;
   - stop spurious snaps;
   - fix the pulse-flag gap if it is the check's fault, or report it if it is the node's.
   Pin 1862, 1885, 1886 and 1926 as regression cases.
3. Confirm every bar on both dev halves, plain with true and node inputs, and report the realism operating point.
4. Review the code (task review, then a scoped whole-branch review), then run the held-out check once on 2000–2199. After that, change only docs.
5. Docs as in Task 4 Step 5, with the bar at 10 and the Known limits from the ledger.

### Task 6 (added 2026-12-22, owner's decision): fix the motif-shift bug, tolerance bars, one fresh held-out check

The held-out run on 2000–2199 (code e069ccf) missed two bars.

- **True inputs:** 2 correct hymns failed out of 200.
  - Hymn 2078 failed on phrases p1, p2, p6 and p11. Motif 3's shifted copy `#3+1` sits in input step section 1, and the other uses sit in input section 0. Both sections are 104 c, so they merge, and MU2 judges the pairs. The expected position comes out exactly one level off (0.97–1.00 steps). This is a bug.
  - Hymn 2122 p7 had a median of 0.40 steps against a bar of 0.4, at 87 c with vibrato. This is marginal.
- **Node inputs:** one fault of size ≥10 was missed: hymn 2021, step2, size 11.0.

Every other bar passed. Realism with node inputs flagged 129 of 200 correct hymns. That figure is an operating point and is not judged.

**The owner's decision (2026-12-22): tolerance bars.**
- **Correct hymns, true inputs:** at most 1% may fail (≤ 2 of 200).
- **Correct hymns, node inputs:** at most 1% of hymns may fail with true inputs as well (untraced). Every other failure must trace to a node error.
- **Faults of size 10 or more:** at least 99% must be caught, with both true and node inputs. Node inputs are judged over the hymns whose correct string passes.
- **All other bars** stay as they are.

**Seeds:** 1000–2199 are spent. A fresh held-out range of 2200–2399 is run once, on the final code, after review. Dev seeds stay 0–599.

Result (2026-12-22): the run on 2200–2399 (code 6ad5328) passed every bar. Seeds 2200–2399 are now spent as well.

**Steps:**
1. Fix the shifted-copy motif position across input sections within a merged section. Pin hymn 2078 as a regression test, plus a cache-free test built from the exact track.
2. Change the bars in evaluate.py as above, with unit tests using stubbed rows.
3. Rerun plain/true and plain/node on both dev halves from the cache. Every bar must pass.
4. Review, then held-out 2200–2399 once, then docs. PLAN.md's Done-when states the tolerance bars.
