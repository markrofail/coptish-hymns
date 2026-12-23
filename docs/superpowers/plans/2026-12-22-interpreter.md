# Hazzat Interpreter Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PLAN.md Phase 3 item 3, the hazzat interpreter: an LLM node that writes a hymn's string notation one phrase at a time from text summaries of the measurements. Each phrase is checked by the parser and by the round-trip check, and is retried up to 3 times. The node is then scored on synthetic hymns within a fixed budget of live calls.

**Architecture:** Code turns the node inputs into per-phrase evidence: syllables, note candidates, pitch in steps above the phrase's lowest note, and lengths in half notes. Claude writes one phrase. Code parses and validates it, checks its syllables, and runs the round-trip check on the hymn so far. A failure goes back to Claude with its errors, up to 3 tries in all. A rule-based **baseline writer** turns the same evidence into notation with no calls. It serves as the zero-cost reference, as the fallback when no try parses, and as the tool for testing the evidence and the evaluation plumbing before any calls are spent. Every answer is recorded under the main checkout's `work/llm` and replayed afterwards.

**Tech Stack:** Python 3.12, pydantic 2.14.2, numpy 1.26.4, the existing `hymnstring.llm.Recorder` (Claude Code `claude -p` on the owner's Pro login, `claude-opus-5-5`, effort high), the round-trip check node, the pattern miner node, the synthesiser and the Phase 2 audio nodes. No new dependencies.

**Spec:** PLAN.md Phase 3 item 3 and its Done-when, "Testing and metrics", and Phase 4 Slice B (which consumes this node); CONTEXT.md sections 2 and 4; `hymnstring/notation/SPEC.md`; and the controller's decisions of 2026-12-22, written out below under "Decisions". The Done-when, verbatim: "on synthetic hymns: every output parses, at least 85% of tokens are correct (owner's decision, 2026-12-23: 90% is revisited once hand-tapped real notes exist; the remaining errors are upstream onset errors that can't be fixed safely on synthetic audio alone), and at least 95% of phrases pass within 3 tries."

## Global Constraints

- Work only in `/Users/mark/workplace/coptish/coptish-string-notation/.worktrees/interpreter` on branch `interpreter`. Never `cd` to the main checkout. Never use `git stash`.
- Run tests as `.venv/bin/python -m pytest …`, never `.venv/bin/pytest`. Run CLIs as `.venv/bin/python -m hymnstring…` from the worktree root, without `-I`. The shared venv's editable install points at the main checkout, and only `-m` from the worktree puts this branch's code first.
- No new dependencies (matplotlib and PIL are not installed; a new one needs the owner's OK).
- Tests never call Claude. `tests/conftest.py` already guards `anthropic.Anthropic` and `claude`. No test sets `HYMNSTRING_LLM=record`.
- **Subagents never record.** Only the controller runs a command with `HYMNSTRING_LLM=record`, one batch at a time, after writing down that batch's estimate. Implementer subagents never set `HYMNSTRING_LLM`.
- **Budget: about 500 live calls for the whole milestone**, tuning and held-out included (Decision D1).
- **Seeds:** dev 4000–4049; DEV2 5200–5299 (a second dev range, ruled 2026-12-23); CHECK 5600–5699; held-out 4100–4149, run once on the final code after review. Never use seeds below 4000. Seeds 1000–2399 and 3000–3499 are spent by other milestones. Spent elsewhere (the node fixes on this branch): 5000–5599, 5700–5999 (5600–5699 reserved as the check range) and 6000–6799.
- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM." Pitch reaches the model in steps relative to the phrase, from the given step size, and length in half notes.
- Model, effort and backend come from `hymnstring/llm/config.py` only (`claude-opus-5-5`, `high`, `claude_code`). Never name a model anywhere else.
- **No contract change.** `InterpreterInput` and `HymnString` stay as they are. If a task finds it needs one, it stops and reports. The controller checks with the owner, because `HymnString` is used widely.
- Recordings and evaluation caches live under the main checkout's `work/`, found by `hymnstring.slice_a.run.work_dir()`, so they outlive this worktree. They are never committed. Never delete a held-out recording.
- Each node runs from the command line, JSON in and JSON out (`python -m hymnstring.nodes.hazzat_interpreter --in …`).
- Every commit message ends with these two lines:
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1
  ```

## Decisions

These were made by the controller (on the owner's standing instructions) or by this plan. Each is marked for the owner to see.

- **D1. Call budget: 500 live calls.** The estimate assumes 1.35 calls per phrase: a 75% first-try pass rate and 40% of second tries passing (1 + 0.25 + 0.25 × 0.4). The batches are:

  | Batch | Seeds | Phrases | Expected calls | `--max-calls` |
  | --- | --- | --- | --- | --- |
  | B0 smoke + thinking check | 4000 | 4 | 6 | 12 |
  | B1 dev pilot | 4001–4010 | 40 | 54 | 100 |
  | R prompt revisions, at most 2 | ≤ 5 hymns of 4001–4010 each | ≤ 40 | ≤ 54 | 60 in all |
  | B2 dev confirm | 4011–4025 | 60 | 81 | 130 |
  | B3 true step and pulse (only if the budget allows) | 4001–4005 | 20 | 27 | 40 |
  | C1 check (fresh seeds; not a gate, not a tuning set) | 5600–5611 (12 hymns) | 48 | ~52 | 60 |
  | B4 held-out, once | 4100–4149 | 200 | 270 | min(1.3 × P, 560 − calls spent): see "B4 cap" below |
  | **Total** (first estimate, before B2b and C1) | | 364 | **492** | |

  B2b (4026–4037, 48 phrases, 52 live calls) ran after B2, on the fixed pulse; 229 calls were spent before C1. The owner's budget for the rest (2026-12-23): 229 + ~52 (C1) + ~210 (B4) = 491 ≤ 500.

  Tokens, before any recording: about 6.5k input per call (a system prompt of at most 14,000 characters ≈ 4k tokens, a user message ≈ 1.5k, Claude Code overhead ≈ 1k) and about 4.3k output (≈ 0.3k answer plus an assumed 4k of thinking). At 492 calls that is about 3.2M input and 2.1M output tokens. B0's recorded usage replaces these guesses.
  Stop rules:
  1. Stop after B0 if thinking is off (D15).
  2. Before B4, apply the B4 cap rule below: if calls spent plus its projection P exceed 500, ask the owner.
  3. A usage-limit error, or any other failed call, ends the batch: its hymn is unfinished and not judged, no new hymn starts, and the report gives no verdict. Rerunning the same command resumes it, because recorded answers replay free.
  4. Seeds 4026–4049 were used (B2b and the zero-call proxy) and are tuned.

  Check C1 go/no-go: C1 does not gate B4 and is not a tuning set. Stop and analyse before B4 only if thinking is off, parse is below 100%, the pass rate is below 90%, or tokens are below 0.80 on C1; otherwise run B4 with no change.

  B4 cap: projection P = (live calls ÷ phrases pooled over B2, B2b and C1) × 200. Cap = min(1.3 × P, 560 − calls spent). If calls spent + P > 500, ask the owner before starting B4.
- **D2. Hymns are 4 phrases long, with one tempo and step section, and a syllable starts each phrase's first note.** The bar's unit is the phrase. At a fixed budget, more short hymns cover more tempi, steps, noise levels and node errors (which are per hymn) than fewer long ones, and short hymns keep the "hymn so far" in each prompt small. Task 7 checks the node inputs on these short hymns at no cost. If the step or pulse node lands within 10% in fewer than 90% of dev hymns, the controller switches to 6 phrases and cuts each batch's hymn count so its phrase count stays within 10% (B4 becomes 4100–4133).
- **D3. A phrase is a text line.** Phrase `p{k+1}` is `PreparedText.lines[k]`. Its window runs from its first syllable's start to the next line's first syllable start, or, for the last line, to the later of the track's end and its last syllable's end. A phrase is always `ltr` (Coptic). Direction comes from the text, is not scored, and so the synthesiser's random `rtl` phrases don't matter.
- **D4. "Token correct" (definition).** Each phrase is reduced to its **audible tokens**:
  1. Expand repeats, remove motif brackets, leave out lyrics and vowel labels, and leave out the phrase's join.
  2. A note becomes `("note" | "vibrato" | "fast", length)`, a pause `("pause", length)` and a move `("move", abrupt, change)`.
  3. Then normalise what the synthesiser sings identically:
     - drop bare ticks `!`;
     - count a fast bead of whole-number length as a plain note (`>2{* *}` is sung as `1 1`);
     - merge adjacent pauses;
     - ignore abruptness on a move that follows a pause, since no slide is sung there.

  The written and true token lists are aligned by a longest common subsequence. A written token is **correct** when that alignment pairs it with an equal true token. Token accuracy is Σ matched ÷ Σ max(written length, true length), summed over every phrase of every hymn. Joins are reported apart (D9).
- **D5. "Pass within 3 tries" is judged over the phrases whose true string passes.** Those are the phrases whose true string passes the round-trip check on its own true prefix (phrases 1..k) with the same inputs. A phrase that fails even when written perfectly traces to a node error and says nothing about the interpreter. The share over all phrases is printed beside it. Token accuracy and parsing are judged over all phrases.
- **D6. "Every output parses"** means every phrase's final notation came from a try that parsed, validated and carried the right syllables. When none of the 3 tries does, the node writes the baseline phrase so the hymn stays valid, and the evaluation counts that phrase as failing the parse bar.
- **D7. No answer is refused.** `ask_json` is called without `check`, so every answer is recorded and a parse failure is an ordinary try whose error goes into the next try's message. If an answer were refused, record mode would ask again with the same key while replay found nothing, and the two runs would diverge.
- **D8. The evidence the model sees.** All of it is text:
  - pitch in steps above the phrase's lowest note candidate (0.1-step resolution);
  - lengths and offsets in half notes;
  - each move's **glide time** in milliseconds: how long the pitch spends in the middle half of the move, which shows a slope or a corner (slides take a fixed time, not a share of the beat);
  - a contour per syllable, sampled every 0.25 half notes;
  - note candidates from the onset node, breaths, vibrato width in steps, and pattern occurrences named by phrase and candidate.

  The evidence text never contains "Hz", "cents", "BPM" or "semitone". Round-trip caveats and notes are passed verbatim, under a heading that calls them doubts about the step and pulse measurements, not faults in the string.
- **D9. Joins.** The prompt tells the model to write a join for every phrase after the first, measured from the previous phrase's last note, and to leave it out only when either note has no pitch. Whether the true string starts a new chain is a random draw the audio cannot show, so joins are not tokens. Join agreement (written change = true change, from hymn levels) is reported without a bar.
- **D10. After 3 failed tries, the last try that parsed is kept**, and the phrase counts as not passing. When none parsed, the baseline phrase is kept (D6).
- **D11. Baseline writer.** It writes notation from the evidence by rule. It has no join, motifs or repeats, so it is always valid. It runs with `max_tries=1`.
- **D12. `last_try` / `last_report`.** A phrase that `last_report` marks as passing is kept without a call. A failing one is rewritten, with its last notation and errors as context, which does not use up a try. A kept phrase that no longer validates against a rewritten prefix is rewritten too.
- **D13. Realism is not measured** in this milestone. The budget goes to the gate.
- **D14. Storage.** Recordings: `HYMNSTRING_LLM_STORE`, else `work_dir() / "llm"`, named `interpreter-<key16>.json`. The audio-chain cache is `work_dir() / "interp-eval-cache" / "plain" / "<seed>.json"`; delete it when an audio node changes.
- **D15. Thinking check.** After B0, read `response.usage.output_tokens_details.thinking_tokens` from every new recording. If no call has a positive value, stop and report: Claude Code's scripted mode is not thinking at effort high. The owner decides.
- **D16. Red and gray letters are checked locally.** Before the round-trip check, each written syllable must match the text's syllable (added letters left out), with the same silent and added letters as `Sounds`. Letters and positions are compared, not bracket spelling, so `<-ϩ><-ⲁ>` and `<-ϩⲁ>` both pass.

**Contract changes: none.** One shared module changes additively: `random_hymn` gets a keyword-only `syllable_per_phrase=False` (Task 1), and every existing seed's hymn stays the same. `tests/test_graph.py::test_unbuilt_node_stops_after_checking_its_input` is replaced, because the node is now built (Task 6).

## Review Focus

1. **Noise around a good answer**: a `p3 ltr:` prefix, code fences, hazzat-sign aliases (`↑`, `①`), extra spaces or a trailing newline. These are cleaned and made canonical without costing a try (Task 6, `test_answer_is_cleaned`, `test_aliases_become_canonical`).
2. **Pro usage limit hit mid-batch**: the hymn is marked unfinished, nothing half-written is saved, no bar is judged, and rerunning resumes from the recordings (Task 7, `test_writer_error_marks_the_hymn_unfinished`; Task 8, `test_capped_hymn_is_not_judged`).
3. **Replay determinism**: rerunning a recorded batch in replay mode makes zero calls and gives identical rows. That needs deterministic user messages and no refused answers (Task 5, `test_user_message_is_deterministic`; Task 7, `test_rerun_in_replay_makes_no_calls`).
4. **Thin evidence**:
   - a phrase with no voiced frames;
   - a syllable with no note start;
   - a syllable missing from the syllable times;
   - a hymn whose step is None in every section.

   The first two give evidence with None values, not a crash. The last two give a `ContractError` that names what is missing (Task 3).
5. **Motif label conflicts across phrases**: the model reuses `#1` with another shape. The validator's message becomes the try's error, and the run doesn't crash (Task 6, `test_motif_shape_conflict_is_a_try_error`).

---

## File Structure

| File | Responsibility |
| --- | --- |
| `hymnstring/synth/random_hymns.py` (modify) | `syllable_per_phrase` option |
| `hymnstring/nodes/hazzat_interpreter/lyrics.py` | lyric flags and the canonical lyric form from `Sounds` |
| `hymnstring/nodes/hazzat_interpreter/hymns.py` | the evaluation's hymns, synthetic sounds, cached audio-chain outputs, `case(seed, inputs)` |
| `hymnstring/nodes/hazzat_interpreter/score.py` | audible tokens, LCS alignment, phrase score, join changes |
| `hymnstring/nodes/hazzat_interpreter/config.py` | the node's settings |
| `hymnstring/nodes/hazzat_interpreter/evidence.py` | phrase windows, note candidates, contours, joins, patterns, and the evidence text |
| `hymnstring/nodes/hazzat_interpreter/baseline.py` | the 1.5-step rule and the rule-based phrase |
| `hymnstring/nodes/hazzat_interpreter/prompt.md` | the system prompt |
| `hymnstring/nodes/hazzat_interpreter/prompt.py` | `SYSTEM`, `SCHEMA`, `Try`, `PhraseRequest`, `user_message`, `library_lines` |
| `hymnstring/nodes/hazzat_interpreter/loop.py` | writers, answer cleaning, the per-phrase try loop |
| `hymnstring/nodes/hazzat_interpreter/__init__.py` (modify) | the node: `run`, `NODE`, docstring with Known limits |
| `hymnstring/nodes/hazzat_interpreter/evaluate.py` | scoring runs, bars, report, CLI, call cap, estimate |
| `hymnstring/nodes/hazzat_interpreter/usage.py` | token and thinking summary of recordings |
| `tests/interpreter_helpers.py` | `given(lines)`, `true_heard(seed)`, `FakeWriter` |
| `tests/test_interpreter_*.py`, `tests/test_hazzat_interpreter_node.py` | one test file per module |

---

### Task 1: Synthetic hymns, sounds and cached inputs

**Files:**
- Modify: `hymnstring/synth/random_hymns.py` (`random_hymn`, `_Writer.phrase`, `_Writer.lyric`)
- Create: `hymnstring/nodes/hazzat_interpreter/lyrics.py`, `hymnstring/nodes/hazzat_interpreter/hymns.py`, `tests/interpreter_helpers.py`
- Test: `tests/test_synth_random.py` (add), `tests/test_interpreter_hymns.py`

**Interfaces:**
- Produces:
  - `random_hymn(seed: int, phrases: int | None = None, *, syllable_per_phrase: bool = False) -> RandomHymn`
  - `lyrics.lyric_flags(lyric: notation.Syllable) -> tuple[str, tuple[tuple[int, str], ...], tuple[tuple[int, str], ...]]`: the NFC written text with added letters left out; silent letters as (index in that text, letter); added letters as (insertion point in that text, letter). These are the same conventions as `slice_a.check._flags_on_page`.
  - `lyrics.lyric_form(text: str, sound: SyllableSound) -> str`: the lyric to write, such as `ⲧ<+ⲉ>ⲛ`, with no trailing colon. Adjacent letters with the same mark share one bracket.
  - `hymns.PHRASES = 4`, `hymns.DEV = range(4000, 4050)`, `hymns.HELD_OUT = range(4100, 4150)`, `hymns.DEFAULT_CACHE = work_dir() / "interp-eval-cache"`
  - `hymns.interpreter_hymn(seed: int) -> tuple[HymnString, SynthSettings]`
  - `hymns.synthetic_sounds(string: HymnString, text: PreparedText) -> Sounds`
  - `@dataclass(frozen=True) hymns.Heard(track: PitchTrack, notes: NoteStarts, pulse: PulseUnit, step: StepSize, patterns_node: Patterns, patterns_true: Patterns)`
  - `hymns.heard(seed: int, cache: Path) -> Heard` (calls `hymns._sing_and_hear(seed)` on a cache miss)
  - `@dataclass(frozen=True) hymns.Case(seed: int, string: HymnString, settings: SynthSettings, truth: GroundTruth, data: InterpreterInput)`
  - `hymns.case(seed: int, inputs: Literal["node", "true"], cache: Path) -> Case`
  - `tests/interpreter_helpers.true_heard(seed: int) -> Heard`: built from `true_values`, with no audio, and patterns from the miner on the true values. It is cached with `functools.lru_cache`.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_synth_random.py`:
    - `test_syllable_per_phrase_starts_every_phrase_on_a_syllable`: for each seed in 4000–4049, `random_hymn(seed, phrases=4, syllable_per_phrase=True)`. In `walk_chains`, the first `FlatNote` of every phrase has a `Syllable` lyric.
    - `test_syllable_per_phrase_off_changes_nothing`: for seeds 0–49, `random_hymn(seed, phrases=6) == random_hymn(seed, phrases=6, syllable_per_phrase=False)`. The existing `test_default_hymns_unchanged` must still pass untouched.
  - In `tests/test_interpreter_hymns.py`:
    - `test_every_phrase_is_one_text_line`: for each seed in `DEV`:
      - `string, settings = interpreter_hymn(seed)`;
      - `len(string.phrases) == 4 == len(synthetic_text(string, settings).lines)`;
      - `len(settings.sections) == 1`;
      - `build_score(parse_hymn(string.text), settings)` does not raise.

      For each seed in `HELD_OUT`, only check that it builds (no figures).
    - `test_lyric_form_examples`:
      - `ⲧⲛ` with added `(1, "ⲉ")` → `ⲧ<+ⲉ>ⲛ`;
      - `ϩⲁ` with silent `(0, "ϩ")` → `<-ϩ>ⲁ`;
      - `ⲁⲙϩ` with silent `(2, "ϩ")` → `ⲁⲙ<-ϩ>`;
      - `ⲡⲓ` with no flags → `ⲡⲓ`.

      Each `f"p1 ltr: {form}:1"` survives `write_line(parse_line(...))` unchanged.
    - `test_synthetic_sounds_rebuild_every_lyric`: for seeds 4000–4009, for every written syllable `i` of the true string, `lyric_flags(parse of lyric_form(text.syllables[i].text, sounds.syllables[i]))` equals `lyric_flags(true lyric)`, and every `romanised` matches `^[a-z']+$`.
    - `test_heard_is_cached`: monkeypatch `hymns._sing_and_hear` with a counting stub returning `true_heard(seed)`. Call `heard(4000, tmp_path)` twice. Expect one call, and `tmp_path / "plain" / "4000.json"` exists.
    - `test_case_inputs`: with `heard` stubbed:
      - `case(4000, "node", tmp_path).data.syllable_times == truth.syllable_times`, and its `pulse_unit` and `step_size` are the stub's;
      - with `"true"`, they are `truth.pulse_unit` and `truth.step_size`;
      - `library`, `last_try` and `last_report` are None in both.
    - `test_seeds_outside_the_ranges_are_refused`: `case(3999, …)`, `case(4050, …)` and `case(4099, …)` raise `ValueError`.
- [ ] **Step 2: Run them and see them fail**: `.venv/bin/python -m pytest tests/test_synth_random.py tests/test_interpreter_hymns.py -q` → the new tests FAIL (unexpected keyword, missing module).
- [ ] **Step 3: Implement.**
  - **`random_hymn`**: `_Writer` gets `force_syllable: bool`. `phrase()` sets a per-phrase flag `open_phrase = True`. `lyric()` still draws `roll` exactly as before. When the flag is set and lyrics are on, it returns a syllable, draws the syllable choice as usual, and clears the flag. With the option off, no draw changes.
  - **`interpreter_hymn`** mirrors `pulse_unit.evaluate.test_hymn` for one section:
    - `string = random_hymn(seed, phrases=PHRASES, syllable_per_phrase=True).string`;
    - `rng = random.Random(seed + 2_000_000)`;
    - one `SynthSection(first_phrase=0, half_note_s=rng.uniform(0.15, 0.5), step_cents=rng.uniform(80, 240))`;
    - `heard = pitch_contour.evaluate.conditions(seed)`;
    - settings: `random_settings(seed, PHRASES).model_copy(update={"sections": (section,), "sample_rate_hz": heard.sample_rate_hz, "noise_snr_db": heard.noise_snr_db, "echo_rt60_s": heard.echo_rt60_s, "timing_wobble": WOBBLES[(seed // 8) % 4], "drift_cents_per_min": DRIFTS[(seed // 16) % 5]})`, with `WOBBLES` from `pulse_unit.evaluate` and `DRIFTS` from `step_size.evaluate`.
  - **`synthetic_sounds`**: sounds from `pronounce.letters.word_sounds((text,), (False,))[0]` (fallback `("a",)` if empty), `romanised=romanise(sounds)`, and flags from `lyric_flags` of the true string's written syllables, in order.
  - **`_sing_and_hear`** follows `round_trip_check.evaluate.hear`: sing, write a temporary wav, then run the pitch node, the onsets node (true syllable times), the pulse node (`synthetic_text`), the step node, and the pattern miner twice (`MinerInput` with the node pulse, then with the true pulse; `library=None`).
  - **`heard`** writes all six parts as JSON atomically (`.tmp`, then rename).
  - **`case`**: `text = synthetic_text(string, settings)`; syllable times always true; track, notes and the matching patterns from `heard`; step and pulse from `heard` (`"node"`) or from the truth (`"true"`); `sounds=synthetic_sounds(...)`; `library=None`. It refuses seeds outside `DEV` and `HELD_OUT`.
- [ ] **Step 4: Run them and see them pass** (same command), then the whole suite: `.venv/bin/python -m pytest -q` → all pass.
- [ ] **Step 5: Commit**: `git add hymnstring/synth/random_hymns.py hymnstring/nodes/hazzat_interpreter/lyrics.py hymnstring/nodes/hazzat_interpreter/hymns.py tests/interpreter_helpers.py tests/test_synth_random.py tests/test_interpreter_hymns.py` and `git commit` with the message "Interpreter: synthetic hymns with a syllable per phrase, synthetic sounds, cached node inputs", plus the two attribution lines.

### Task 2: Token scoring

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/score.py`
- Test: `tests/test_interpreter_score.py`

**Interfaces:**
- Produces:
  - `Token = tuple`: `("note" | "vibrato" | "fast" | "pause", Fraction)` or `("move", bool, int)`
  - `phrase_tokens(phrase: Phrase) -> tuple[Token, ...]` (D4)
  - `matched_pairs(written: Sequence[Token], true: Sequence[Token]) -> list[tuple[int, int]]`: one longest-common-subsequence alignment, as index pairs
  - `@dataclass(frozen=True) PhraseScore(matched: int, slots: int, true_by_type: dict[str, int], matched_by_type: dict[str, int])`, where type is `token[0]`
  - `score_phrase(written: Phrase, true: Phrase) -> PhraseScore`, with `slots = max(len(written tokens), len(true tokens))`
  - `join_change(phrase: Phrase) -> int | None`: a move's change, `0` for `=`, None for no join
  - `true_join_changes(hymn: Hymn) -> list[int | None]`: for each phrase, the hymn level of its first note minus the hymn level of the previous phrase's last note, using `walk_chains` and `notation.flatten.chain_offsets`; None for phrase 0
  - `bracket_counts(phrase: Phrase) -> tuple[int, int]`: the number of motif uses and repeats in `flatten(phrase.items)`

- [ ] **Step 1: Write the failing tests** (parse each with `parse_line("p1 ltr: …")`, or as `p2` for a join):
  - `test_equivalent_writings_have_equal_tokens`, pairs:
    - `(1)x3` / `1 1 1`;
    - `(1 ^ 1)x2` / `1 ^ 1 v 1 ^ 1`;
    - `#1[2 ^ 1] 2` / `2 ^ 1 2`;
    - `2 ! 2` / `2 2`;
    - `>2{* *}` / `1 1`;
    - `2 .2 .2 2` / `2 .4 2`;
    - `2 .2 !^ 2` / `2 .2 ^ 2`;
    - `ⲁ:2 ^ (ⲁ):1` / `ⲉ:2 ^ 1`;
    - `p2 ltr: v2 1 ^ 2` / `p2 ltr: 1 ^ 2`.
  - `test_audible_differences_differ`:
    - `2 ^ 2` / `2 !^ 2`;
    - `2 ^ 2` / `2 ^2 2`;
    - `~2` / `2`;
    - `>1{* *}` / `1 1`;
    - `2 2` / `4`;
    - `2 .2 2` / `2 2`.
  - `test_tokens_of_a_phrase`: `phrase_tokens` of `ⲁ:2 ^ ~1 .2 v >1{* ^ *}` is `(("note", F(2)), ("move", False, 1), ("vibrato", F(1)), ("pause", F(2)), ("move", False, -1), ("fast", F(1, 2)), ("move", False, 1), ("fast", F(1, 2)))`.
  - `test_score_counts`, against the true phrase `2 ^ 1 v 2 .2 4` (7 tokens):
    - identical → 7/7;
    - one length changed → 6/7;
    - one token dropped → 6/7;
    - one token added → 7/8;
    - the one-token phrase `1` → 1/7.

    `matched_by_type["move"]` counts only the matched moves.
  - `test_join_change`: `p2 ltr: v2 1` → -2; `p2 ltr: = 1` → 0; `p2 ltr: ! 1` → 0; `p1 ltr: 1` → None.
  - `test_true_join_changes`: for the hymn `p1 ltr: 1 ^ 2` / `p2 ltr: v 1` / `p3 ltr: 2` → `[None, -1, 0]`.
  - `test_bracket_counts`: `#1[2 ^ 1] (1)x2 #1[2 ^ 1]` → `(2, 1)`.
- [ ] **Step 2: Run and see it fail**: `.venv/bin/python -m pytest tests/test_interpreter_score.py -q` → FAIL (no module).
- [ ] **Step 3: Implement** in `score.py`.
  - `phrase_tokens` walks `notation.flatten(phrase.items)` (no join, so the first note has no move):
    - a `FlatNote` with a move: emit the move token, unless it is a bare tick `Move(True, 0)`; after a pause, emit it with `abrupt=False`;
    - then the note token; a fast bead with `length.denominator == 1` is `"note"`;
    - a `FlatPause` adds its length to an immediately preceding pause token, or else emits one.
  - `matched_pairs` is the textbook O(n·m) LCS table with a backtrack; phrases hold at most a few hundred tokens.
- [ ] **Step 4: Run and see it pass**, then the whole suite → all pass.
- [ ] **Step 5: Commit**: "Interpreter: audible-token scoring (D4)", plus the attribution lines.

### Task 3: Evidence

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/config.py`, `hymnstring/nodes/hazzat_interpreter/evidence.py`
- Modify: `tests/interpreter_helpers.py` (add `given`)
- Test: `tests/test_interpreter_evidence.py`

**Interfaces:**
- Consumes: `lyrics.lyric_form` (Task 1).
- Produces:
  - `config`, the starting values:
    - `MAX_TRIES = 3`
    - `SAMPLE_HALF_NOTES = 0.25` (contour spacing)
    - `MID_SHARE = 0.6` (the middle share of a candidate whose voiced frames give its pitch)
    - `MIN_VOICED_FRAMES = 3`
    - `VIBRATO_OVERLAP = 0.5` (the share of a candidate a vibrato span must cover)
    - `GLIDE_LOOKAHEAD_S = 0.1`
    - `SAME_STEPS = 0.5`, `LEAP_STEPS = 1.5`
    - `ABRUPT_MS = 25`, `FAST_HALF_NOTES = 0.75` (both baseline only; tuned in Task 7)
  - `@dataclass(frozen=True) PhraseWindow(index: int, phrase_id: str, first_syllable: int, last_syllable: int, start_s: float, end_s: float)`
  - `phrase_windows(data: InterpreterInput) -> tuple[PhraseWindow, ...]` (D3)
  - `@dataclass(frozen=True) Candidate(number: int, kind: Literal["note", "pause"], start_hn: float, length_hn: float, syllable: int | None, lyric: str | None, steps: float | None, move_steps: float | None, glide_ms: int | None, vibrato_steps: float | None, cause: str, confidence: float)`. Here `syllable` and `lyric` are set on the first note of each syllable, and `cause` is one of `syllable_start`, `pitch_change`, `resung`, `added` or `breath`.
  - `@dataclass(frozen=True) SyllableView(index: int, text: str, lyric: str, sounds: str, start_hn: float, length_hn: float, contour: tuple[float | None, ...])`
  - `@dataclass(frozen=True) PhraseEvidence(index: int, phrase_id: str, line_text: str, phrase_count: int, start_s: float, end_s: float, half_note_s: float, step_cents: float, syllables: tuple[SyllableView, ...], candidates: tuple[Candidate, ...], join_steps: float | None, join_glide_ms: int | None, join_gap_hn: float | None, patterns: tuple[str, ...])`
  - `hymn_evidence(data: InterpreterInput) -> tuple[PhraseEvidence, ...]`
  - `evidence_text(ev: PhraseEvidence) -> str`
  - `tests/interpreter_helpers.given(lines: list[str], *, half_note_s=0.3, step_cents=150.0, slope_s=0.08) -> InterpreterInput`: built from `true_values` with no audio, using `miner_helpers.hymn_string`, `synthetic_text`, `synthetic_sounds`, `Patterns(patterns=())`, and `library`, `last_try` and `last_report` None.

- [ ] **Step 1: Write the failing tests:**
  - `test_windows_follow_text_lines`: with `given(["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 .2"])`, ids are `p1` and `p2`. `p1` runs from 0 to the start of `ⲟ`, and `p2` from there to at least the track's end.
  - `test_candidates_match_notes_on_true_inputs`: with `given(["ⲁ:2 ^ 1 ^2 ⲉ:2 2 v ~2 .2 ⲟ:1"])`:
    - 7 candidates, of kinds note ×5, pause, note;
    - rounded lengths are `2,1,2,2,2,2,1`;
    - the 6 notes have steps within ±0.15 of `0,1,3,3,2,2`;
    - candidate 4 has cause `resung`;
    - candidate 5 has `vibrato_steps` within ±0.1 of `100/150`;
    - lyrics sit on candidates 1, 3 and 7.
  - `test_glide_tells_slope_from_corner`: with `given(["ⲁ:2 ^ 2 !^ 2"], slope_s=0.12)`, the first move has `glide_ms >= 40` and the second `glide_ms <= 10`.
  - `test_contour_samples_every_quarter_half_note`: in `given(["ⲁ:4 !^ ⲉ:2"])` (a corner, so no glide), syllable `ⲁ` has 16 samples, each within ±0.15 of 0.0.
  - `test_join_reports_the_move_between_phrases`: `given(["ⲁ:2 ^ 2", "v2 ⲉ:2"])` → `ev[1].join_steps` within ±0.15 of `-2.0`; `ev[0].join_steps is None`.
  - `test_syllable_without_a_note_start_gets_a_candidate`: drop the second syllable's note start from `data.note_starts`. A candidate appears at that syllable's start with cause `added` and confidence 0, carrying its lyric.
  - `test_unvoiced_phrase_has_no_steps`: replace every `f0_hz` with None. The evidence builds, and every `steps`, `move_steps` and contour value is None.
  - `test_patterns_are_named_by_phrase_and_candidate`: one `Pattern("x", "exact", "audio", 0.9, occurrences=<spans of p1 n1–n2 and p2 n1–n2>)` → both phrases' `patterns` contain `"p1 n1–n2"` and `"p2 n1–n2"`.
  - `test_no_step_anywhere_is_a_contract_error`: every `step_cents` None → `ContractError` whose message contains "step".
  - `test_missing_syllable_time_is_a_contract_error`: drop one `SyllableTime` → `ContractError` naming the syllable index.
  - `test_evidence_text_is_relative_and_stable`: the text contains "half notes", "steps" and every lyric form. Lowercased, it contains none of "hz", "cents", "bpm" or "semitone". Two calls give equal text.
- [ ] **Step 2: Run and see it fail**: `.venv/bin/python -m pytest tests/test_interpreter_evidence.py -q`.
- [ ] **Step 3: Implement** `evidence.py`. Rules the tests don't fix:
  - **Lookups**: the unit and step are the pulse and step sections that contain the window's middle. With no such section, take the nearest; if that step is None, take the nearest section with a step. A hymn with no step at all is a `ContractError`.
  - **Candidates**: note starts inside the window. Each ends at the next note start, at a breath that starts after it, or at the window's end, whichever comes first. A breath inside the window becomes a pause candidate. A syllable window with no note start gets an `added` candidate at its start.
  - **Pitch**: cents = 1200·log2(f0) of the voiced frames in the middle `MID_SHARE` of the candidate, median, needing at least `MIN_VOICED_FRAMES` frames. The phrase reference is the lowest candidate pitch. `steps = (cents − reference) / step_cents`, rounded to 0.1.
  - **Move**: `move_steps` is the difference from the previous pitched candidate. `glide_ms` counts the frames in `[previous start, this start + GLIDE_LOOKAHEAD_S]` whose pitch lies strictly between the 25% and 75% points of the move, times `hop_s × 1000`. Frames within half a vibrato width of a vibrato note's own pitch don't count, so a vibrato swing is not mistaken for a slide. It is None when either pitch is None or the move is under `SAME_STEPS`.
  - **Vibrato**: `vibrato_steps = width_cents / step_cents` of a `PitchTrack.vibrato` span covering at least `VIBRATO_OVERLAP` of the candidate.
  - **Join**: from the previous phrase's last pitched candidate to this phrase's first, on this phrase's step. `join_gap_hn` is the silence between them.
  - **Patterns**: map each occurrence to the candidates whose start lies in `[start_s − 0.05, end_s)` in any phrase. A pattern touching this phrase gives one line: `pattern <id> (<kind>, <seed>, score <0.00>): p1 n2–n6; p3 n1–n5`.
  - **Text**: `evidence_text` renders, in order:
    - a header (`Phrase p2, line 2 of 4: <line text>`);
    - one line stating the units: "Lengths and offsets are in half notes; pitch is in steps above this phrase's lowest note; glide is the milliseconds a move spends in its middle half";
    - the syllables, each with its exact lyric form and sounds;
    - the contour per syllable, with `·` for unvoiced;
    - one row per candidate;
    - the join;
    - the patterns.

    Use fixed-precision formatting (`f"{x:.1f}"`) so the text is deterministic.
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Commit**: "Interpreter: per-phrase evidence in steps and half notes (D3, D8)", plus the attribution lines.

### Task 4: Baseline writer

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/baseline.py`
- Test: `tests/test_interpreter_baseline.py`

**Interfaces:**
- Consumes: `PhraseEvidence`, `config` (Task 3).
- Produces:
  - `level_change(steps: float) -> int`: |Δ| < `SAME_STEPS` → 0; below `LEAP_STEPS` → ±1; otherwise ±floor(|Δ| + 0.5)
  - `baseline_phrase(ev: PhraseEvidence) -> str`: notation with no join, motifs or repeats

- [ ] **Step 1: Write the failing tests:**
  - `test_level_change_rule`: 0.4→0, 0.5→1, 1.49→1, 1.5→2, 2.4→2, 2.5→3, −0.3→0, −1.6→−2.
  - `test_baseline_reproduces_simple_phrases_on_true_inputs`: for each of `ⲁ:2 ^ ⲉ:2 v 1 .2 ⲟ:4`, `ⲁ:2 ^2 ~2 !v 2` and `ⲁ:1 1 ^ ⲉ:2` (`given([...])`), `score_phrase(parse(baseline), true)` has `matched == slots`.
  - `test_baseline_writes_fast_groups_for_short_notes`: `ⲁ:2 >1{* ^ *} 2` → the output contains `>1{` and scores in full.
  - `test_baseline_is_always_valid`: for seeds 4000–4009, take the true string's own evidence (`true_heard`, `"true"` inputs). Each baseline phrase parses on its own, the baseline hymn is a valid `HymnString`, and `round_trip_check.text.text_errors(hymn, text)` is empty.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `baseline_phrase`. Walk the candidates in order:
  - Drop a leading pause.
  - A pause → `.{max(1, round(length))}`, with no move before it.
  - A run of note candidates each shorter than `FAST_HALF_NOTES` half notes → one fast group `>{max(1, round(sum))}{…}`, one `*` per candidate, with the moves between them.
  - Any other note → `{lyric:}{~ if vibrato}{max(1, round(length))}`.
  - The move before a note is `level_change(move_steps)`, written with `!` when its `glide_ms < ABRUPT_MS` and the event before it was a note. A None move counts as 0.
  - Lyrics go on the candidates that carry them.
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Commit**: "Interpreter: baseline writer (D11)", plus the attribution lines.

### Task 5: Prompt, schema and user message

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/prompt.md`, `hymnstring/nodes/hazzat_interpreter/prompt.py`
- Modify: `pyproject.toml` (`[tool.setuptools.package-data]` gets `"hymnstring.nodes.hazzat_interpreter" = ["prompt.md"]`)
- Test: `tests/test_interpreter_prompt.py`

**Interfaces:**
- Consumes: `PhraseEvidence`, `evidence_text` (Task 3).
- Produces:
  - `SYSTEM: str` (the text of `prompt.md`)
  - `SCHEMA = {"type": "object", "properties": {"notation": {"type": "string"}, "reason": {"type": "string"}}, "required": ["notation", "reason"], "additionalProperties": False}`
  - `@dataclass(frozen=True) Try(notation: str, parsed: bool, passed: bool, errors: tuple[str, ...], caveats: tuple[str, ...] = (), notes: tuple[str, ...] = ())`
  - `@dataclass(frozen=True) PhraseRequest(evidence: PhraseEvidence, so_far: tuple[PhraseString, ...], tries: tuple[Try, ...], library: tuple[str, ...])`
  - `user_message(request: PhraseRequest) -> str`
  - `library_lines(entry: LibraryEntry | None, phrase_id: str) -> tuple[str, ...]`: the latest string's phrase with this id, and each correction for this id as `before → after (comment)`

- [ ] **Step 1: Write the failing tests:**
  - `test_examples_in_the_prompt_are_canonical`: every line inside a fenced block tagged `notation` in `SYSTEM` survives `write_line(parse_line(f"p2 ltr: {line}"))` unchanged. There are at least 5 such lines, one of them the demo phrase from SPEC.md.
  - `test_prompt_states_the_rules`: `SYSTEM` contains "1.5 steps", "half note", "abrupt", "not faults in your string" and `"notation"`, and `len(SYSTEM) <= 14000`.
  - `test_schema`: `SCHEMA["required"] == ["notation", "reason"]` and `SCHEMA["additionalProperties"] is False`.
  - `test_user_message_has_the_evidence_and_the_task`: the message contains `evidence_text(ev)`, every so-far line `p1 ltr: …`, and `"Write phrase p2."`.
  - `test_user_message_shows_earlier_tries_with_errors`: tries are `Try("2 ^", False, False, ("the phrase ends on a move",))` and `Try("2 ^ 2", True, False, ("pitch: median error 0.61 steps",), ("step suspect: …",), ("pulse unit suspect: …",))`. The message contains both notations, both errors, and both doubts, under a heading containing "not faults in your string".
  - `test_user_message_is_deterministic`: equal requests give equal messages.
  - `test_library_lines`: an entry whose string has `p2` and a correction for `p2` → the lines contain that notation and `before → after`. `None` gives `()`.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Write `prompt.md`** (at most 14,000 characters). Sections, in order:
  1. **The job**: write one phrase of string notation from measurements; make the cantor-like calls.
  2. **The format**, condensed from `hymnstring/notation/SPEC.md`:
     - the token table, canonical ASCII only;
     - lengths in half notes; one bead per note; levels never written;
     - moves: slope or corner, and sizes;
     - joins and `=`;
     - repeats; motifs, shifted motifs and the strict-motif rule;
     - syllables, vowel labels, and `<+…>` and `<-…>`;
     - the 11 validity rules, one line each;
     - the grammar.
  3. **Reading the measurements** (D8): the onset node can miss notes or add extra ones; the contour is the ground truth for pitch.
  4. **The calls**:
     - a move of more than one level only when the measured leap is at least 1.5 steps; under 0.5 steps is no move; otherwise 1;
     - `!` only when the move is abrupt: a glide time near 0 ms where the hymn's other moves glide;
     - `~` for a candidate with vibrato over most of its length, rather than three short notes;
     - a re-sung note on the same level is `2 2`;
     - notes shorter than a half note form a fast group;
     - breaths are pauses;
     - `(…)xN` for consecutive equal copies;
     - a motif tag for pattern candidates whose shape (moves, kinds, lengths) is the same; labels continue the hymn so far's numbering; a later use repeats the first use's shape exactly; `#n+k` for the same shape at another level within a chain; leave the tag off when unsure;
     - a join on every phrase after the first (D9);
     - every syllable of the line once, in order, written exactly as given, on the candidate that carries it;
     - never semitones, pitch names, seconds or BPM.
  5. **Feedback**: what `text:`, `pitch:`, `join:`, `motif:` and parser or validator messages mean. Doubts (caveats and notes) are about the step and pulse measurements, not faults in your string: don't bend the string to fit a doubtful step or unit.
  6. **The answer**: `{"notation": …, "reason": …}`. The notation holds only this phrase's join and items, on one line, with no id or direction. The reason is one short sentence.
  7. **Examples**: at least 5 fenced `notation` blocks, each with one line of evidence summary before it.

  Then write `prompt.py`. `user_message` joins these parts with blank lines:
  1. the evidence text;
  2. "Hymn so far:" followed by the so-far lines (`PhraseString` rendered as `id dir: notation`), or "This is the first phrase.";
  3. the library lines, if any;
  4. each earlier try, as "Try n wrote: `…`" followed by its errors;
  5. "Doubts about the step and pulse measurements (not faults in your string):" followed by the last try's caveats and notes, if any;
  6. `Write phrase {phrase_id}.`
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Commit**: "Interpreter: system prompt, schema and user message", plus the attribution lines.

### Task 6: The try loop and the node

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/loop.py`
- Modify: `hymnstring/nodes/hazzat_interpreter/__init__.py`, `tests/test_graph.py` (replace `test_unbuilt_node_stops_after_checking_its_input`), `tests/interpreter_helpers.py` (add `FakeWriter`)
- Test: `tests/test_interpreter_loop.py`, `tests/test_hazzat_interpreter_node.py`

**Interfaces:**
- Consumes: Tasks 1, 3, 4 and 5; `round_trip_check.run`; `Recorder.ask_json(name, system, user, schema, check=None)`.
- Produces:
  - `class Writer(Protocol): def write(self, request: PhraseRequest) -> str`
  - `class ClaudeWriter: __init__(self, recorder: Recorder)`. `write` returns `recorder.ask_json("interpreter", SYSTEM, user_message(request), SCHEMA)["notation"]`, with no `check` (D7).
  - `class BaselineWriter`: `write` returns `baseline_phrase(request.evidence)`
  - `clean_notation(answer: str, phrase_id: str) -> str`: strips whitespace and surrounding code fences or backticks, strips a leading `<id> ltr:` or `<id> rtl:`, and collapses runs of spaces. A newline left inside raises `ValueError("write one line only")`.
  - `@dataclass(frozen=True) PhraseResult(phrase_id: str, tries: tuple[Try, ...], notation: str, parsed: bool, passed: bool, kept: bool)`
  - `@dataclass(frozen=True) Interpretation(string: HymnString, phrases: tuple[PhraseResult, ...])`
  - `interpret(data: InterpreterInput, writer: Writer, max_tries: int = config.MAX_TRIES) -> Interpretation`
  - `hymnstring.nodes.hazzat_interpreter.store() -> Path`: `HYMNSTRING_LLM_STORE`, else `work_dir() / "llm"`
  - `hymnstring.nodes.hazzat_interpreter.run(data: InterpreterInput) -> HymnString`; `NODE = Node("hazzat_interpreter", InterpreterInput, HymnString, run)`
  - `tests/interpreter_helpers.FakeWriter(answers: dict[str, list[str]])`: pops the next answer for `request.evidence.phrase_id` and keeps every request in `.requests`

- [ ] **Step 1: Write the failing tests** (inputs from `given([...])`, with 2–3 phrases):
  - `test_correct_answers_take_one_try_each`: answering the true notations gives one try per phrase, all passed. `interp.string` equals the true string with every direction `ltr`.
  - `test_parse_failure_is_retried_within_the_budget`: `p1` answers `["2 ^", true]` → 2 tries. Try 1 has `parsed=False` and an error from the parser or validator. Request 2's `tries` holds try 1. The phrase passes.
  - `test_round_trip_failure_is_sent_back_with_errors`: with `given(["ⲁ:2 ^ ⲉ:2", "v ⲟ:4 ^ 2"])`, `p2` answers `["v ⲟ:4 ^3 2", "v ⲟ:4 ^ 2"]`, so the first answer holds the last 2 half notes 2 levels too high. Try 1 has `parsed=True`, `passed=False` and an error starting with `pitch:`. Request 2 shows that error.
  - `test_three_failures_keep_the_last_parsed_try`: answers `[wrong1, "x(", wrong2]` → 3 tries; the final notation is `wrong2` in canonical form; `passed=False`, `parsed=True`.
  - `test_no_parse_in_three_tries_falls_back_to_the_baseline`: answers `["x(", "y(", "z("]` → exactly 3 writer calls, `parsed=False`, the notation is the canonical `baseline_phrase(ev)`, and the hymn is a valid `HymnString`.
  - `test_wrong_syllables_fail_before_the_round_trip`: one syllable misspelt. Monkeypatch `loop._round_trip` with a counter. The try's error contains the expected `lyric_form`, and the counter is unchanged for that try.
  - `test_wrong_red_letter_is_a_try_error`: writing `ⲧⲛ:` where the sounds give `ⲧ<+ⲉ>ⲛ` → an error naming `ⲧ<+ⲉ>ⲛ` (D16). Writing `<-ϩ><-ⲁ>` for an expected `<-ϩⲁ>` passes.
  - `test_answer_is_cleaned`: `clean_notation("```\np2 ltr: ⲁ:2 ^ 1\n```", "p2") == "ⲁ:2 ^ 1"`, and `"1\n2"` raises `ValueError`.
  - `test_aliases_become_canonical`: an answer `ⲁ:2 ↑ 1` is accepted on try 1 and stored as `ⲁ:2 ^ 1`.
  - `test_motif_shape_conflict_is_a_try_error`: `p1` true has `#1[ⲁ:2 ^ 1]`; `p2` answers `#1[ⲉ:2 v 1]` first → try 1 has the validator's message; no crash.
  - `test_last_try_passed_phrases_are_kept`: `last_try` is the true string and `last_report` marks `p1` passed and `p2` failed with `("pitch: x",)`. The writer is called only for `p2`; `p1` has `kept=True` and no tries. `p2`'s first request carries a `Try` with the last notation and `"pitch: x"`.
  - `test_baseline_runs_one_try`: `interpret(data, BaselineWriter(), max_tries=1)` → one try per phrase.
  - `test_claude_writer_passes_no_check`: a fake recorder captures the call: `name == "interpreter"`, `system is SYSTEM`, `schema is SCHEMA`, `check is None`.
  - `test_claude_writer_replays_a_recording`: write a recording file the way `tests/pronounce_helpers.record` does (key from `Recorder(tmp).key(SYSTEM, user, SCHEMA)`, file `interpreter-<key16>.json`, response text `{"notation": <true p1>, "reason": "r"}`). `ClaudeWriter(Recorder(tmp, mode="replay")).write(request)` returns that notation.
  - In `tests/test_hazzat_interpreter_node.py`, `test_node_without_recordings_is_a_contract_error`: with `HYMNSTRING_LLM_STORE=tmp_path` set by monkeypatch, `run_node(NODE, given([...]).model_dump(mode="json"))` raises `ContractError` containing `hazzat_interpreter` and `HYMNSTRING_LLM=record`.
  - In `tests/test_graph.py`, replace the unbuilt-node test with `test_interpreter_node_without_recordings_stops_with_a_record_hint`. Run the subprocess as before, with `env = os.environ | {"HYMNSTRING_LLM": "replay", "HYMNSTRING_LLM_STORE": str(tmp_path)}`. Expect return code 2, and stderr containing `HYMNSTRING_LLM=record`.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `loop.interpret`:
  ```
  evidence = hymn_evidence(data); accepted = []           # PhraseString list
  for k, ev in enumerate(evidence):
      tries = context_from_last_try(k)                      # D12; () or (Try,) that does not count
      if kept (passed in last_report and still validates): accept, continue
      for t in range(max_tries):
          answer = writer.write(PhraseRequest(ev, tuple(accepted), tries, library_lines(...)))
          problem, phrase = _check_text(answer, ev, accepted, data)   # clean, parse_hymn(prefix), validate(...)
          if problem: record Try(answer, False, False, (problem,)); continue   # messages, not rule names
          report = _round_trip(prefix_string, k, data)       # RoundTripInput on lines 0..k
          check = report.phrases[k]
          record Try(canonical, True, check.passed, check.errors, check.caveats, report.notes)
          if check.passed: break
      final = last parsed Try's canonical notation, else canonical baseline_phrase(ev) (parsed=False)
  ```
  `_check_text` builds the prefix text from the accepted phrases plus `f"{id} ltr: {cleaned}"`, then:
  - `parse_hymn` (resolves `[...]#n` across phrases; a `NotationError` message is the problem);
  - `validate(hymn)` (all `Problem.message`s joined with `; `);
  - the syllables of phrase k against the line's syllables and `Sounds` flags (D16).

  It returns the canonical notation from `write_line`. `_round_trip` runs `round_trip_check.run(RoundTripInput(...))` with `text` cut to lines 0..k and their syllables (fingerprint and tradition kept), `syllable_times` cut to those syllables, `catch_all` spans starting before the cut, and the full track, pulse and step. A `ContractError` from it propagates.

  Then `__init__.run`: `Recorder(store())` (a `ValueError` becomes `ContractError`), then `interpret(data, ClaudeWriter(recorder)).string`. A `ReplayMiss` becomes `ContractError(f"hazzat_interpreter: {error}. Run this node once with HYMNSTRING_LLM=record, with Claude Code signed in, to record Claude's answers.")`, and any other `LLMError` becomes `ContractError(f"hazzat_interpreter: Claude's answer failed: {error}")`. The module docstring gives the loop, D3, D6, D7, D10, D12 and D16, and a first "Known limits" list:
  - phrases are text lines;
  - one step and unit per phrase, looked up at its middle;
  - joins, ticks and fast marks with whole-number lengths aren't scored.
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Commit**: "Interpreter: per-phrase try loop with parse, syllable and round-trip checks; the node", plus the attribution lines.

### Task 7: Evaluation, with zero-call baseline runs

**Files:**
- Create: `hymnstring/nodes/hazzat_interpreter/evaluate.py`
- Modify: `hymnstring/nodes/hazzat_interpreter/config.py` (tuned `ABRUPT_MS`, `FAST_HALF_NOTES` with dev figures in comments)
- Test: `tests/test_interpreter_evaluate.py`

**Interfaces:**
- Consumes: Tasks 1–6; `pulse_unit.evaluate.score` and `step_size.evaluate.score` (ratios per true section).
- Produces:
  - `@dataclass(frozen=True) PhraseRow(seed: int, phrase_id: str, tries: int, first_parsed: bool, parsed: bool, passed: bool, true_passes: bool, matched: int, slots: int, true_by_type: dict, matched_by_type: dict, join_written: bool, join_right: bool | None, motifs: tuple[int, int], repeats: tuple[int, int])`, where `motifs` and `repeats` are (written, true)
  - `@dataclass(frozen=True) HymnRow(seed: int, status: Literal["done", "unrecorded", "limit", "capped", "crash"], message: str, phrases: tuple[PhraseRow, ...], pulse_ratio: float | None, step_ratio: float | None)`
  - `@dataclass(frozen=True) Summary(inputs: str, writer: str, hymns: tuple[HymnRow, ...], calls: int)`
  - `evaluate_seed(seed: int, inputs: str, writer: Writer, max_tries: int, cache: Path) -> HymnRow`
  - `bars(summary: Summary) -> list[tuple[str, bool]]`; `report_lines(summary: Summary) -> list[str]`
  - `prepare(seeds: Sequence[int], cache: Path, jobs: int) -> None`: fills the audio-chain cache in a `spawn` process pool, or in-process when `jobs <= 1`, so that tests' monkeypatches apply
  - `evaluate(seeds, inputs, writer_name, workers, cache, recorder: Recorder | None) -> Summary`: `prepare`, then hymns on a thread pool of `workers`. `Summary.calls` is `getattr(recorder, "calls", 0)` until Task 8 makes it real.
  - `main(argv: list[str] | None = None) -> int`, with flags:
    - `--first-seed` (required) and `--count` (default 1);
    - `--inputs {node,true}` (default `node`) and `--interpreter {claude,baseline}` (default `claude`);
    - `--held-out`;
    - `--workers` (default 4) and `--jobs` (default 1);
    - `--cache-dir` (default `hymns.DEFAULT_CACHE`) and `--store` (default `store()`);
    - `--dump PATH`: a JSON-lines file, one line per phrase, holding the seed, id, true notation, every try and the token score.

    Exit codes: 0 when every bar holds, 1 when one fails, 2 for bad arguments.

- [ ] **Step 1: Write the failing tests:**
  - `test_bars_hold_and_fail`, on hand-built `Summary` rows:
    - all parsed → PASS; one `parsed=False` → the parse bar FAILs;
    - tokens 850/1000 → PASS; 849/1000 → FAIL (the 85% bar of 2026-12-23);
    - passes 95/100 over `true_passes` rows → PASS; 94/100 → FAIL;
    - rows with `true_passes=False` are left out of that bar but appear in its "over all" text.
  - `test_unfinished_hymns_are_not_judged`: one `HymnRow` with status `limit` makes every bar FAIL, with "not judged" in its label.
  - `test_report_lines_name_the_figures`: the lines contain "every output parses", "first-try parse", "tokens correct", "pass within 3 tries", "join", "motif" and "node pulse within 10%".
  - `test_evaluate_seed_scores_against_the_true_string`: with `hymns.heard` monkeypatched to `true_heard` and a `FakeWriter` answering the true phrases:
    - every phrase is matched in full, parsed and passed, with 1 try;
    - with `BaselineWriter()` and `max_tries=1`, every row has `tries == 1`.
  - `test_writer_error_marks_the_hymn_unfinished`: a writer raising `LLMError("Claude usage limit reached")` → status `limit`, and `message` contains "usage limit".
  - `test_replay_miss_marks_the_hymn_unrecorded`: a writer raising `ReplayMiss` → status `unrecorded`.
  - `test_rerun_in_replay_makes_no_calls`:
    1. Monkeypatch `config.BACKEND = "claude_code"`.
    2. Build a fake `run` that answers each request with the true notation of the phrase named in `"Write phrase pN."`, as Claude Code's JSON.
    3. Run `evaluate_seed` with `ClaudeWriter(Recorder(tmp, mode="record", run=fake))`.
    4. Run it again with `Recorder(tmp, mode="replay", run=<fails if called>)`.

    The two `HymnRow`s are equal.
  - `test_cli_refuses_seeds_outside_the_ranges`: `main` returns 2 for each of:
    - `["--first-seed", "3999"]`;
    - `["--first-seed", "4040", "--count", "20"]`;
    - `["--first-seed", "4100"]` (no `--held-out`);
    - `["--first-seed", "4000", "--held-out"]`.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement** `evaluate.py`.
  - `evaluate_seed`:
    - build `case`, run `interpret`, and score each written phrase against the true phrase of the same index (`score_phrase`, `join_change`, `true_join_changes`, `bracket_counts`);
    - `true_passes[k]` is `round_trip_check.run` on the true string's phrases 0..k with the same inputs (cut as in `loop._round_trip`), phrase k's `passed`;
    - `pulse_ratio` and `step_ratio` are the node-to-true ratios for `"node"` inputs, and None for `"true"`;
    - `ReplayMiss` → `unrecorded`; an `LLMError` whose text contains "limit" → `limit`; any other exception → `crash`, with the message.
  - `bars`:
    1. `every output parses: n/N` holds iff n == N > 0;
    2. `tokens correct: M/S = x (>= 85%)` (owner's decision, 2026-12-23: 90% is revisited once hand-tapped real notes exist; the remaining errors are upstream onset errors that can't be fixed safely on synthetic audio alone);
    3. `phrases passing within 3 tries: p/q over phrases whose true string passes (>= 95%); over all phrases p'/N`.

    Any unfinished hymn makes every bar `… not judged: k hymns unfinished` and False. The label notes "reference, not the gate" when `writer == "baseline"` or `inputs == "true"`.
  - `report_lines`:
    - one line per hymn: seed, status, phrases passed, tries, tokens;
    - the tries histogram (1/2/3/fallback) and the first-try parse share;
    - tokens by type;
    - join agreement and motif and repeat counts;
    - node pulse and step within 10% (share of hymns);
    - the live calls made;
    - then the bars and an overall verdict.
  - Seed guard in `main`: every seed is in `DEV`, or every seed is in `HELD_OUT` with `--held-out`.
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Zero-call runs (no Claude; CPU heavy, so run one at a time):**
  - `.venv/bin/python -m hymnstring.nodes.hazzat_interpreter.evaluate --first-seed 4000 --count 50 --interpreter baseline --jobs 4` (node inputs; this also fills the cache for all dev seeds);
  - the same with `--inputs true`.

  Then tune the baseline's `ABRUPT_MS` (try 10, 15, 20, 25, 30, 40) and `FAST_HALF_NOTES` (try 0.6, 0.75, 0.9) for baseline token accuracy on 4000–4049 with node inputs. Write each value's figure in the `config.py` comment. Report:
  - baseline parse, tokens and pass, for both inputs;
  - node pulse and step within 10% on the 50 dev hymns (the D2 check: below 90% on either goes to the controller before Task 9);
  - the wall time.
- [ ] **Step 6: Commit**: "Interpreter: evaluation, bars and zero-call baseline figures", plus the attribution lines.

### Task 8: Budget tools: call cap, estimate and usage summary

**Files:**
- Modify: `hymnstring/nodes/hazzat_interpreter/evaluate.py`
- Create: `hymnstring/nodes/hazzat_interpreter/usage.py`
- Test: `tests/test_interpreter_budget.py`

**Interfaces:**
- Consumes: `Recorder` (it subclasses it); `evaluate.main`.
- Produces:
  - `class CallCapReached(LLMError)`
  - `class CappedRecorder(Recorder)`: `__init__(self, store, max_calls: int | None, **kwargs)`, with attribute `calls: int`. It overrides `_call` to count live calls under a lock and raises `CallCapReached` *before* a call once `calls == max_calls`. Replayed answers never reach `_call`, so they don't count.
  - `evaluate` additions:
    - `--max-calls N`, required when `HYMNSTRING_LLM=record` with `--interpreter claude` (exit 2 otherwise, with a message naming `--max-calls`);
    - a capped hymn gets status `capped` and no new hymn starts after the cap. In `evaluate_seed`, `CallCapReached` is caught before `ReplayMiss` and before the "limit" text test;
    - `Summary.calls = recorder.calls`;
    - `--estimate`: makes no writer calls and prints the hymns, the phrases, the system-prompt characters, the mean and max first-try user-message characters (the hymn so far filled in from baseline phrases), the estimated input tokens per call (`(system + user chars) / --chars-per-token + 1000`), projected calls at 1.0, at `--calls-per-phrase` and at 3.0 per phrase, and projected input and output tokens (`--output-per-call`). Defaults: `--calls-per-phrase 1.35 --output-per-call 4000 --chars-per-token 3.0`.
  - `usage.py`:
    - `@dataclass(frozen=True) Usage(name: str, input_tokens: int, output_tokens: int, thinking_tokens: int | None, cost_usd: float | None, user_chars: int)`. Here `input_tokens` is input plus cache-creation plus cache-read tokens, `thinking_tokens` is `usage.output_tokens_details.thinking_tokens`, and `cost_usd` is `response.cost_estimate_usd`.
    - `read_usage(store: Path, since: float | None = None) -> list[Usage]`: files `interpreter-*.json` with an mtime at or after `since`.
    - `summary_lines(usages: list[Usage]) -> list[str]`.
    - `main(argv) -> int`, with flags `--store` and `--since <ISO time>`. Exit 0; exit 2 when there are no recordings; exit 3 when no call has `thinking_tokens > 0`, printing "thinking is off".

- [ ] **Step 1: Write the failing tests:**
  - `test_capped_recorder_stops_before_the_cap`: with `config.BACKEND = "claude_code"` monkeypatched and a fake `run` returning a valid Claude Code JSON, `CappedRecorder(tmp, 2, mode="record", run=fake)`:
    - two distinct asks succeed;
    - a third raises `CallCapReached`, and the fake was run twice;
    - asking the first request again returns its recording, and `calls` stays 2.
  - `test_record_mode_needs_a_cap`: `monkeypatch.setenv("HYMNSTRING_LLM", "record")`. `main(["--first-seed", "4000"])` returns 2, and stderr names `--max-calls`.
  - `test_capped_hymn_is_not_judged`: a writer raising `CallCapReached` → status `capped`; the bars say "not judged".
  - `test_estimate_makes_no_calls`: with `hymns.heard` stubbed and `ClaudeWriter.write` monkeypatched to fail, `main(["--first-seed", "4000", "--count", "2", "--estimate", "--jobs", "1", "--cache-dir", str(tmp_path)])` returns 0, and stdout contains "projected calls" and "input tokens".
  - `test_usage_reads_thinking_tokens`: two hand-written recordings with `usage = {"input_tokens": 100, "cache_read_input_tokens": 2000, "output_tokens": 900, "output_tokens_details": {"thinking_tokens": 700}}` and `cost_estimate_usd = 0.05` → `input_tokens == 2100` and `thinking_tokens == 700`; the summary contains the means; `main` returns 0.
  - `test_usage_flags_thinking_off`: recordings with `thinking_tokens` 0 or missing → `main` returns 3, printing "thinking is off".
  - `test_usage_since_filters_by_time`: with `os.utime` → only the newer file is read.
- [ ] **Step 2: Run and see it fail.**
- [ ] **Step 3: Implement**, per the Interfaces block.
- [ ] **Step 4: Run and see it pass**, then the whole suite.
- [ ] **Step 5: Print the estimates for B0, B1, B2, B3 and B4** with `--estimate`, using the D1 seeds; B3 with `--inputs true`, B4 with `--held-out`. B4's estimate only builds prompts, so it spends no held-out answers. Paste the five outputs into the report.
- [ ] **Step 6: Commit**: "Interpreter: call cap, estimate and usage summary (D1, D15)", plus the attribution lines.

### Task 9: Dev batches (recording is controller-only)

Each batch follows the same steps:
1. Run its `--estimate` and write the projected calls and tokens in the batch log below.
2. **CONTROLLER ONLY:** record, with `HYMNSTRING_LLM=record`, the batch's `--max-calls`, `--store /Users/mark/workplace/coptish/coptish-string-notation/work/llm`, `--dump …/work/interp-eval-logs/<batch>.jsonl`, and stdout teed to `…/work/interp-eval-logs/<batch>.txt`. Note the time first.
3. Run `usage --since <that time>`.
4. Rerun the same command without `HYMNSTRING_LLM` and with `--max-calls 0`. The report must be identical, with "live calls: 0".
5. Add the batch's line to the log.

- [ ] **Step 1: B0 (seed 4000, `--workers 1`, cap 12), then the thinking check (D15).** Exit 3 from `usage` means **STOP**: report to the controller, who asks the owner. Otherwise, record in the log the thinking tokens (mean and min), the input and output tokens per call, and the characters per input token. Re-estimate B1–B4 with `--output-per-call` and `--chars-per-token` set from them.
- [ ] **Step 2: B1 (4001–4010, cap 100).**
- [ ] **Step 3: Analysis (a subagent may do this; no recording).** Read B1's dump and the recordings' `reason` fields. Sort every failed try into one of four kinds:
  - a node error (the true string fails too);
  - a format error (parse or validator);
  - a syllable error;
  - a judgement error (a wrong move size, abruptness, length, vibrato or fast group).

  Propose at most 2 revisions to `prompt.md`, `evidence_text` or the loop. Each revision is a code change made by a subagent with its tests in replay, and committed.
- [ ] **Step 4: Revisions (cap 60 in all).** After each committed revision, the **controller** re-records at most 5 hymns from 4001–4010 and compares them with B1 on the same seeds.
- [ ] **Step 5: B2 dev confirm (4011–4025, cap 130), on the final dev code.** Report the three bars, marked as dev figures. If a bar misses, stop and report to the controller with the analysis; seeds 4026–4049 and any leftover calls are the controller's to rule on.
- [ ] **Step 6: B3 (true step and pulse, 4001–4005, `--inputs true`, cap 40)**, run only if calls spent plus B4's projection plus 27 ≤ 500. Otherwise skip it and say so in the log.
- [ ] **Step 7: Write the dev figures** (B2 bars, tries histogram, tokens by type, join agreement, thinking tokens) into the node docstring and the `config.py` comments, and commit: "Interpreter: dev figures (B0–B3)", plus the attribution lines.

### Task 10: Review, held-out run and docs

- [ ] **Step 1: Whole-branch review** (the controller dispatches it, per subagent-driven development). Fixes run in replay. **After B2, a fix may not change any request's text** (`SYSTEM`, `SCHEMA`, `user_message`, `evidence_text`), because that would make the dev figures stale and need new calls. Such a fix needs a controller ruling.
- [ ] **Step 2: B4 projection.** B4 cap: projection P = (live calls ÷ phrases pooled over B2, B2b and C1) × 200. Cap = min(1.3 × P, 560 − calls spent). If calls spent + P > 500, ask the owner before starting B4.
- [ ] **Step 3: CONTROLLER ONLY: the held-out run, once**: `HYMNSTRING_LLM=record .venv/bin/python -m hymnstring.nodes.hazzat_interpreter.evaluate --first-seed 4100 --count 50 --held-out --max-calls <cap> --store … --dump …/work/interp-eval-logs/b4.jsonl`, teed to `b4.txt`. A usage-limit stop is resumed by the same command; never delete a held-out recording. Then run `usage --since` and the replay check.
- [ ] **Step 4: Docs.**
  - In PLAN.md, below Phase 3 item 3, add "Held-out result (date, seeds 4100–4149, node inputs, code <sha>)" with:
    - every output parses n/N;
    - tokens correct x (M/S);
    - pass within 3 tries p/q over phrases whose true string passes, and p'/N over all;
    - live calls used in the milestone;
    - one sentence on the token definition (D4) and the pass bar (D5).

    Don't change the Done-when text.
  - In the node docstring, update "Known limits" and the figures: thinking status; realism not measured (D13); one step and unit per phrase; unscored joins, ticks and whole-length fast marks; the budget-limited sample size; library use only through the prompt.
  - Fill in the batch log.
- [ ] **Step 5: Run the whole suite**: `.venv/bin/python -m pytest -q` → all pass. Then commit: "Interpreter: held-out result and docs", plus the attribution lines.

## Batch log

Dates are 2026-12-22 except C1 and B4 (2026-12-23). Code commits are the code each batch was recorded on (B0's is the Task 8 commit, inferred from the ledger order; B3 shares B2's code). "Baseline" is the zero-call baseline on the same seeds, on node inputs unless marked true. Tokens are correct/slots.

| Batch | Seeds | Code | Live calls | Parse | Tokens | Pass (judged/all) | Baseline, same seeds | Note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B0 | 4000 | f392f93 | 4 | 4/4 | 93/98 = 0.949 | 4/4 | — | smoke run; thinking on (mean 704) |
| B1 | 4001–4010 | 6713486 | 44 | 40/40 | 706/814 = 0.867 | 39/40 | 702/826 = 0.850 | below 90%; Claude +1.7; analysis led to R1, R2 |
| R1 | 4002–4003, 4005–4006, 4009 | 582000c | 24 | — | 335/391 = 0.857 (B1, same seeds: 320/391 = 0.818) | 20/20 | — | slope glide and expect; revision cap 60 |
| R2 | 4002, 4004–4006, 4010 | e96386d | 23 | — | 347/414 = 0.838 (B1, same seeds: 330/414 = 0.797) | 20/20 | — | voiced-to and gap lines; contour-inside removed (precision 1/3); 47 of 60 revision calls used |
| B2 | 4011–4025 | e96386d | 62 | 60/60 | 1042/1315 = 0.792 | 60/60 | 1019/1329 = 0.767 (true 1125/1329 = 0.847) | dev, below 90%; node losses 212 of 273 (pulse 125, onsets 58, pitch 29); led to the pulse fix |
| B3 | 4011–4015, true inputs | e96386d | 20 | 20/20 | 373/445 = 0.838 | 20/20 | true 348/452 = 0.770 | measures the interpreter without step/pulse errors; B2 on the same seeds 326/445 = 0.733 |
| B2b | 4026–4037 | dc1d200 | 52 | 48/48 | 815/975 = 0.836 | 47/48 | node 0.793, true 0.805 | dev with the fixed pulse; Claude +4.3; stop for the owner |
| C1 | 5600–5611 | 800dc93 | 49 | 48/48 | 948/1053 = 0.900 | 48/48 | 934/1067 = 0.875 | check, not the gate; go |
| B4 | 4100–4149 (held-out, once) | 800dc93 | 214 | 200/200 | 3695/4193 = 0.881 | 196/196 (199/200) | node 3605/4247 = 0.849 (true 0.866) | the gate; all bars hold at 85% |

Total live calls: 492 of 500 (4 + 44 + 24 + 23 + 62 + 20 + 52 + 49 + 214). The replay checks of B1, B2, B3, B2b, C1 and B4 were identical with 0 live calls at the time. The later request-text change (M4) means B0–B2b recordings replay only at facd7b3.

### Evidence push (node fixes, after B2b)

Owner decision 2026-12-22 ("Keep 90%, fix nodes"): the Done-when stayed at 90% and the nodes were fixed. The proxy was the zero-call baseline's token accuracy on node inputs, pooled over 150 hymns (dev 4000–4049 plus dev set 2, 5200–5299), 0.8317 at the start of the push. The glide, pulse octave and short vibrato figures were each measured alone against that 0.8317.

| Fix | Commit | Pooled proxy |
| --- | --- | --- |
| Note onsets: slide arrival, breath under echo, DIP_DB 4.0 | a0efc84 | dev 4000–4049 0.842 → 0.868 (pooled 0.832 after, with 5200–5299) |
| Glide timing below the 10 ms hop | e93c07e | 0.8317 → 0.8391 (mostly proxy-only for the baseline's 15 ms rule) |
| Pulse octave merge | 8b628a3 | 0.8317 → 0.8363 |
| Short vibrato (sine-fit pass) | 3d33ce8 | 0.8317 → 0.8451 |
| Note onsets, second pass: shaped dips | 40bf99b | stacked 0.8570 → 0.8625 |
| Step/evidence crash fix (no step found) | 9924016, d35661d | fresh 5700–5799 pool 0.8242 → 0.8396 |

The stacked proxy (0.8625) missed the raised gate of 0.876, and fresh seeds read about 0.82–0.84, so the work stopped for the owner. Owner decision 2026-12-23 ("85% now, 90% later"): the Done-when is 85% of tokens; 90% is revisited once hand-tapped real notes exist. Slice B's 90% bar (PLAN.md Phase 4) is untouched and goes to the owner at the Phase 3→4 gate.
