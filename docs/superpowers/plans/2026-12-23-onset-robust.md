# Onset node tolerance to syllable-time error, and the baseline fallback crash: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A misplaced syllable time no longer becomes a misplaced note in the note-onset node, and the interpreter's baseline writer always writes a valid phrase, so no hymn crashes when a syllable has no note candidate.

**Architecture:** Two independent fixes. (1) `baseline_phrase` inserts a length-1 placeholder note for every syllable that has no note candidate carrying its lyric. Where every syllable already has one, the output is byte-identical. (2) The onset node re-times each syllable start that sits in a steady, voiced note with no onset cue of its own (no unvoiced frame, loudness dip or pitch move within ±30 ms). Such a start moves to the nearest onset the node already detects within `HINT_RADIUS_S` (0.25 s). The moves are chosen jointly by a small dynamic programme: each onset is used once, in order, and starts stay at least `MIN_GAP_S` apart. After that the node runs exactly as today on the re-timed starts. `HINT_RADIUS_S = 0` turns the rule off and gives the old node's output.

**Tech Stack:** Python 3.12, numpy 1.26.4, pydantic 2.14.2, the existing nodes, and pytest. No new dependency and no Claude call.

**Spec:** the coordinator's brief for this milestone (the owner approved it on 2026-12-23, "Both in parallel"). It has two parts:
- **(1) Onset tolerance.** On the aligner-like stage, Slice B's zero-call baseline falls from 0.828 to 0.642 tokens on its held-out hymns (dev Z1 0.841 → Z4 0.677).
- **(2) The fallback crash.** It hit Z3 seed 7008, and the held-out aligner references 7501, 7502, 7506, 7510 and 7516.

Also read PLAN.md (Phase 2 item 4 and its Done-when; Phase 3 item 3; Phase 4 item 2), `docs/superpowers/plans/2026-11-14-note-onsets.md` (the settings table and "DIP_DB … at least 4"), `docs/slice-b.md`, and the archived reports in `/Users/mark/workplace/coptish/coptish-string-notation/work/sdd-archive/`: 2026-12-22-interpreter `onset-fix-report.md`, `onset-fix2-report.md`, `gap-analysis.md`; 2026-12-23-slice-b `task-6-report.md`, `final-review.md`.

## Owner questions

**Q1. Bar (d) and the Litany's pulse check.** Bar (d) says no real-audio check may newly fail. The Litany for the Waters' pulse check fails as soon as its verse-4 median note passes 2.0 half notes (`pulse_unit/real.py` `MEDIAN_HALVES_MAX`), and that median is already 1.99. The onset-fix-2 report found the same: "any rule that removes real notes fails it".

In the planning spike, every variant that helps the aligner-like stage removes some real notes: the sliver notes between a detected onset and a late aligner syllable start. Each one tipped that median over 2.0. The chosen rule, with spike settings, does this to the five real recordings:
- **Litany:** pulse check FAILS (verse-4 median 1.99 → 2.07), and notes −5.4% (186 → 176), against the onset-fix-2 tripwire of ±5%.
- **Conclusion:** pulse holds (split-half 0.902 → 0.912); notes −3.0%.
- **Midnight Doxology:** pulse holds (0.845 → 0.841; verse-3 median 1.93 → 2.00, also at the edge); notes −3.2%.
- **Introduction and May their holy blessing:** verdicts unchanged.
- **Step checks:** no step verdict changes.
- **Claude-read reference:** the syllable-start notes are no further from it, and slightly nearer on the Conclusion: within 100 ms 0.81 → 0.83, signed median +50 → +41 ms. On May: 0.69 → 0.69.

The choices:
- **(A) Recommended.** The rule may ship with the Litany's pulse check newly failing, if all of these hold: it is the only real check that newly fails; the verse-4 median stays at most 2.10; the Litany's notes fall by at most 6%; and every other real bar holds. Before this milestone the median sat 0.01 under the bar, and the only real reference we have, the Claude-read starts, says the moved starts are no worse.
- **(B)** Keep bar (d) strict. By the spike this means no-go for part 1. The rule ships with `HINT_RADIUS_S = 0` (off), and only the crash fix takes effect.

Task 4's go/no-go applies whichever answer the owner gives. With no answer, it stops and asks at that point.

No data-contract change is needed: a moved syllable start is still a `NoteStart` with cause `syllable_start` and its own `syllable_index`, possibly up to 0.25 s before its syllable's `start_s`. The contract allows this.

**Controller's ruling on Q1 (2026-12-23):** **(A)**. Bar (d) is the controller's own real-audio guard (set for the vibrato fix), not an owner bar, and the owner has left design rulings to the controller. The rule targets exactly the real-recording case (aligner-like +8.2 points on dev) while leaving exact times identical; the Litany's pulse check already sits on its limit (1.99 vs 2.0) and fewer notes mechanically lengthen its median. Accept the rule if the Litany pulse check is the ONLY real check that newly fails, its verse-4 median stays ≤ 2.10, its note count falls by at most 6%, and every other part of bar (d) holds; otherwise no-go (radius 0, crash fix only). Cost if wrong: the onset node may drop a few real notes on recordings like the Litany. The owner may overrule.

## Global Constraints

- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM."
- "Keep model weights in a cache outside the repo. Never commit audio, weights or API keys, and keep test fixtures small."
- "All LLM calls go through one client wrapper that records responses, keyed by a hash of the model, prompt and inputs. Tests run in replay mode and never call the API."
- "Each node is a module that runs on its own from the command line: JSON in, JSON out."
- No data-contract change. If one seems needed, stop and report it to the controller as an owner question.
- **Zero Claude calls.** Every measurement uses the baseline writer (`--interpreter baseline`). Nobody sets `HYMNSTRING_LLM`: tests patch helpers instead. A run on seeds 8000–8199 with `--interpreter claude` is refused (Task 1).
- **Claude's request text must not change.** Do not touch `hymnstring/nodes/hazzat_interpreter/prompt.md`, `prompt.py` (`SYSTEM`, `SCHEMA`, `user_message`), or `evidence.py` (`evidence_text`, `hymn_evidence`). The interpreter's and Slice B's recorded held-out runs depend on them. A task that finds it needs them stops and reports.
- Work only in `/Users/mark/workplace/coptish/coptish-string-notation/.worktrees/onset-robust` on branch `onset-robust`. Never `cd` to the main checkout or another worktree (the sibling `slice-c` is planned in parallel and touches no node code). Never use `git stash`.
- Run tests as `.venv/bin/python -m pytest …` and CLIs as `.venv/bin/python -m hymnstring…` from the worktree root. A scratch script run by path must be run with `PYTHONPATH=/Users/mark/workplace/coptish/coptish-string-notation/.worktrees/onset-robust`. Otherwise it imports the main checkout's code through the editable install.
- Never commit anything under `work/`. Logs go to `/Users/mark/workplace/coptish/coptish-string-notation/work/onset-robust-logs/`. Scratch scripts go to `/private/tmp/claude-501/s/698951005976/scratchpad/onset-robust/`.
- Seeds: dev **8000–8099**; held-out **8100–8199**, run once at the final code. Both are Slice B-style eight-phrase hymns (`slice_b_hymn`). The node CLI's own fresh check also uses 8100–8199 (`random_hymn`, Task 5). Never use a spent range: 0–199 (except as the node's existing dev figures), 1000–2399, 3000–3499, 4000–4149 (except 4000–4049 for the interpreter's existing proxy), 5000–6799 (except 5200–5299 for the same proxy), 7000–7099 and 7500–7519. **8200–8299 belong to the sibling slice-c milestone: never touch them.**
- Every commit message ends with:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1
  ```

## Review Focus

1. **Two syllable starts close together, both without a cue, with one onset between them.** For example, the aligner gives a syllable 20–80 ms. Expected: at most one start takes that onset, the starts stay strictly increasing and at least `MIN_GAP_S` apart, and the output validates (Task 3, `test_two_starts_never_take_the_same_onset`).
2. **A syllable start inside a breath, or just after it** (the aligner's tiled windows; ruling R8). Expected:
   - inside the breath: it has a cue (unvoiced frames), so it stays, as today;
   - 70 ms after the breath's end, in steady singing: it moves to the frame after the breath, so no sliver note is left (Task 3, `test_a_syllable_start_at_a_breath_is_its_only_note`, updated).
3. **The first syllable moved before its given start, into the catch-all span.** Expected: a valid output, nothing before the first (moved) start, and no breath outside the text as given (Task 3, `test_the_first_start_may_move_earlier_and_nothing_comes_before_it`).
4. **Every syllable keeps exactly one `syllable_start` note under syllable-time error**, and the interpreter never crashes on what follows. That includes a phrase whose first note now sits before its window start (the interpreter clamps it to the window start). Expected: one `syllable_start` per syllable, in order, and a valid baseline hymn (Task 3, `test_perturbed_times_give_one_start_per_syllable`; Task 2, `test_interpret_with_a_note_before_its_phrase_window_is_valid`).
5. **Exact syllable times stay exactly as today.** Synthesiser times sit on cues: in the spike, only 4 of 4,869 syllable starts in 350 exact-time hymns had no cue. Expected: the first notes sit at the given starts (Task 3, `test_output_is_valid_on_random_hymns`, kept unchanged). With the rule off, the output is the old node's, byte for byte (Task 3, `test_radius_zero_reproduces_the_old_node`).

---

## Decisions

- **D1. How the node treats syllable starts: re-time only the starts that have no cue, to the nearest detected onset within 0.25 s, chosen jointly. Then run today's node on the re-timed starts.**
  - **Why this rule (planning spike, 2026-12-23, zero calls).** The runs were on dev 8000–8049, Slice B hymns, node inputs and the baseline writer. Scratch harness: `spike.py`, `variants.py`, `real3.py` in the scratchpad folder. Synth means synthesiser times; real means the five cached recordings with aligner times.

    | variant | synth tokens | aligner-like tokens | real audio |
    | --- | --- | --- | --- |
    | today's node | 0.8626 (7333/8501) | 0.6890 (6391/9276) | – |
    | oracle: onsets on true times, the rest aligner-like | – | 0.7849, 4 crashes; 0.845 on the 46 that don't crash | – |
    | merge only (drop onsets within 0.15 s of a start) | – | 0.6973 | – |
    | snap every start to the nearest onset, R 0.15 / 0.25 | 0.8505 / 0.8470 | 0.8008 / 0.8189 | R 0.25: notes −8% to −20%. Pulse newly FAILS on the Conclusion, Midnight and Litany. Claude-read median 50 → 70 ms (Conclusion), 60 → 130 ms (May) |
    | snap, R 0.10 | – | 0.7812 | Midnight pulse newly FAILS (split-half 0.505) |
    | re-time cue-free starts, unvoiced cue only, R 0.25 | 0.8490 | 0.8158 | notes −3% to −14%; pulse newly FAILS on 3 recordings |
    | **re-time cue-free starts (unvoiced, 2 dB dip, 25 c move), R 0.25: chosen** | **0.8626 (identical)** | **0.7712 (6723/8718), +8.2 points** | notes −0.6% to −5.4%; see Q1 |
    | the same, R 0.15 | – | 0.7554 | Litany FAIL (median 2.00); Introduction step newly FAILS |

  - **What the spike shows.**
    - Nearly all of the aligner-like loss comes from the onset node: the oracle recovers most of it.
    - The win comes from moving a start onto the real onset; merging alone does nothing.
    - On real singing, the node's onsets mostly do not mark syllable starts. The nearest onset to a Claude-read start is a median 131 ms away on the Conclusion, and only 28% are within 50 ms. On synthetic hymns with exact times, 79–100% are within 20 ms.
    - So "snap to the nearest onset" fits the synthesiser and steals real notes. The cue test keeps any start that already sits on an onset cue. Two cases are then unchanged by construction: exact times (0 of 953 starts cue-free on 4000–4049, 2 of 1,813 on 5200–5299, 2 of 2,103 on node dev 0–199, 0 on 8000–8049), and most real starts (4–27% are cue-free on the five recordings).
  - **Why not lower thresholds near the hint (the brief's "search for the real onset")?** The node's onsets are already tuned against real-audio over-counting. Lowering thresholds near a hint adds onsets on real singing, which is the failure the onset fixes kept out.
  - **Known limit.** On real audio the gain is unmeasured. The only real reference is Claude-read syllable starts, not note taps.
- **D2. The rule, exactly** (the signature can't carry it).
  1. **The onsets it may move to.** Every pitch change, passing note and dip candidate, plus a candidate on the frame after every breath. These after-breath candidates are not suppressed by syllable starts: that is `_after_breaths(held, breaths, frames, (), hop)`.
  2. **Cues.** A start at time *s* has a cue if, within ±`CUE_S` (0.03 s) of it, any of these holds:
     - a frame is unvoiced;
     - the loudness minimum is at least `CUE_DB` (2.0) below the median loudness within ±`CUE_LEVEL_S` (0.10 s);
     - the steady pitch (vibrato taken out) moves by at least `CUE_CENTS` (25) between the window's first and last frames.

     A start with a cue stays.
  3. **The choice.** A cue-free start may move to one candidate within `HINT_RADIUS_S`, strictly between the neighbouring syllables' given starts. A dynamic programme over syllables picks the moves jointly. Each syllable's options are "stay" plus its candidates. The constraints are:
     - candidate indices increase strictly (each onset is used once);
     - consecutive starts are at least `MIN_GAP_S` apart whenever either of the two moved. Two neighbours that both stay are allowed as given, since the aligner can give starts 20 ms apart.

     Costs: a moved start costs |t − s|, a cue-free start that stays costs `HINT_RADIUS_S`, and a start with a cue costs 0. Ties go to the earlier option, which is "stay", then candidates in time order. Every start staying is always feasible, so the programme always has an answer.
  4. **The re-timed syllables.** A start becomes its chosen time, and the `syllable_index` and confidence are unchanged. A syllable whose given end touches the next given start (within 1e-6) ends at the next re-timed start; any other keeps its given end, but never before its new start plus one hop.
  5. **Then today's node.** Breaths are found on the given text span, exactly as today. `_after_breaths` and `_assemble` run on the re-timed syllables.
  6. **When nothing moves.** With `HINT_RADIUS_S <= 0`, or if no start moves, the re-timed syllables are the given ones, so the output is today's.
- **D3. Settings and tuning bounds.** These go in `note_onsets/config.py`. The values are the spike's, and they are tuned only on dev 8000–8099 (Task 4), within these bounds:

  | setting | start | bound |
  | --- | --- | --- |
  | `HINT_RADIUS_S` | 0.25 | 0.10–0.30 (0 = off) |
  | `CUE_S` | 0.03 | 0.02–0.05 |
  | `CUE_DB` | 2.0 | 1.5–3.0 |
  | `CUE_CENTS` | 25.0 | 15–40 |
  | `CUE_LEVEL_S` | 0.10 | fixed |

  The pick is the setting with the most dev aligner-like tokens that holds every other bar, real audio included. Ties go to the smaller radius. The other settings, including `DIP_DB`, which stays at least 4, are left alone.
- **D4. The fallback fix.** `baseline_phrase` inserts placeholders only for syllables with no lyric-bearing candidate:
  - **Which candidate:** `Candidate(number=0, kind="note", start_hn=view.start_hn, length_hn=1.0, syllable=view.index, lyric=view.lyric, steps=None, move_steps=None, glide_ms=None, vibrato_steps=None, cause="placeholder", confidence=0.0)`.
  - **Where:** immediately before the first lyric-bearing candidate of a later syllable, or at the end.
  - **When:** after the leading pauses are dropped and after `CLIP_LAST_NOTE`.
  - **What it writes:** the placeholder carries no move, so it writes `lyric:1` and holds the level, as the precedent ruling for a phrase with no notes did (one length-1 plain note per syllable).
  - **The `if not cands` branch:** unchanged.
  - **The `RuntimeError` in `loop.py`:** stays as a last guard.
  - **Request text:** no Claude request changes. A baseline phrase reaches a request only as an accepted phrase after a fallback, and it changes only where the old code would have crashed.
- **D5. Bars**, measured zero-call; tokens are matched/slots.
  - **(a) The onset node's own figures must not fall.** The Done-when F1 inside syllables, within 50 ms on synthetic audio, stays at least 0.9. On dev 0–199 (`note_onsets.evaluate synthetic --first-seed 0 --count 200`), rule on against `--hint-radius 0` on the same code:
    - F1 inside syllables is not lower at 4 decimals (today 0.9461);
    - re-sung recall is not lower (today 1674/1833);
    - breaths matched are not fewer (today 349/350).

    The base run (Task 1, 3 decimals) is a cross-check. The in-suite check on 1000–1023 still passes.
  - **(b) No regression where the syllable times are exact.**
    - Slice B's zero-call synth stage on dev 8000–8099, node inputs: rule on ≥ rule off − 0.002. Spike on 8000–8049: identical.
    - The same on held-out 8100–8199.
    - The interpreter's pooled zero-call proxy, 4000–4049 + 5200–5299, node inputs: at least the base − 0.002. Base today: 11010/12765 = 0.8625, re-measured in Task 1.
  - **(c) The target.** On the aligner-like stage, node inputs, rule on minus rule off on the same seeds:
    - **Dev 8000–8099 (go/no-go, Task 4):** at least +5.0 points. The spike gave +8.2 on 8000–8049.
    - **Held-out 8100–8199, run once (Task 5):** at least +5.0 points.

    With true inputs, the result is reported, not judged.
  - **(d) Real audio must not newly fail.** This uses the five recordings: the Conclusion, the Midnight Doxology, the Litany for the Waters 2152, the Introduction and May their holy blessing. They run on cached tracks with aligner times, rule on against rule off.
    - No pulse or step real check newly fails. Base: pulse P/P/P/F/F; step P/P/F/P/F, in that order.
    - The Conclusion's split-half stays at least 0.8.
    - Note counts stay within ±5% and breath counts within ±10%.
    - Against the Claude-read starts (Conclusion 158 syllables, May 35), the syllable-start notes' median |error| is not larger and their within-100 ms share is not lower. Base: 50 ms / 0.81 and 60 ms / 0.69.
    - Q1 names the one exception the owner may allow.
  - **(e) Crashes.** After Task 2, there is no crash on any stage. That includes the real MMS aligner stage on dev 8000–8019 (a reference stage), which has crashed in Task 1.
- **D6. Cache and chain versions.** Both are bumped in Task 3, with floor tests written failing first:
  - **`hymnstring/nodes/hazzat_interpreter/hymns.py` `CACHE_VERSION` 4 → 5.**
    - Task 4 refills the default cache `work/interp-eval-cache/plain/` for 4000–4049 and 5200–5299, the proxy.
    - Every other entry goes stale and is left alone: 4100–4149, 5600–5699, 5700–5799. Never rerun 4100–4149: B4's recordings would miss, and it would be a second held-out run.
  - **`hymnstring/slice_b/stages.py` `CHAIN_VERSION` 1 → 2.**
    - Every folder under `work/slice-b/` goes stale.
    - New runs on 8000–8199 fill new folders there (rule on). Rule-off runs go to `work/onset-robust/hard/`, and Task 1's base runs to `work/onset-robust/base/`.
    - Never rerun 7000–7099 or 7500–7519. After the bump, 7500–7519's recorded Claude answers would miss on rerun stage files, and a rerun would be a second held-out run.
- **D7. Claude calls: none.** The interpreter's and Slice B's bars aren't re-judged here. They stay at their recorded held-out results. A Claude check would need a new budget, and it isn't proposed. If a later milestone wants one on the aligner-like stage, it needs the owner's budget and a stop-and-ask rule.

---

## File Structure

| File | Responsibility |
| --- | --- |
| `hymnstring/slice_b/hymns.py` (modify) | `ONSET_DEV`, `ONSET_HELD_OUT` ranges |
| `hymnstring/slice_b/evaluate.py` (modify) | zero-call onset ranges, `--onset-held-out` (Task 1); `--onset-hint-radius` with its out-root guard (Task 3) |
| `hymnstring/nodes/hazzat_interpreter/baseline.py` (modify) | placeholder notes (D4) |
| `hymnstring/nodes/note_onsets/config.py` (modify) | `HINT_RADIUS_S`, `CUE_*` with comments and figures |
| `hymnstring/nodes/note_onsets/detect.py` (modify) | `_has_cue`, `_retime`, wiring in `note_starts`, docstring |
| `hymnstring/nodes/note_onsets/evaluate.py` (modify) | `synthetic --hint-radius` |
| `hymnstring/nodes/hazzat_interpreter/hymns.py` (modify) | `CACHE_VERSION = 5` |
| `hymnstring/slice_b/stages.py` (modify) | `CHAIN_VERSION = 2` |
| `tests/fixtures/note_onsets_hard/seed{0,1,2}.json` (create) | the old node's output on perturbed times, a few kB each |
| `tests/test_slice_b_hymns.py`, `tests/test_slice_b_evaluate.py`, `tests/test_slice_b_stages.py`, `tests/test_interpreter_baseline.py`, `tests/test_interpreter_loop.py`, `tests/test_interpreter_hymns.py`, `tests/test_onsets_detect.py`, `tests/test_onsets_evaluate.py` (modify) | tests below |
| docs: `hymnstring/slice_b/__init__.py`, `docs/slice-b.md`, `hymnstring/nodes/hazzat_interpreter/__init__.py`, `PLAN.md` (modify, Task 5) | figures, limits, results |

---

### Task 1: Onset seed ranges in Slice B, and the base figures

**Files:**
- Modify: `hymnstring/slice_b/hymns.py`, `hymnstring/slice_b/evaluate.py` (`_seeds_allowed`, `main`)
- Test: `tests/test_slice_b_hymns.py`, `tests/test_slice_b_evaluate.py`

**Interfaces:**
- Produces: `hymns.ONSET_DEV = range(8000, 8100)` and `hymns.ONSET_HELD_OUT = range(8100, 8200)`. It also produces an evaluate CLI flag `--onset-held-out` and a signature change to `_seeds_allowed(seeds: list[int], held_out: bool, onset_held_out: bool) -> bool`. The rules:
  - `--held-out` alone allows exactly 7500–7519, as today;
  - `--onset-held-out` alone allows seeds all inside 8100–8199;
  - neither flag allows seeds all inside 7000–7099 or all inside 8000–8099;
  - both flags together are refused.

  On 8000–8199 the CLI refuses `--interpreter claude`, `--estimate` included, with "seeds 8000-8199 are zero-call ranges: use --interpreter baseline", exit 2. A run on these ranges is labelled as a reference (it is not the gate), like every non-gate run.

- [ ] **Step 1: Write the failing tests.**
  - `test_onset_ranges_are_8000_to_8199`: `ONSET_DEV == range(8000, 8100)`, `ONSET_HELD_OUT == range(8100, 8200)`, and neither overlaps `DEV`, `HELD_OUT` or `range(8200, 8300)`.
  - Extend `test_cli_refuses_seeds_outside_the_ranges` with these argv, each exiting 2 with `evaluate` and `prepare` patched to raise:
    - `["--first-seed","8000","--count","5"]` (the default interpreter is claude);
    - `["--first-seed","8000","--count","5","--interpreter","claude","--estimate"]`;
    - `["--first-seed","8090","--count","20","--interpreter","baseline"]`;
    - `["--first-seed","8100","--interpreter","baseline"]`;
    - `["--first-seed","8000","--interpreter","baseline","--onset-held-out"]`;
    - `["--first-seed","8100","--interpreter","baseline","--onset-held-out","--held-out"]`;
    - `["--first-seed","8200","--interpreter","baseline"]`;
    - `["--first-seed","8195","--count","10","--interpreter","baseline","--onset-held-out"]`.
  - `test_cli_runs_the_baseline_on_the_onset_ranges`: with `evaluate` patched to return an empty `Summary`, `main(["--first-seed","8000","--count","2","--interpreter","baseline"])` and `main(["--first-seed","8100","--count","2","--interpreter","baseline","--onset-held-out"])` both reach `evaluate` with seeds `[8000, 8001]` and `[8100, 8101]`.
- [ ] **Step 2: Run them**, `.venv/bin/python -m pytest tests/test_slice_b_hymns.py tests/test_slice_b_evaluate.py -q`. Expected: the new tests FAIL. `ONSET_DEV` does not exist, and the CLI refuses 8000.
- [ ] **Step 3: Implement** the ranges, the flag and the zero-call refusal. Keep the existing refusal messages for 7000–7519.
- [ ] **Step 4: Run the Slice B tests, then the whole suite** (`.venv/bin/python -m pytest -q`). Expected: all pass.
- [ ] **Step 5: Commit** `hymnstring/slice_b/hymns.py hymnstring/slice_b/evaluate.py tests/test_slice_b_hymns.py tests/test_slice_b_evaluate.py`: "Slice B: zero-call seed ranges 8000-8199 for the onset milestone".
- [ ] **Step 6: Base figures** (zero-call; the node is unchanged). Tee each to `work/onset-robust-logs/<name>.txt` and dump it to `<name>.jsonl`. Let `L` stand for `/Users/mark/workplace/coptish/coptish-string-notation/work/onset-robust-logs` and `B` for `--out-root /Users/mark/workplace/coptish/coptish-string-notation/work/onset-robust/base`.
  1. `b-synth`: `.venv/bin/python -m hymnstring.slice_b.evaluate --first-seed 8000 --count 100 --times synth --interpreter baseline --jobs 6 B --dump L/b-synth.jsonl`.
  2. `b-al`: the same with `--times aligner-like`.
  3. `b-al-true`: the same with `--times aligner-like --inputs true` (reference).
  4. `b-mms`: `--times aligner --count 20` (8000–8019, reference). Record the crashes (Z3 had 1 in 10).
  5. `b-interp`: `.venv/bin/python -m hymnstring.nodes.hazzat_interpreter.evaluate --first-seed 4000 --count 50 --interpreter baseline --jobs 6 --dump L/b-interp-4000.jsonl`, then `--first-seed 5200 --count 100` (`L/b-interp-5200.jsonl`). Expected: 3842/4322 and 7168/8443, pooled 0.8625. Record what it gives.
  6. `b-node`: `.venv/bin/python -m hymnstring.nodes.note_onsets.evaluate synthetic --first-seed 0 --count 200`. Expected: about F1 0.946, re-sung 1674/1833, breaths 349/350. Record what it gives; the RMVPE track is recomputed.

  Write every figure into this plan's **Figures log**, and commit the plan: "Onset milestone: base figures".

### Task 2: The baseline writer always writes a valid phrase

**Files:**
- Modify: `hymnstring/nodes/hazzat_interpreter/baseline.py` (and its module docstring)
- Test: `tests/test_interpreter_baseline.py`, `tests/test_interpreter_loop.py`

**Interfaces:**
- Consumes: `evidence.Candidate`, `evidence.SyllableView`, `evidence.PhraseEvidence`, all unchanged.
- Produces: `baseline_phrase(ev: PhraseEvidence) -> str`, with the same signature. It also adds a private `_with_placeholders(cands: list[Candidate], syllables: tuple[SyllableView, ...]) -> list[Candidate]` (D4).

- [ ] **Step 1: Write the failing tests.**
  - `test_a_syllable_with_no_candidate_gets_a_placeholder` (baseline): take `(ev,) = hymn_evidence(given(["ⲁ:2 ⲉ:2 ⲟ:2"]))`, drop the candidates whose `syllable == 1`, and call `baseline_phrase`. Assert:
    - the output parses as `p1 ltr: …`;
    - `validate` gives `[]`;
    - the written lyrics are `["ⲁ","ⲉ","ⲟ"]`, in order;
    - `"ⲉ:1"` is in the output.
  - `test_a_missing_last_syllable_goes_at_the_end`: the same with syllable 2's candidates dropped. Assert the output ends with `"ⲟ:1"`.
  - `test_placeholders_change_nothing_when_every_syllable_has_a_note`: for `given([...])` over the three phrases of `test_baseline_reproduces_simple_phrases_on_true_inputs`, assert the output is unchanged from today. Pin the exact strings.
  - `test_interpret_with_a_breath_at_a_syllable_start_is_valid` (loop): take `data = given(["ⲁ:2 ⲉ:2 ⲟ:2"])` and replace `note_starts.breaths` with `(TimeSpan(start_s=s1.start_s, end_s=s1.start_s + 0.2),)`, where `s1 = data.syllable_times.syllables[1]`. Then `interpret(data, BaselineWriter(), 1)`. Assert it returns, with one phrase `"ⲁ:2 .1 ⲉ:1 ⲟ:2"`. Today this raises `RuntimeError("the baseline phrase p1 is invalid: text: the phrase writes 2 syllables but the text line has 3: ⲁ ⲉ ⲟ")`; the planning spike reproduced it exactly.
  - `test_interpret_with_a_note_before_its_phrase_window_is_valid` (loop): use two phrases, `given(["ⲁ:2 ⲉ:2", "ⲟ:2 ⲁ:2"])`. Move phrase 2's first `syllable_start` note 0.1 s earlier, keeping time order. `interpret(data, BaselineWriter(), 1)` returns a hymn whose text check (`text_errors`) is `{}`.
- [ ] **Step 2: Run them**, `.venv/bin/python -m pytest tests/test_interpreter_baseline.py tests/test_interpreter_loop.py -q`. Expected:
  - the two placeholder tests and `test_interpret_with_a_breath_at_a_syllable_start_is_valid` FAIL (a missing syllable, or the `RuntimeError`);
  - the "change nothing" test and `test_interpret_with_a_note_before_its_phrase_window_is_valid` pass, as guards. Compute the pinned strings at base, before editing.
- [ ] **Step 3: Implement `_with_placeholders`** and call it in `baseline_phrase` (D4). Add one sentence to the module docstring: "A syllable with no note candidate gets a length-1 placeholder note, so the phrase always writes every syllable once, in order."
- [ ] **Step 4: Run the interpreter tests, then the whole suite.** Expected: all pass.
- [ ] **Step 5: Check that nothing else changed** (zero-call). Rerun Task 1's `b-interp` (4000, 5200), `b-synth` and `b-al` with new dump names (`t2-…`). Each dump must be byte-identical to Task 1's (`cmp`). Rerun `b-mms` as `t2-mms`. Expected: 0 crashes; record the tokens. Any non-identical dump is a STOP: report it with the differing phrases.
- [ ] **Step 6: Check the request text.** Run `git diff b565023 -- hymnstring/nodes/hazzat_interpreter/prompt.md hymnstring/nodes/hazzat_interpreter/prompt.py hymnstring/nodes/hazzat_interpreter/evidence.py hymnstring/nodes/hazzat_interpreter/loop.py`. Expected: empty.
- [ ] **Step 7: Commit** `baseline.py` and the two test files: "Interpreter: the baseline writes a placeholder note for a syllable with no candidate (no more fallback crash)".

### Task 3: The soft syllable-start rule in the onset node

**Files:**
- Create: `tests/fixtures/note_onsets_hard/seed0.json`, `seed1.json`, `seed2.json`
- Modify: `hymnstring/nodes/note_onsets/config.py`, `detect.py`, `evaluate.py`; `hymnstring/slice_b/evaluate.py`; `hymnstring/nodes/hazzat_interpreter/hymns.py`; `hymnstring/slice_b/stages.py`
- Test: `tests/test_onsets_detect.py`, `tests/test_onsets_evaluate.py`, `tests/test_slice_b_evaluate.py`, `tests/test_slice_b_stages.py`, `tests/test_interpreter_hymns.py`

**Interfaces:**
- Consumes: the existing `detect._changes`, `_passing`, `_dips`, `_after_breaths`, `_breaths`, `_held`, `_assemble`, `_in_vibrato`, and `features.cents`, `steady`.
- Produces:
  - **config:** `HINT_RADIUS_S = 0.25`, `CUE_S = 0.03`, `CUE_DB = 2.0`, `CUE_CENTS = 25.0`, `CUE_LEVEL_S = 0.10`.
  - **`detect._has_cue(t: float, voiced: np.ndarray, energy: np.ndarray, pitch: np.ndarray, hop: float) -> bool`.** `pitch` is the steady pitch.
  - **`detect._retime(syllables: tuple[SyllableTime, ...], candidates: list[_Candidate], cued: list[bool], hop: float) -> tuple[SyllableTime, ...]`** (D2 steps 3–4). It returns `syllables` itself when `config.HINT_RADIUS_S <= 0` or when nothing moves.
  - **`note_starts(track, energy_db, times) -> NoteStarts`.** The signature is unchanged.
  - **The node evaluate CLI** gets `synthetic --hint-radius S`, which sets `config.HINT_RADIUS_S`. It also prints one new line after "overall:": `counts: inside syllables matched M/T true (F found), F1 0.xxxx; breaths inside the text matched Mb/Tb true (Fb found)`. Bar (a) needs four decimals and the counts.
  - **The Slice B evaluate CLI** gets `--onset-hint-radius S` (S ≥ 0). It needs `--out-root`, and with the default root it exits 2. It writes `<out-root>/onset-hint.txt` holding `S`. If that file already holds a different value, it exits 2 with "this out-root was made with --onset-hint-radius X". It sets `note_onsets.config.HINT_RADIUS_S` in the main process. The value is also passed down through new keyword parameters, `hint_radius: float | None = None`:
    - `evaluate(..., hint_radius=None)` passes it to `prepare(..., hint_radius=None)`;
    - `prepare` passes it to `_prepare_one(seed, times, inputs, root, fresh, hint_radius)`;
    - `_prepare_one` sets it in its spawn worker before `hear`, and leaves the config alone when it is `None`.
  - **Versions:** `hymns.CACHE_VERSION = 5`, `stages.CHAIN_VERSION = 2`.

- [ ] **Step 1: Freeze the old node's output first, before editing `detect.py`.** For seeds 0, 1 and 2, take `random_hymn(seed)` with `random_settings(seed, len(phrases))` and the synthesiser's own `truth.pitch_track` (no RMVPE). Perturb the times with `slice_b.hymns.aligner_like(truth.syllable_times, duration, seed)`. Write `note_starts(...)` as `model_dump_json(indent=1)` to `tests/fixtures/note_onsets_hard/seed{n}.json`, with a scratch script run with the `PYTHONPATH` from Global Constraints. Check each file is under 20 kB.
- [ ] **Step 2: Write the failing tests** in `tests/test_onsets_detect.py`.
  - **The helper.** Add `_detect_at(text, starts, catch_all=(), **settings)`. It sings `text` with `sung` (`onset_helpers`; half note 0.25 s, slope 0.08 s, the synthesiser's true track) and replaces the syllable starts with `starts`. Each end becomes the next start, and the last end stays the truth's. It then returns `note_starts`.
  - **Note times.** In `"p1 ltr: a:4 ^ e:4"`, the pitch change arrives at 1.0. In `"p1 ltr: a:4 e:4"`, syllable 1's same-pitch dip is at 1.0.
  - The default `HINT_RADIUS_S` applies unless a test sets it with `monkeypatch`.

  The tests:
  - **`test_radius_zero_reproduces_the_old_node[0,1,2]`:** with `monkeypatch.setattr(config, "HINT_RADIUS_S", 0.0)`, the output equals the fixture, as JSON.
  - **`test_a_late_start_in_a_steady_note_moves_to_the_pitch_change`:** `_detect_at("p1 ltr: a:4 ^ e:4", (0.0, 1.12))`. Assert:
    - syllable 1's `syllable_start` note is within 0.02 of 1.0;
    - no note lies in (1.0 + `MIN_GAP_S`, 1.12];
    - with the radius at 0, notes sit at ≈1.0 (`pitch_change`, syllable 0) and exactly 1.12 (`syllable_start`).
  - **`test_an_early_start_in_a_steady_note_moves_to_the_pitch_change`:** the same text with starts `(0.0, 0.88)`. Syllable 1's start is within 0.02 of 1.0, and no note lies in [0.88, 0.95].
  - **`test_a_late_start_moves_to_a_resung_dip`:** `_detect_at("p1 ltr: a:4 e:4", (0.0, 1.10))`. Syllable 1 moves to within 0.02 of 1.0.
  - **`test_a_start_on_its_own_cue_stays`:** `_detect_at("p1 ltr: a:4 ^ e:1 1", (0.0, 1.0), half_note_s=0.2)`. The change is at 0.8, and the re-sung dip at 1.0 is the start's own cue. Assert:
    - syllable 1's start stays exactly 1.0;
    - a `pitch_change` note within 0.02 of 0.8 belongs to syllable 0.
  - **`test_a_start_beyond_the_radius_stays`:** `_detect_at("p1 ltr: a:4 ^ e:4", (0.0, 1.30))`. It stays at 1.30.
  - **`test_two_starts_never_take_the_same_onset`:** `_detect_at("p1 ltr: a:4 ^ e:4 i:4", (0.0, 0.88, 1.10))`. Both moved starts are cue-free; the slide is 0.92–1.0. Assert:
    - exactly one of syllables 1 and 2 starts within 0.02 of 1.0. By D2's costs it is syllable 2 (0.10 + 0.25 < 0.12 + 0.25);
    - the starts are strictly increasing and at least `MIN_GAP_S` apart;
    - `NoteStarts.model_validate_json(got.model_dump_json())` passes.
  - **`test_the_first_start_may_move_earlier_and_nothing_comes_before_it`:** `_detect_at("p1 ltr: a:2 ^ 4", (0.62,), catch_all=((0.0, 0.62),))`. It is one syllable, with the change at 0.5. Assert:
    - syllable 0's start is within 0.02 of 0.5;
    - no note starts before it;
    - `got.breaths == ()`.
  - **`test_perturbed_times_give_one_start_per_syllable[0..9]`:** for `random_hymn(seed)` with `aligner_like` times, exactly one `syllable_start` note per syllable index, in order, and the output validates.
  - **Update `test_a_syllable_start_at_a_breath_is_its_only_note`:** keep 1.45 unchanged. For 1.57, expect `[("syllable_start", 0.0), ("syllable_start", 1.5)]` with the default radius. Add the radius-0 case expecting 1.57, as today.
  - **Keep `test_output_is_valid_on_random_hymns` unchanged.** Its exact-times assertion is the guard for bar (b).
  - **`test_ten_minutes_run_in_seconds` must still pass.**
- [ ] **Step 3: Write the failing CLI and version tests.**
  Every test that calls a `main` first runs `monkeypatch.setattr(config, "HINT_RADIUS_S", config.HINT_RADIUS_S)`, so the setting is restored afterwards.
  - `test_cli_hint_radius_sets_the_rule` (tests/test_onsets_evaluate.py): patch `_collect` to record `config.HINT_RADIUS_S` and return one row. Then run `main(["synthetic","--first-seed","0","--count","1","--hint-radius","0"])`. It records 0.0.
  - `test_synthetic_prints_exact_counts` (tests/test_onsets_evaluate.py): patch `_collect` to return two `_Row`s, with inside scores `MatchScore(10, 9, 8)` and `MatchScore(10, 11, 9)` and breath scores `MatchScore(2, 2, 2)` and `MatchScore(1, 0, 0)`. The output contains `counts: inside syllables matched 17/20 true (20 found), F1 0.8500; breaths inside the text matched 2/3 true (2 found)`.
  - `test_onset_hint_radius_needs_an_out_root`: `main(["--first-seed","8000","--count","1","--interpreter","baseline","--onset-hint-radius","0"])` exits 2.
  - `test_onset_hint_radius_reaches_the_node_and_the_workers`, in three parts:
    - with `evaluate` patched to record `config.HINT_RADIUS_S` and its `hint_radius` keyword, `--onset-hint-radius 0 --out-root <tmp>` records 0.0 in both and writes `<tmp>/onset-hint.txt` holding `0.0`;
    - with `hear` patched to record `config.HINT_RADIUS_S`, `_prepare_one(8000, "synth", "node", str(tmp), False, 0.0)` records 0.0;
    - `prepare([8000], "synth", "node", tmp, 1, hint_radius=0.0)` records 0.0.
  - `test_an_out_root_made_with_another_hint_radius_is_refused`: with `<tmp>/onset-hint.txt` holding `0.25`, `--onset-hint-radius 0 --out-root <tmp>` exits 2, names 0.25, and never calls `evaluate`.
  - `test_cache_version_is_at_least_5` (replaces the at-least-4 test) and `test_chain_version_is_at_least_2` (tests/test_slice_b_stages.py).
- [ ] **Step 4: Run them**, `.venv/bin/python -m pytest tests/test_onsets_detect.py tests/test_onsets_evaluate.py tests/test_slice_b_evaluate.py tests/test_slice_b_stages.py tests/test_interpreter_hymns.py -q`.

  Expected FAILs:
  - the move tests and the 1.57 breath case: they find the start at its given time;
  - every test that sets `HINT_RADIUS_S`, including the radius-zero fixtures: AttributeError, because the setting doesn't exist yet;
  - the CLI, counts and version tests: no such flag, no counts line, and versions 4 and 1.

  Expected passes (guards):
  - `test_a_start_on_its_own_cue_stays` and `test_a_start_beyond_the_radius_stays`;
  - `test_output_is_valid_on_random_hymns`.
- [ ] **Step 5: Implement** the config values with a comment each, giving the spike's figure and the bound (D3). Then `_has_cue`, `_retime` (D2) and the wiring in `note_starts`:
  - compute the candidates once;
  - `cued = [_has_cue(s.start_s, …) for s in syllables]`;
  - `retimed = _retime(...)`;
  - `_after_breaths(held, breaths, len(energy), retimed, hop)`, then `_assemble(candidates, retimed, hop)`.

  Then the two CLI flags and the version bumps. In the module docstring, replace "Every syllable's first note is at its start." with the rule (D2). Add these known limits:
  - real singing's onsets mostly don't mark syllable starts, so the rule is held back by the cue test there, and its effect on real audio is unmeasured beyond the Claude-read starts;
  - a start whose real onset was missed can move to a neighbouring note within the radius.
- [ ] **Step 6: Run the onset, Slice B and interpreter tests, then the whole suite.** Expected: all pass. `tests/test_round_trip_text.py` pins pulse and step ratios on exact times, and it must pass unchanged. If it doesn't, STOP and report: exact times should be untouched.
- [ ] **Step 7: Commit** the fixtures, config, detect, both evaluates, hymns, stages and tests: "Note onsets: a syllable start with no cue moves to the nearest onset within 0.25 s; cache v5, chain v2".

### Task 4: Dev measurement, real audio and the go/no-go

No Claude call. Each command is teed to `work/onset-robust-logs/<name>.txt`, with a dump where the CLI takes one. Let `B` stand for the rule-off out-root, `--out-root /Users/mark/workplace/coptish/coptish-string-notation/work/onset-robust/hard --onset-hint-radius 0`.

**Files:**
- Modify: `hymnstring/nodes/note_onsets/config.py` (only if tuning moves a setting; update its figures)
- Modify: this plan's Figures log

- [ ] **Step 1: The exact-times bars.**
  1. **The interpreter proxy:** delete `work/interp-eval-cache/plain/{4000..4049,5200..5299}.json`, or let the v5 fingerprint miss. Then run Task 1's two `b-interp` commands as `d-interp-…`, which refills the cache at v5. Bar (b): pooled ≥ base − 0.002.
  2. **The node on dev 0–199:** run `note_onsets.evaluate synthetic --first-seed 0 --count 200`, then the same with `--hint-radius 0`. Bar (a) compares the two runs, using the counts line. The radius-0 run should also match Task 1's `b-node` at 3 decimals; if it doesn't, the difference is RMVPE noise, so report it.
- [ ] **Step 2: Slice B dev**, 8000–8099, node inputs and baseline writer, rule on (default root) and rule off (`B`), for `--times synth` and `--times aligner-like`. Record:
  - tokens, tokens by type, pulse and step within 10%, the start error, crashes and page checks;
  - aligner-like with `--inputs true`, rule on (reference).

  Bars (b) and (c dev). Also check the rule-off figures against Task 1's `b-synth` and `b-al`. They should agree within RMVPE noise (|Δ| ≤ 0.002); a larger gap is a STOP.
- [ ] **Step 3: Real audio**, with the scratch harness `real-onsets.py`. Start from `/private/tmp/claude-501/s/698951005976/scratchpad/onset-robust/real3.py`, and run it with the worktree `PYTHONPATH`. For each of the five recordings it does this:
  - **Inputs:**
    - the cached RMVPE track from `work/onset-fix-cache/real/` or `work/vib-short-cache/real/`, with its vibrato re-found by `pitch_contour.vibrato.find_vibrato`;
    - the loudness from the recording at 16 kHz;
    - the aligner times from `work/aligner-check/<slug>.syllable_times.json`;
    - the text from `work/hymns/<slug>/hymn_text.json`.
  - **The two runs:** `detect.note_starts` with `config.HINT_RADIUS_S` at 0 and at the setting under test.
  - **Each run reports:**
    - notes, notes inside syllables per second, and breaths;
    - `pulse_unit.real.check` (pass, split-half, per-verse medians) and `step_size.real.check` (pass);
    - for the Conclusion and May, the first notes against `work/aligner-check/<slug>.claude-read.json`: median |error|, signed median, and the within-50 ms and within-100 ms shares.

  Bar (d).
- [ ] **Step 4: Tune**, only if a bar fails or the gain is under +5.0, within D3's bounds. Use the scratch harness `tune.py`; start from `/private/tmp/claude-501/s/698951005976/scratchpad/onset-robust/spike.py`, pointed at the default root's 8000–8099 stage files, with the config set in each worker. It reruns onsets → pulse → step → miner → `interpret(…, BaselineWriter(), 1)` → `score_hymn` for synth and aligner-like times. Pick by D3's rule. Then rerun Steps 1–3 with the official CLIs at the picked setting, and update `config.py`'s comments with the figures.
- [ ] **Step 5: Go/no-go.** **GO** when all of these hold:
  - bars (a) and (b) hold;
  - (c dev) is at least +5.0 points;
  - (d) holds, or its only failures are the exception the owner allowed under Q1 (A).

  Otherwise **STOP** and report to the controller, with:
  - the figures and the per-recording real lines;
  - the per-hymn aligner-like gains;
  - the best setting found.

  The controller asks the owner. On a no-go ruled as Q1 (B): set `HINT_RADIUS_S = 0.0`, keep the code and tests, and record the finding in `config.py` and the docstring. The milestone then ships the crash fix only, and Task 5 runs only its bar-(e) checks.
- [ ] **Step 6: Run the whole suite and commit** `config.py` (if changed) and the plan's Figures log: "Note onsets: dev figures for the soft syllable start".

### Task 5: The held-out run (once), the docs and the PLAN.md result

**Files:**
- Modify: `hymnstring/nodes/note_onsets/detect.py` and `config.py` (docstring figures), `hymnstring/slice_b/__init__.py` (Figures, Known limits), `docs/slice-b.md`, `hymnstring/nodes/hazzat_interpreter/__init__.py` (the D6/D10 line on the fallback), `PLAN.md` (Phase 2 item 4 result; Phase 4 item 2's "Proposed before Slice C" line), this plan's Figures log

- [ ] **Step 1: The held-out run, once, at the final code** (no tuning afterwards). Slice B, `--first-seed 8100 --count 100 --onset-held-out --interpreter baseline`:
  1. `h-synth-on` and `h-synth-off` (`B`), with `--times synth`;
  2. `h-al-on` and `h-al-off` (`B`), with `--times aligner-like`;
  3. `h-al-true-on`, with `--times aligner-like --inputs true` (reference);
  4. `h-mms-on`, with `--times aligner --count 20` (reference: crashes only).

  Then the node's own fresh check: `note_onsets.evaluate synthetic --first-seed 8100 --count 100`, with and without `--hint-radius 0`. Bars:
  - (b): synth on ≥ off − 0.002;
  - (c): aligner-like on − off ≥ +5.0 points;
  - (e): 0 crashes and parse 800/800 everywhere;
  - (a): the node's F1 inside syllables is at least 0.9, and on ≥ off.

  Report each bar PASS or FAIL with its numbers. A FAIL is reported, never rerun.
- [ ] **Step 2: The docs.**
  - **`note_onsets/detect.py` docstring and the `config.py` header:** the rule, the dev, held-out and real figures, and the known limits from Task 3.
  - **`hymnstring/slice_b/__init__.py`:**
    - add the 8000–8099 and 8100–8199 aligner-like figures as references (no bar);
    - remove the known limit "the baseline writer … cannot write a phrase when a syllable has no notes";
    - update the onset limit with the new figures;
    - note `CHAIN_VERSION` 2 and that 7500–7519's recorded answers no longer replay on rerun stage files.
  - **`docs/slice-b.md`:** the zero-call ranges 8000–8199, `--onset-held-out` and `--onset-hint-radius`.
  - **The interpreter `__init__.py`:** a syllable with no candidate gets a length-1 placeholder in the fallback.
  - **PLAN.md:** Phase 2 item 4 gets a "Syllable-time tolerance (2026-12-…)" result paragraph with the held-out numbers, and Phase 4 item 2's proposed-milestone sentence is marked done with the numbers.
- [ ] **Step 3: Run the whole suite**, check `git status` (nothing under `work/`), and commit: "Onset milestone: held-out result and docs".

---

## Figures log

(Filled during execution. Each row: command name, code commit, figures.)

| name | commit | figures |
| --- | --- | --- |
| planning spike (scratch, 8000–8049) | b565023 | see D1. Aligner-like 0.6890 → 0.7712; synth 0.8626 → 0.8626 |
| b-synth (8000–8099, synth times, node inputs, baseline, `--jobs 4`) | 4b12898 | tokens 14522/16939 = 0.857; fast 2883/3803, move 4864/5626, note 5068/5267, pause 584/652, vibrato 1123/1371; parse 800/800; crashed 0; fallback 0; pulse 200/200, step 190/200; 43 hymns under 85%; round trip failed 29/800; hymns once-in-order 100/100 |
| b-al (8000–8099, aligner-like) | 4b12898 | tokens 12658/18498 = 0.684; fast 1666/3803, move 4681/5626, note 4735/5267, pause 549/652, vibrato 1027/1371; parse 800/800; crashed 0; pulse 187/200, step 190/200; start error median of medians 50 ms, within 250 ms 0.973; round trip failed 104/800; 100/100 hymns under 85% |
| b-al-true (aligner-like times, true inputs, reference) | 4b12898 | tokens 13203/18494 = 0.713; fast 1856/3803, move 4798/5626, note 4898/5267, pause 573/652, vibrato 1078/1371; round trip failed 79/800; 99/100 hymns under 85% |
| b-mms (8000–8019, `--times aligner`, reference) | 4b12898 | crashed 48 of 160 phrases, in 6 of 20 hymns (8000, 8001, 8006, 8014, 8016, 8017: 1 ContractError "no step size in any section", 5 RuntimeError "baseline phrase invalid: N syllables vs N+1"); parse 112/160; hymns once-in-order 14/20; tokens 520/3499 = 0.148; syllable-start median 9770 ms, within 250 ms 0.025 |
| b-interp 4000–4049 | 4b12898 | tokens 3842/4322 = 0.889; passes 196/200; first-try parse 200/200; pulse 50/50, step 50/50 |
| b-interp 5200–5299 | 4b12898 | tokens 7168/8443 = 0.849; passes 384/400 (382/393 true-string); first-try parse 400/400; pulse 99/100, step 98/100 |
| b-interp pooled | 4b12898 | 11010/12765 = 0.8625 (as expected) |
| b-node (dev 0–199) | 4b12898 | F1 inside syllables 0.946 (precision 0.967, recall 0.926); all notes 0.964; re-sung 1674/1833 = 0.913; pitch_change 2439/2607; breaths: 350 true inside the text, 364 found (F1 0.978, which implies 349 of 350 matched, as expected; the log prints only true and found); echo on 0.922, off 0.969 |
| d-interp 4000–4049 (rule on, cache refilled at v5) | e201c57 | tokens 3842/4322 = 0.889; passes 196/200; parse 200/200; pulse 50/50, step 50/50; dump byte-identical to b-interp-4000 |
| d-interp 5200–5299 (rule on, cache refilled at v5) | e201c57 | tokens 7168/8443 = 0.849; passes 384/400 (382/393); parse 400/400; pulse 99/100, step 98/100; one phrase differs from b-interp-5200 (5255 p2, a fast group written as plain notes, 13/18 either way): its one cue-free exact start, syllable 6 at 11.280 s, moves to 11.16 |
| d-interp pooled — bar (b) | e201c57 | 11010/12765 = 0.8625 = base: PASS |
| d-node-on / d-node-off (dev 0–199, rule on / `--hint-radius 0`) — bar (a) | e201c57 | identical: counts inside syllables matched 4113/4440 true (4255 found), F1 0.9461; breaths 349/350 (364 found); re-sung 1674/1833; pitch_change 2439/2607. Off equals b-node at 3 decimals (the logs are identical but for the new counts line): PASS |
| d-synth-on (8000–8099, synth times, default root) | e201c57 | tokens 14526/16939 = 0.8576; fast 2887/3803, move 4864/5626, note 5068/5267, pause 584/652, vibrato 1123/1371; parse 800/800; crashed 0; pages 100/100; pulse 200/200, step 190/200; round trip failed 29/800; 43 hymns under 85%. 2 of 3651 starts move (cue-free exact starts); one phrase differs from off (8063 p3, 29 → 33/59) |
| d-synth-off (B: `work/onset-robust/hard`, `--onset-hint-radius 0`) | e201c57 | tokens 14522/16939 = 0.8573; dump byte-identical to b-synth. Bar (b) dev: on − off = +0.0002: PASS |
| d-al-on (aligner-like, default root) | e201c57 | tokens 13361/17383 = 0.7686; fast 2071/3803, move 4717/5626, note 4925/5267, pause 563/652, vibrato 1085/1371; parse 800/800; crashed 0; pages 100/100; pulse 198/200, step 188/200; input start error median of medians 50 ms, within 250 ms 0.973 (the given times, as off); round trip failed 93/800; 75 hymns under 85%. The node's syllable-start notes against the true starts: median 49.3 → 14.9 ms, within 50 ms 0.507 → 0.777, within 100 ms 0.759 → 0.865; 1355 of 3651 starts moved |
| d-al-off (B) | e201c57 | tokens 12658/18498 = 0.6843; dump byte-identical to b-al; pulse 187/200, step 190/200; round trip failed 104/800; 100 hymns under 85% |
| bar (c dev) | e201c57 | aligner-like on − off = 0.7686 − 0.6843 = **+8.43 points**: PASS. Per hymn: 96 better, 4 worse (8031 −0.4, 8039 −0.0, 8058 −0.1, 8083 −0.6), mean +8.51, median +7.32, max +26.1 |
| d-al-true-on (aligner-like, true inputs, reference) | e201c57 | tokens 13596/17379 = 0.782 (b-al-true off 0.713); fast 2127/3803, move 4819/5626, note 4979/5267, pause 572/652, vibrato 1099/1371; round trip failed 71/800; 74 hymns under 85% |
| d-mms-on (8000–8019, `--times aligner`, reference) — bar (e) | e201c57 | 1 hymn crashed (8000: the known-limit ContractError "no step size in any section, and no move between held notes", out of scope by ruling); no baseline-phrase crash; parse 152/160; pages 19/20; hymns once-in-order 19/20; tokens 707/3552 = 0.199 (t2-mms 0.188). Synth, aligner-like and true-input runs: 0 crashes. PASS (known limit only) |
| d-real (five recordings, cached tracks, aligner times, rule off → on at 0.25) — bar (d) | e201c57 | Conclusion notes 298 → 289 (−3.0%), breaths 11 → 11, pulse P → P (split 0.902 → 0.912), step P → P; Midnight 342 → 331 (−3.2%), 38 → 38, P → P (0.845 → 0.841, verse-3 median 1.935 → 1.997), P → P; **Litany 186 → 176 (−5.4%), 29 → 29, pulse P → F (split 0.984 → 0.947, verse-4 median 1.993 → 2.065)**, step F → F; Introduction 341 → 329 (−3.5%), 25 → 25, F → F, P → P; May 324 → 322 (−0.6%), 6 → 6, F → F, F → F. Claude-read: Conclusion (158) median 50 → 50 ms, signed +50 → +40, within 50 ms 0.47 → 0.49, within 100 ms 0.81 → 0.83; May (35) 60 → 60 ms, +20 → +20, 0.43 → 0.46, 0.69 → 0.69. Only the Litany's pulse check newly fails, within Q1 (A)'s bounds (2.065 ≤ 2.10, −5.4% ≥ −6%); everything else holds: PASS under Q1 (A) |
| d-real-scan1 (one setting moved at a time over D3's bounds, scratch) | e201c57 | the Litany's pulse check newly fails at every setting (verse-4 median 2.004 to 2.114). Within Q1 (A): R 0.20, 0.25; CUE_DB 2.5; CUE_CENTS 20, 30. Outside it: R 0.10 (Midnight pulse fails), 0.15 and 0.30 (Introduction step fails), CUE_S 0.02 (Litany notes −6.5%, Midnight pulse, Introduction step, May reference), 0.04, 0.05, CUE_DB 1.5, 3.0, CUE_CENTS 15, 40 (Introduction step fails; CUE_DB 3.0 also median 2.114) |
| d-real-grid (all 400 settings of D3's bounds: R 0.10/0.15/0.20/0.25/0.30 × CUE_S 0.02–0.05 × CUE_DB 1.5–3.0 × CUE_CENTS 15/20/25/30/40, scratch) | e201c57 | bar (d) strictly (no real check newly fails): 19 settings, **all at R 0.10**: CUE_S 0.03 with CUE_DB 2.5 or 3.0 (CUE_CENTS 15 to 30) or CUE_DB 2.0 with CUE_CENTS 15; or CUE_S 0.05 with CUE_DB 1.5 or 2.0 (any CUE_CENTS). Within Q1 (A): 68 (R 0.10: 37, 0.15: 3, 0.20: 9, 0.25: 9, 0.30: 10). The rest fail (mostly the Introduction's step check, or the Midnight pulse) |
| t4-tune (scratch `tune.py` on the default root's 8000–8099 stage files; reproduces d-al-on 13361/17383 and d-al-off 12658/18498 exactly, and d-synth-on 14526/16939) | e201c57 | aligner-like tokens for the 87 settings that hold (d) strictly or within Q1. **Best strict: R 0.10, CUE_S 0.03, CUE_DB 3.0, CUE_CENTS 30: 13160/17817 = 0.7386, +5.43 points**; synth 14514/16939 = 0.8568 (−0.0005 against off); real: notes −0.9% to −2.2%, Litany verse-4 1.993 → 1.993, Conclusion split 0.917, Claude-read 50 → 50 ms / 0.81 → 0.82, 60 → 60 / 0.69 → 0.69. 8 of the 19 strict settings reach +5.0 (all at CUE_S 0.03; R 0.10, CUE_DB 2.0, CUE_CENTS 15 gives +4.98), the CUE_S 0.05 ones +2.2 to +3.1. Best within Q1: R 0.30, CUE_CENTS 40: 0.7714, +8.71 (synth 14526), but there the Litany's split-half falls 0.984 → 0.370 and the Conclusion's and Midnight's notes −4.7% and −4.4%; R 0.25, CUE_DB 2.5, CUE_CENTS 30: +8.70; the default +8.43 |
| go/no-go (Task 4 Step 5) | e201c57 | (a), (b) hold; (c dev) +8.43 ≥ +5.0; (d) holds but for the Q1 (A) exception, exactly as the ruling foresaw (2.065 ≤ 2.10, −5.4% ≥ −6%). Step 4 not applied: config.py unchanged. **GO at the default settings** (HINT_RADIUS_S 0.25, CUE_S 0.03, CUE_DB 2.0, CUE_CENTS 25). Flagged to the controller: Q1's premise ("every variant that helps … tips the Litany over 2.0") does not hold within the bounds; R 0.10 / CUE_DB 3.0 / CUE_CENTS 30 passes (d) strictly at +5.43 (0.43 over the bar, against 3.43 at the default) |

| h-synth-on (held-out 8100–8199, once, `--onset-held-out --times synth`) | cd3255d | tokens 14431/17315 = 0.8334; fast 2828/3968, move 4888/5798, note 5073/5354, pause 609/649, vibrato 1033/1309; parse 800/800; crashed 0; pulse 197/200, step 189/200; round trip failed 25/800; 52 hymns under 85% |
| h-synth-off (B) | cd3255d | tokens 14432/17315 = 0.8335. Bar (b): on − off = −0.00006 ≥ −0.002: PASS |
| h-al-on (aligner-like) | cd3255d | tokens 13188/17738 = 0.7435; fast 1963/3968, move 4731/5798, note 4930/5354, pause 572/649, vibrato 992/1309; parse 800/800; crashed 0; pulse 197/200, step 186/200; start error median of medians 52 ms, within 250 ms 0.973; round trip failed 89/800; 86 hymns under 85% |
| h-al-off (B) | cd3255d | tokens 12239/18727 = 0.6535; fast 1510/3968; parse 800/800; crashed 0; pulse 177/200, step 187/200; round trip failed 100/800; 99 hymns under 85% |
| bar (c held-out) | cd3255d | **Official (matched/slots, as the bar defines it): 0.7435 − 0.6535 = +8.99 points: PASS (≥ +5.0).** On a fixed denominator (matched tokens only, the rule-off 18727 slots): (13188 − 12239)/18727 = +5.07 points. They differ because with the rule on the interpreter writes fewer extra tokens, so the slots shrink (18727 → 17738). Dev, the same two ways: +8.43 official, about +3.8 fixed ((13361 − 12658)/18498) |
| h-al-true-on (aligner-like, true inputs, reference) | cd3255d | tokens 13497/17737 = 0.761; parse 800/800; crashed 0; round trip failed 74/800 |
| h-mms-on (8100–8119, `--times aligner --count 20`, reference) | cd3255d | crashed 8 of 160 phrases, all in seed 8112, ContractError "no step size in any section, and no move between held notes to fit a rough one from" (the known limit, out of scope); no baseline-phrase crash; parse 152/160; tokens 729/3821 = 0.190; start median 10245 ms, within 250 ms 0.027 |
| h-node-on / h-node-off (`note_onsets.evaluate synthetic --first-seed 8100 --count 100`, rule on / `--hint-radius 0`) — bar (a) | cd3255d | identical: inside syllables matched 1917/2025 (1972 found), F1 0.9592 (precision 0.972, recall 0.942 at 16 kHz); breaths 202/207 (209 found). ≥ 0.9, on ≥ off: PASS |
| held-out verdict | cd3255d | (a) PASS, (b) PASS, (c) PASS, (e) PASS for the gated runs (0 crashes, parse 800/800 in synth, aligner-like and true-input runs); the MMS reference has the known-limit crash only. Run once, no rerun |

Held-out commands (zero-call, `L` = `work/onset-robust-logs`, each with `--first-seed 8100 --count 100 --onset-held-out --interpreter baseline --jobs 4 --dump L/<name>.jsonl`; rule-off runs add `--out-root /Users/mark/workplace/coptish/coptish-string-notation/work/onset-robust/hard --onset-hint-radius 0`): `h-synth-on` and `h-synth-off` with `--times synth`; `h-al-on` and `h-al-off` with `--times aligner-like`; `h-al-true-on` with `--times aligner-like --inputs true`; `h-mms-on` with `--times aligner --count 20`. Node: `.venv/bin/python -m hymnstring.nodes.note_onsets.evaluate synthetic --first-seed 8100 --count 100` (`h-node-on`), with `--hint-radius 0` (`h-node-off`).

Logs: `work/onset-robust-logs/b-*.txt` and `.jsonl` (not committed). Task 4's: `d-*.txt`, `.jsonl`, `d-real-0.25.txt`, `d-real-scan1.txt`, `d-real-grid.txt`, `d-al-perhymn.txt`, `d-synth-perhymn.txt`, `d-real-0.10-db3-c30.txt`, `d-real-0.30-c40.txt`, `t4-tune-*.txt`. Scratch harnesses: `real-onsets.py`, `scan-real.py`, `tune.py`, `stage-starts.py` in the scratchpad folder.

## Self-Review

- **Spec coverage.**
  - Part 1 (onset tolerance): Task 3, measured in Task 4 and Task 5.
  - Part 2 (fallback crash): Task 2, with bar (e) checked in Tasks 2, 4 and 5.
  - Every decision the brief asked for is set out in D1–D7.
  - The bars, seeds, versions, no-call rule and request-text rule are in Global Constraints and D5–D7.
  - The one conflict, bar (d) against the Litany, is owner question Q1.
- **Types.**
  - The rule-off setting is named the same way everywhere: `HINT_RADIUS_S` in config, `--hint-radius` on the node CLI, `--onset-hint-radius` on the Slice B CLI.
  - `_retime(syllables, candidates, cued, hop)` and `_has_cue(t, voiced, energy, pitch, hop)` match between their Interfaces and Step 5.
  - `prepare(..., hint_radius=None)` matches between its Interfaces and the test.
- **Risk.** The real-audio checks are knife-edge; the Conclusion's split-half moved 0.1 with five notes in onset-fix-2. Task 4 therefore compares rule on and off on the same cached tracks, never across code versions.
