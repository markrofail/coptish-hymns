# Pattern Miner Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Tasks run one after another.

**Goal:** Build PLAN.md Phase 3 item 2. The `pattern_miner` node reads a `MinerInput` and returns `Patterns`: the exact and near repeats in the singing, including rising and falling ones. Repeated text lines and the hymn library's known motifs seed the search.

**Done when** (PLAN.md, as written), on synthetic hymns with planted repeats and look-alike distractors: at least 95% of planted patterns are found, and at least 95% of reported patterns are real. Decisions D11 to D14 below define the test hymns, "found" and "real".

**Architecture:**

1. `notes.py` turns the note starts, pitch track and pulse unit into measured notes. Each note gets a held pitch in cents and a length in half notes of its pulse section. Every comparison uses two features per note:
   - the interval into the note, in units of its section's **yardstick** (the median move between adjacent notes);
   - the log2 of the note's length.
2. `similar.py` finds pairs of note ranges that agree note by note, allowing at most one edit (a mismatched note, a split or a merge). It does this with runs along the diagonals of a note-against-note agreement matrix, joined across single edits.
3. `patterns.py` clusters the pairs into patterns and classifies each one: exact, near, rising or falling, by the pitch offset between occurrences in yardsticks. It also merges seeded patterns with audio ones and writes `Patterns`.
4. `seeds.py` turns repeated text lines (`Line.repeat_of`) and the library's motifs (`#n[...]` in the last stored string) into candidate occurrences. Each candidate is checked against the measured notes with a looser edit budget.
5. `planted.py` generates the test hymns: a string with planted repeats and distractors, its text, its library entry, and the answers. `evaluate.py` scores the node on them.

**Tech Stack:** Python 3.12, in 3.11 syntax; numpy 1.26.4; pydantic contracts; pytest. **No new dependency.**

**Spec:**
- PLAN.md Phase 3 item 2 and its Done-when.
- PLAN.md "Testing and metrics": unit, contract and golden tests, plus an evaluation set with exact answers.
- CONTEXT.md:
  - section 4, "Pattern miner: repeated text, such as a refrain or verses sung to one tune, is a strong hint that the melody repeats";
  - the graph, which gives the node the inputs PC, PU, ON, LA, TP and HL, with no step size;
  - section 2: motifs, repeats and shifted motifs;
  - section 6: the CEAP and Leiden prior work on recurring formulas.
- `hymnstring/notation/SPEC.md`: motifs, shifted motifs, repeats and chains.
- Contracts, all unchanged:
  - `MinerInput`: `text`, `pitch_track`, `pulse_unit`, `note_starts`, `syllable_times`, `library`.
  - `Pattern`: `pattern_id`, `kind` (exact, near, rising or falling), `seed` (text, library or audio), `score` and `occurrences` (at least two `TimeSpan`s).
  - `Patterns`: `patterns`.

**Owner rulings:** none are coming (2026-12-14), so every hazzat design call here is ours. Each is written as a decision with its reason (D1 to D14) and repeated in the node's "Known limits".

## Global Constraints

- Work in the worktree `/Users/mark/workplace/coptish/coptish-string-notation/.worktrees/pattern-miner`, on branch `pattern-miner`. Run every command from there with its `.venv`, and never `cd` to the main repo.
- "Hazzat steps and lengths are relative. Never quantise to semitones, absolute pitches or BPM." (CLAUDE.md) Pitch is compared only as differences in yardsticks of the same hymn, and length only as ratios of half notes.
- **No new dependency.** `pyproject.toml` and `requirements.lock` stay unchanged. If one seems necessary, stop and say so.
- **No contract change.** `MinerInput`, `Patterns` and `Pattern` stay as they are (D3 is why none is needed). If one becomes necessary, stop and report: `Patterns` feeds `InterpreterInput`, so the controller checks with the owner first. Only additive fields with defaults would be proposed.
- **Never commit** audio, weights, keys, anything under `work/`, or tasbeha.org text.
- **The node runs on its own:** `python -m hymnstring.nodes.pattern_miner [--in f] [--out f]`, JSON in and JSON out through `hymnstring.harness.cli`. Bad input exits 2 with a `ContractError`.
- **Seeds.** The pattern miner's own ranges:
  - dev seeds 3000–3299: choose settings on 3000–3149 and confirm them on 3150–3299;
  - held-out seeds 3300–3499: run once, on the final code, after the whole-branch review. After that run, only docs change.
  - Never use seeds 0–2199, which other milestones use or have spent.
  - Tests use only seeds from 3000–3149, or hand-built inputs.
- **Tests stay fast.** No audio files, no models, no network. Synthetic hymns go through `hymnstring.synth.true_values`, which writes no WAV. Unit tests use hand-built inputs, and fixtures stay small. No single test takes over 15 s, and all new test files together run in under 60 s. Cache generated cases per test module.
- **Other code unchanged.** The synthesiser, the other nodes and the notation package aren't modified; this plan only calls their public functions. Its only change outside `hymnstring/nodes/pattern_miner/` and its tests is in `tests/test_graph.py` (Task 3).
- **Code style:** Python 3.11 syntax and short docstrings, as in the surrounding code. Use frozen dataclasses and put settings in `config.py`, each with a one-line comment.
- **Running tests:** `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider -W default`, with a path for focused runs.
- **Commits:** small, one task or less. Each message ends with a `Co-Authored-By:` line naming the model that wrote it, such as `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisions (ours, with reasons)

- **D1. Pattern size.** An exact match needs at least 5 notes in each occurrence (`MIN_NOTES = 5`). A match with an edit needs at least 8 (`MIN_NEAR = 8`).
  - Reason: shorter repeats occur by chance. A throwaway spike (not kept) drew 300 random 110-note melodies with Task 5's background weights and the test set's tolerances. 14% held a chance exact 5-note repeat. With one edit allowed, 1.7% held a chance repeat at 8 notes, 14% at 7, and nearly all at 5, about 10 per hymn.
  - Cost: short motifs, like the demo's 3-note ①, are left to the interpreter.
- **D2. An edit** is one mismatched note pair, one split (one note sung as two) or one merge. Audio matches allow 1 edit (`AUDIO_EDITS`), and text- or library-seeded comparisons allow 2 (`SEEDED_EDITS`).
  - Reason: verses sung to one tune differ mostly by a note split or merged for a syllable, or a note held longer. The seeds already say where to look, so they can afford more tolerance.
  - Cost: a longer variation is reported as two shorter patterns.
- **D3. Features.** Comparison uses the interval into each note, divided by the yardstick of the note's pulse section, and the log2 of its length in half notes of that section. The yardstick is the median |move| between adjacent notes, over moves of at least `MOVE_MIN_CENTS`.
  - Reason: `MinerInput` has no `StepSize`, and adding one would change a contract and the graph. The yardstick is a relative scale from the hymn itself, and in hazzat-like melodies, where most moves are one level, it is about one level. Intervals make matching blind to a level shift, so rising and falling copies match.
- **D4. The interval into an occurrence's first note is not compared.** The move into a pattern depends on what came before it.
- **D5. Kind.**
  - Each pair of linked occurrences has an offset: the median pitch difference over its aligned notes, in yardsticks.
  - A pattern is rising when each occurrence, in time order, sits at least `RISE_MIN` above the one before, and falling when each sits that far below. It is same-level when all occurrences lie within `RISE_MIN` of each other.
  - A same-level pattern is near if any link has an edit or the occurrences differ in note count, and exact otherwise.
  - A mixed cluster is split into same-level groups of at least two, and the remaining occurrences are dropped.
  - Rising and falling patterns don't say exact or near, because the contract's `kind` holds one value.
- **D6. Seeds.**
  - **Text.** Lines that share a `repeat_of` root are candidate occurrences, bounded by their syllables' notes.
  - **Library.** Only the last string in `LibraryEntry.strings` is used, and `corrections` are ignored. Each motif use is placed in time by its notes' written offsets within their syllables, scaled into the aligned syllable windows.
  - Both kinds of candidate are kept only if the audio agrees, within `SEEDED_EDITS`.
  - Reason: a library string can be stale, from another cantor or an older version, and a repeated text line can be sung to a different tune.
- **D7. Merge priority: library, then text, then audio.** A later same-level draft that shares an occurrence with a kept one of the same class adds its other occurrences to it, and keeps the earlier draft's seed and name. A rising or falling duplicate is dropped. Reason: the library carries a cantor-approved label, and the text a strong hint.
  - *Amended 2026-12-22 by controller ruling: measured merge loss (ruling-1 subset 1/6 found).* When a same-class rising or falling audio draft overlaps a kept seed (library or text) draft on at least one occurrence, the audio draft's occurrences that touch none of the kept ones are added to it, and the kept draft's seed, name and score stay. This is done only if the combined occurrences, in time order, stay monotonic in level, each step at least `RISE_MIN` in the pattern's direction, using the audio links' offsets: a kept occurrence that an audio occurrence matches takes that one's offset, and one the audio lacks takes its own offset from the seed's links, shifted by the median difference over the shared occurrences. Otherwise, or without offsets to check, D7 stands as written. Effect on seeds 3000–3149 at the starting settings, on the D13-fixed set (Task 7): found 366/379 → 378/379, the ruling-1 subset 7/19 → 19/19, real unchanged at 378/379; realism found 0.580 → 0.599, real 0.951 unchanged. (The figures first recorded here, 352 → 363 of 379, came from the set before its D13 fix and are void.)
- **D8. Score.** For each link, the score is the number of aligned agreeing pairs over the note count of the longer occurrence. A pattern's score is the mean over its links. It ranks patterns and is not a probability; an exact pattern scores 1.0.
- **D9. Short adjacent repeats aren't reported.** This covers a body under 5 notes, such as `(1)x3^`, and a periodic run with a period under 5 notes. A pattern also needs at least one move in each occurrence. Reason: scales and recitation on one note would otherwise all be reported as repeats.
- **D10. Unknown pitch counts as agreeing.** A note with no measured pitch agrees on pitch, but its length is still compared. A match needs at least `MIN_NOTES − 1` aligned intervals that are known on both sides. Reason: one unvoiced note shouldn't break a repeat, and a run of unknown notes isn't evidence of one.
- **D11. Test hymns** come from `planted.py` (Task 5), not `random_hymn`. `random_hymn` is full of chance repeats, so "real" couldn't be defined on it. Each test hymn:
  - plants 2 to 5 patterns of known kind and seed, plus 1 to 5 look-alike distractors;
  - is redrawn until the matcher, run on the written notes at the test set's own fixed tolerances, finds only the planted links.
- **D12. Singing conditions for the gate.**
  - The synthesiser's plain settings, with timing wobble `(0, 0.05, 0.10, 0.15)[seed % 4]` and drift `(0, 10, −10)[(seed // 4) % 3]` cents a minute.
  - The node gets the true pitch track, note starts, syllable times and pulse unit (`true_values`, no audio).
  - The same seeds with `realistic()` are reported beside the gate, with no bar.
  - Reason: PLAN.md sets no realism bar here, and the pulse and step milestones gated plain singing and reported realism separately. Running the audio models would break "tests stay fast"; Slice B runs the miner in the real chain.
  - Cost: onset errors from the real note-onset node aren't in the gate.
- **D13. Each planted pattern stays inside one tempo-and-step section.** The synthesiser lays levels out afresh in each section, so "the same level" has no fixed pitch across a step change. Hymns with two sections still test that yardsticks and units are taken per section.
- **D14. Found and real**, judged on time spans:
  - Two spans match when their intersection over union is at least 0.5.
  - Kinds fall into three classes: same-level (exact or near), rising and falling.
  - A planted pattern with k occurrences is **found** when one reported pattern of the same class matches at least max(2, ⌈2k/3⌉) of them one to one.
  - A reported pattern is **real** when every one of its occurrences matches a different occurrence of one planted pattern of the same class.
  - Exact against near, and the seed, are reported but not gated.

## Review Focus

1. **A hymn too short or with nothing repeated.** No notes, 4 notes, a melody with no repeats, or 12 re-sung notes on one pitch all give `patterns == []` with no crash. Test in Task 3.
2. **A note with no measurable pitch inside a repeat,** such as a gap in the pitch track. The repeat is still found, as exact. Tests in Task 2 (NaN feature) and Task 3 (gap in the track).
3. **A library entry that doesn't fit.** This covers a string whose syllable count differs from the text, a motif with one use, `library=None` and an entry with no strings. All give no library patterns and no error. Test in Task 4.
4. **A repeated text line the notes can't cover:** fewer than 5 notes, or syllables with no note starts. The line is skipped with no error. Test in Task 4.
5. **A long hymn:** 1500 notes run in under 10 s. Tests in Task 2 (`find_matches`) and Task 3 (whole `run`).

---

### Task 1: Measured notes and features

**Files:**
- Create: `hymnstring/nodes/pattern_miner/config.py`, `hymnstring/nodes/pattern_miner/notes.py`
- Test: `tests/test_pattern_miner_notes.py`

**Interfaces:**
- **`config.py`** starting values; Task 7 tunes them within the bounds it gives:
  - `MID = 0.5`: the middle share of a note whose frames give its fallback pitch;
  - `MIN_FRAMES = 2`: the fewest voiced frames in that middle for a fallback pitch;
  - `MOVE_MIN_CENTS = 40.0`: an adjacent interval at least this big is a move, for the yardstick;
  - `MIN_MOVES = 8`: the fewest moves a section needs for its own yardstick;
  - `SLACK_S = 0.5`: how far past the pitch track's end a note may start.
- **Produces:**
  - `MeasuredNote`, a frozen dataclass: `start_s: float`, `end_s: float`, `cents: float | None`, `length: float` (half notes), `syllable: int`, `section: int` (index into `pulse.sections`).
  - `measure(track: PitchTrack, notes: NoteStarts, pulse: PulseUnit) -> tuple[MeasuredNote, ...]`, in time order.
    - **End:** the next note's start, cut at a breath that starts in between. The last note ends at the first unvoiced frame after its start, or at the track's end. An end is always at least one hop after its start.
    - **Pitch:** the value from `hymnstring.nodes.step_size.held.held_pitches`, which is cents above 10 Hz and handles vibrato. Where that is NaN, use the median of voiced frames in the middle `MID` of the note's span, if there are at least `MIN_FRAMES` of them; otherwise `None`.
    - **Section:** the pulse section holding the start, or the nearest one.
    - **Length:** (end − start) / that section's `half_note_s`.
  - `yardsticks(notes: Sequence[MeasuredNote]) -> dict[int, float]`, section index to yardstick in cents.
    - A section's yardstick is the median |Δcents| over adjacent pitched notes in that section, over intervals of at least `MOVE_MIN_CENTS`.
    - A section with fewer than `MIN_MOVES` such moves takes the hymn-wide median.
    - With no moves at all, the yardstick is `MOVE_MIN_CENTS`.
  - `Features`, a frozen dataclass: `d: np.ndarray`, the interval into each note in yardsticks (NaN for the first note, or where either pitch is unknown), and `l: np.ndarray`, log2 of each length.
  - `measured_features(notes: Sequence[MeasuredNote], yard: Mapping[int, float]) -> Features`, where `d[i] = (c[i] − c[i−1]) / yard[notes[i].section]`.
  - `written_features(levels: Sequence[int], lengths: Sequence[float]) -> Features`, where `d` is the level difference (the yardstick is one level) and the first value is NaN.

- [ ] **Step 1: Write the failing tests.** Use hand-built tracks at a hop of 0.01, as `tests/test_step_size_step.py::build` does: steady tones in cents, made into f0 in Hz, with matching `NoteStarts`.
  - `test_ends_follow_next_start_breath_and_last_voiced_frame`. Four notes of 0.6 s, the third followed by a 0.3 s breath:
    - ends are [0.6, 1.2, 1.8, last voiced frame];
    - with a pulse of 0.3 s, lengths are [2, 2, 2, …].
  - `test_pitch_falls_back_to_the_middle_median`:
    - a 0.06 s note, which `held_pitches` gives as NaN, gets the median of its middle frames;
    - a note with no voiced frames gets `None`;
    - a 140-cent, 5.5 Hz vibrato note over 0.8 s is within 10 cents of its centre.
  - `test_length_uses_the_section_of_its_start`: pulse sections with half notes of 0.2 s and 0.4 s give a 0.4 s note a length of 2 in the first and 1 in the second.
  - `test_yardstick_per_section_and_fallbacks`:
    - moves of ±100 c in section 0 and ±200 c in section 1 give 100 and 200;
    - a section with 3 moves takes the hymn-wide median;
    - all re-sung notes give `MOVE_MIN_CENTS`.
  - `test_features`:
    - `d` is NaN for the first note, and for the note after a `None` pitch as well as the `None` note itself;
    - `d[i] * yard` equals the cents difference;
    - `l` is log2 of each length;
    - `written_features([0, 1, 3], [2, 1, 4]).d` is `[nan, 1, 2]`.
- [ ] **Step 2: Run them.** `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pattern_miner_notes.py` fails with an ImportError.
- [ ] **Step 3: Implement** `config.py` and `notes.py`.
- [ ] **Step 4: Run them green, then the whole suite.**
- [ ] **Step 5: Commit:** "Pattern miner: measured notes, yardsticks and the features they are compared by".

---

### Task 2: Matching note ranges

**Files:**
- Create: `hymnstring/nodes/pattern_miner/similar.py`
- Modify: `hymnstring/nodes/pattern_miner/config.py`
- Test: `tests/test_pattern_miner_similar.py`

**Interfaces:**
- **Consumes:** `Features` and `written_features` (Task 1).
- **Settings added to `config.py`:**
  - fixed, never tuned, because the test set (Task 5) depends on them: `MIN_NOTES = 5`, `MIN_NEAR = 8`, `AUDIO_EDITS = 1`, `SEEDED_EDITS = 2`;
  - tuned by Task 7: `PITCH_TOL = 0.4` (yardsticks) and `LENGTH_TOL = 0.45` (log2).
- **Produces:**
  - `Match`, a frozen dataclass:
    - `a: tuple[int, int]` and `b: tuple[int, int]`: note ranges [start, end), with `a[0] < b[0]`;
    - `pairs: tuple[tuple[int, int], ...]`: the aligned agreeing pairs, in order;
    - `edits: int`.
  - `agreement(f: Features, pitch_tol: float, length_tol: float) -> tuple[np.ndarray, np.ndarray]` returns `(strict, length_ok)`, both N×N booleans.
    - `length_ok[i, j]` is `|l[i] − l[j]| ≤ length_tol`.
    - `strict[i, j]` is `length_ok[i, j]` and the pitch rule: `|d[i] − d[j]| ≤ pitch_tol`, or either value is NaN (D10).
  - `find_matches(f, pitch_tol, length_tol, min_notes, min_near, max_edits) -> list[Match]`.
  - `compare_ranges(f, a, b, pitch_tol, length_tol, min_notes, max_edits) -> Match | None`.
  - `occurrences(m: Match) -> tuple[tuple[int, int], ...]`: the copies a match stands for.

**The rules.** The signatures don't determine these, so they are fixed here. Task 5's test set depends on them.

1. **Run:** a maximal stretch of pairs (i+k, j+k) along one diagonal, j > i, where every pair is `strict`.
2. **Start:** a chain's first pair may be one step before its first run, at (i−1, j−1), when that pair is only `length_ok` (D4).
3. **Join:** run R2 continues run R1 when R2's first pair lies at (a+Δa, b+Δb) from R1's last pair (a, b), with (Δa, Δb) in {(2, 2), (3, 2), (2, 3)}. These are one mismatched pair, a merge and a split. Each join is one edit.
4. **Chain:** runs linked by joins, with edits equal to the number of joins.
   - Its occurrences run from the first pair to the last, inclusive.
   - It is kept when its edits are at most `max_edits`, both occurrences have at least `min_notes` notes (with no edit) or `min_near` notes (with an edit), `b[0] − a[0] ≥ min_notes`, at least `min_notes − 1` pairs compare known intervals on both sides, and each occurrence holds an aligned interval with |d| > `pitch_tol`, that is, a move.
5. **`find_matches`** returns every kept chain that isn't contained in another kept chain (both its ranges inside the other's), sorted by `(a, b)`.
6. **`occurrences`:**
   - a match whose ranges don't overlap gives `(a, b)`;
   - an overlapping match is periodic with period δ = b[0] − a[0]. It gives copies [a[0] + kδ, a[0] + (k+1)δ) up to `b[1]`, and the last copy runs to `b[1]`.
7. **`compare_ranges`** takes the best chain inside the two ranges: the most pairs, then the fewest joins, then the earliest.
   - Its edits are the joins, plus max(unaligned notes at the start of a, at the start of b), plus the same at the end.
   - It returns `Match(a, b, pairs, edits)` over the whole ranges when edits ≤ `max_edits`, both ranges have at least `min_notes` notes, and the evidence rule (rule 4) holds. Otherwise it returns `None`.

- [ ] **Step 1: Write the failing tests.** They use `written_features` with `pitch_tol=0.5` and `length_tol=log2(1.5)`; written levels can only be equal or a whole level apart. S is the 6-note segment levels (0, 1, 2, 1, −1, 0) with lengths (2, 1, 1, 2, 1, 4), with fillers between copies. Each test first asserts that its fillers alone give no match.
  - `test_exact_repeat_is_one_match`: `F1 S F2 S F3` gives exactly one `Match`, with `a` and `b` the two copies of S, `edits == 0` and 6 pairs.
  - `test_first_interval_is_not_compared`: S reached once from 2 levels below and once from 1 above is still matched from its first note.
  - `test_shifted_copy_matches`: S, and later S + 1 level, match with 0 edits.
  - `test_one_edit_of_each_kind`. S9 is a 9-note segment, against a copy with:
    - note 4's length doubled;
    - note 4 split into two halves at the same level;
    - notes 4 and 5 merged, where note 5 is a re-sung note;
    - the move into note 4 changed by one level.

    Each gives one match covering both whole copies, with `edits == 1`.
  - `test_an_edit_needs_eight_notes`: S with note 3's length doubled in the copy gives no match.
  - `test_two_edits_break_it`: S9 with notes 2 and 6 doubled, and `max_edits=1`, gives no match covering both.
  - `test_lookalikes_do_not_match`:
    - same lengths with every other move reversed gives none;
    - same moves with every length doubled or halved gives none;
    - the first 4 notes the same and the rest different gives none.
  - `test_periodic_run_tiles_into_copies`: `(S)x3` written out, then rising by one level per copy, gives the three copies from `occurrences`.
  - `test_recitation_is_not_a_pattern` (D9): 12 re-sung notes of length 2 give none.
  - `test_unknown_pitch_agrees_but_needs_evidence` (Review Focus 2, D10):
    - NaN at one inner note of one copy of S still gives the exact match;
    - all-NaN `d` gives none.
  - `test_compare_ranges_counts_unaligned_ends_as_edits`:
    - two copies of S9, one with an extra leading note, give `edits == 1`;
    - a copy with three differences returns `None` with `max_edits=2`.
  - `test_speed` (Review Focus 5): 1500 random written notes, seeded, run `find_matches` in under 5 s.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** `similar.py` with numpy for the matrices and the diagonal runs. Chains are built by walking joins from each run, with at most `max_edits` joins.
- [ ] **Step 4: Run them green, then the whole suite.**
- [ ] **Step 5: Commit:** "Pattern miner: match note ranges along diagonals, joined across one edit".

---

### Task 3: The node, from audio alone

**Files:**
- Create: `hymnstring/nodes/pattern_miner/patterns.py`, `tests/miner_helpers.py`
- Modify:
  - `hymnstring/nodes/pattern_miner/__init__.py`: `run` replaces `not_built`.
  - `hymnstring/nodes/pattern_miner/config.py`.
  - `tests/test_graph.py`: `test_unbuilt_node_stops_after_checking_its_input` now runs `hazzat_interpreter` with `fixtures/contracts/interpreter_input.json`, and still checks the same things.
- Test: `tests/test_pattern_miner_node.py`

**Interfaces:**
- **Consumes:** `measure`, `yardsticks` and `measured_features` (Task 1); `find_matches`, `occurrences` and `Match` (Task 2).
- **Settings added to `config.py`:**
  - `RISE_MIN = 0.6`: the offset in yardsticks between occurrences that counts as a level change;
  - `OCC_IOU = 0.5`: the note-range intersection over union at which two ranges are one occurrence.
- **Produces, in `patterns.py`:**
  - `Draft`, a frozen dataclass:
    - `seed: Literal["text", "library", "audio"]`;
    - `kind: Literal["exact", "near", "rising", "falling"]`;
    - `occurrences: tuple[tuple[int, int], ...]`: note ranges in time order;
    - `score: float`;
    - `name: str | None`: `"text-<line>"` or `"library-<label>"`; `None` for audio.
  - `link_offset(m: Match, notes: Sequence[MeasuredNote], yard: Mapping[int, float]) -> float | None`: the median of (c_b − c_a) / yard over `m.pairs` where both pitches are known. A periodic match is first cut into links between consecutive copies, each a `Match` of the pairs whose first note lies in the earlier copy.
  - `classify(ranges: list[tuple[int, int]], links: list[tuple[int, int, Match]], notes, yard, seed, name) -> list[Draft]`: D5 and D8. Offsets come from a breadth-first walk of the links from the earliest range.
  - `audio_drafts(matches: list[Match], notes, yard) -> list[Draft]`:
    1. Every range from `occurrences` becomes a node.
    2. Ranges with IoU ≥ `OCC_IOU` join one node, represented by its longest member (on a tie, the earliest).
    3. Nodes are linked by the matches, and each connected group goes through `classify`.
  - `to_patterns(drafts: list[Draft], notes) -> Patterns`:
    - each range becomes `TimeSpan(notes[start].start_s, notes[end − 1].end_s)`;
    - patterns are sorted by first start;
    - audio drafts are named `audio-1`, `audio-2`, … in that order.
- **Produces, in `__init__.py`:**
  - `run(given: MinerInput) -> Patterns` and `NODE = Node("pattern_miner", MinerInput, Patterns, run)`.
  - These raise `ContractError`, with these messages:
    - `"pattern_miner: {a} syllable times for {b} syllables in the text"`;
    - `"pattern_miner: a note at {t:.2f} s names syllable {k}, but the text has {n}"`;
    - `"pattern_miner: the pitch track covers {a:.2f} s but a note starts at {b:.2f} s"`, when a note starts more than `SLACK_S` after the track's end.
  - With no notes it returns no patterns.
- **Produces, in `tests/miner_helpers.py`:** `sung(phrases: list[str], sections=((0, 0.3, 150.0),), repeats: dict[int, int] | None = None, library: list[str] | None = None) -> MinerInput`.
  - It writes the phrases as `p{n} ltr: …` and makes settings with `seed=0` and `hop_s=0.01`; each section is `(first_phrase, half_note_s, step_cents)`.
  - It takes `true_values`, and builds the text with `hymnstring.nodes.pulse_unit.evaluate.synthetic_text`. `repeats` sets `repeat_of` by line, and `library` makes a `LibraryEntry` whose one string is those phrases.
  - `written(string: HymnString) -> tuple[list[int], list[float]]` gives the hymn-level levels and lengths of every note, through `walk_chains`. It asserts that the hymn is one chain.

- [ ] **Step 1: Write the failing tests.** Each test string is first checked with `find_matches(written_features(*written(...)), 0.5, log2(1.5), 5, 8, 1)`, which must give exactly the planted links, so the data has no chance repeats.
  - `test_exact_repeat_found`: S at one level in phrases 1 and 3, with fillers, gives one pattern:
    - kind `exact`, seed `audio`, id `audio-1`, score 1.0;
    - two occurrences, each within 0.02 s of S's true span.
  - `test_near_repeat_found`: the second copy of S9 with one note split gives kind `near`.
  - `test_rising_repeat_found`: `(S)x3^` gives kind `rising` with three occurrences.
  - `test_falling_shifted_copy_found`: S, then later S one level lower, gives kind `falling`.
  - `test_lookalikes_give_nothing`: a source segment with a contour look-alike, a rhythm look-alike and a prefix look-alike gives `patterns == []`.
  - `test_two_sections_normalise_tempo_and_step`:
    - Input: two copies of S in different sections, at (0.25 s, 120 c) and (0.4 s, 200 c).
    - Expect: one pattern with two occurrences.
    - Don't assert the kind, and say why in the docstring: D13, levels have no fixed pitch across a step change.
  - `test_unvoiced_note_inside_a_repeat` (Review Focus 2): set one inner note of a copy of S to `None` f0 across its span; the pattern is still `exact`.
  - `test_nothing_to_find` (Review Focus 1): no notes, 4 notes, 12 re-sung notes, and a hymn of fillers alone all give `patterns == []`.
  - `test_contract_errors`: each of the three `ContractError` cases, and through the CLI each exits 2 with its message on stderr.
  - `test_cli_runs_the_fixture`: `python -m hymnstring.nodes.pattern_miner --in fixtures/contracts/miner_input.json` exits 0, and its stdout validates as `Patterns`.
  - `test_long_hymn_speed` (Review Focus 5): a random 1500-note hymn, built by hand-made `NoteStarts` and track as in Task 1, runs `run` in under 10 s.
  - In `tests/test_graph.py`: the unbuilt-node test now uses `hazzat_interpreter`.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** `patterns.py`, `run` and the helpers.
- [ ] **Step 4: Run them green, then the whole suite.**
- [ ] **Step 5: Commit:** "Pattern miner: the node finds exact, near, rising and falling repeats from the notes".

---

### Task 4: Text and library seeds

**Files:**
- Create: `hymnstring/nodes/pattern_miner/seeds.py`
- Modify:
  - `hymnstring/nodes/pattern_miner/patterns.py` (`merge`);
  - `hymnstring/nodes/pattern_miner/__init__.py` (seeds in `run`, plus the module docstring with "Known limits");
  - `hymnstring/nodes/pattern_miner/config.py`.
- Test: `tests/test_pattern_miner_seeds.py`

**Interfaces:**
- **Consumes:** `compare_ranges` (Task 2); `classify`, `Draft` and `to_patterns` (Task 3); `sung` (Task 3 helpers).
- **Setting added to `config.py`:** `EDGE_HALF_NOTES = 0.25`, how far into a library span, in half notes, a note may start early or late.
- **Produces, in `seeds.py`:**
  - `line_ranges(text: PreparedText, notes: Sequence[MeasuredNote]) -> list[tuple[int, int] | None]`: per line, the notes whose `syllable` lies in its syllable range, or `None` when there are none.
  - `text_drafts(text, notes, f, yard) -> list[Draft]`.
    - Lines are grouped by root: `repeat_of`, or the line itself.
    - Within a group, each line, in order, links to the first earlier anchor it matches with `compare_ranges(..., max_edits=SEEDED_EDITS)`. A line that matches no anchor becomes an anchor itself.
    - Each anchor with at least one linked line goes through `classify` with seed `text`, named `text-<anchor line index>`.
    - Lines whose range is `None` or shorter than `MIN_NOTES` are skipped (Review Focus 4).
  - `motif_spans(string: HymnString, text: PreparedText, times: SyllableTimes) -> dict[int, list[tuple[float, float]]]`: label to the time spans of its uses, in order.
    - Walk `walk_chains(parse_hymn(string.text))`. A note with a `Syllable` lyric starts the next syllable.
    - A syllable's written extent runs from its first note to the end of its last note.
    - An event's time is the syllable window's start, plus its written offset over that extent, times the window's length.
    - It returns `{}` when the string's syllable count differs from `len(text.syllables)`.
  - `library_drafts(library: LibraryEntry | None, text, times, notes, f, yard, pulse: PulseUnit) -> list[Draft]`.
    - Use the last string only (D6).
    - A use's note range is the notes starting within its span, widened by `EDGE_HALF_NOTES` half notes at each end.
    - The first use is the anchor; each other use is kept when `compare_ranges(..., SEEDED_EDITS)` matches it.
    - Each label with at least two kept uses goes through `classify` with seed `library`, named `library-<label>`.
- **Produces, in `patterns.py`:** `merge(drafts: list[Draft]) -> list[Draft]`, which applies D7 to drafts given in the order library, text, audio.
- **`run`** becomes: library drafts, then text drafts, then audio drafts, then `merge`, then `to_patterns`.

- [ ] **Step 1: Write the failing tests:**
  - `test_repeated_line_is_a_text_pattern`:
    - Input: phrases 1 and 3 with the same syllables and melody, phrase 3 with `repeat_of=0`.
    - Expect: pattern `text-0`, seed `text`, kind `exact`, whose occurrences span each whole line, from its first note's start to its last note's end.
  - `test_text_allows_two_edits`:
    - Input: a 10-note line repeated with 2 edits.
    - Expect: with `repeats`, a `text` pattern covering both whole lines. Without `repeats`, no pattern covers both whole lines.
  - `test_same_text_other_tune_is_not_a_pattern`: a repeated line sung to an unrelated melody gives no pattern touching both lines.
  - `test_short_or_empty_lines_are_skipped` (Review Focus 4).
  - `test_motif_spans_follow_syllable_windows`. In a two-phrase string, `#1[...]` covers the last 2 of a syllable's 4 notes, with lengths 1, 1, 1, 1, and the syllable's window is stretched to twice its written time. The span is the window's second half.
  - `test_library_motif_found`: the library string marks S's two uses as `#1[...]`, giving `library-1`, seed `library`, kind `exact`.
  - `test_library_shifted_motif_is_rising`: `#1[...]` then `#1+1[...]`, sung one level higher, gives `rising`.
  - `test_stale_library_motif_is_dropped`: the library marks `#2` on two uses, but the recording sings the second as a contour look-alike. No `library-2`.
  - `test_library_that_does_not_fit` (Review Focus 3): a string with one more syllable, a single-use motif, `library=None`, and an entry with no strings all give no library patterns and no error.
  - `test_merge_adds_audio_occurrences_to_the_library_pattern`: S sung three times, with the library marking only the first two, gives one pattern `library-1` with three occurrences and no `audio-*` pattern.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** `seeds.py`, `merge`, and the new `run`.
  - Write the module docstring as `step_size/__init__.py` does: what the node does, then "Known limits".
  - Known limits:
    - D1 (sizes) and D9 (short repeats);
    - D2 (one edit);
    - D13 (kind across sections);
    - mixed clusters dropped (D5);
    - library: last string, no corrections, mapped by syllable fraction (D6);
    - drift of more than `RISE_MIN` yardsticks between occurrences reads as a level change;
    - the gate uses true inputs, with no onset errors (D12).
- [ ] **Step 4: Run them green, then the whole suite.**
- [ ] **Step 5: Commit:** "Pattern miner: repeated text lines and library motifs seed the search; merge by seed".

---

### Task 5: The planted test set

**Files:**
- Create: `hymnstring/nodes/pattern_miner/planted.py`
- Test: `tests/test_pattern_miner_planted.py`

**Interfaces:**
- **Consumes:** `written_features`, `find_matches`, `compare_ranges` and `occurrences` (Tasks 1–2); `true_values`, `build_score` and `parse_hymn`.
- **Constants**, which belong to the test set and not to the miner's config:
  - `GEN_PITCH_TOL = 0.5`;
  - `GEN_LENGTH_TOL = log2(1.5)`;
  - `GEN_MIN_NOTES = 5`, `GEN_MIN_NEAR = 8`, `GEN_AUDIO_EDITS = 1`, `GEN_SEEDED_EDITS = 2`;
  - `MAX_ATTEMPTS = 200`.
- **Produces:**
  - `PlantedPattern`, a frozen dataclass:
    - `seed: Literal["text", "library", "audio"]`;
    - `kind: Literal["exact", "near", "rising", "falling"]`;
    - `occurrences: tuple[tuple[int, int], ...]`: written note ranges, in time order.
  - `Distractor`, a frozen dataclass:
    - `what: Literal["contour", "rhythm", "prefix", "text", "library"]`;
    - `source: tuple[int, int]` and `copy: tuple[int, int]`.
  - `MinerCase`, a frozen dataclass:
    - `string: HymnString` and `settings: SynthSettings`;
    - `text: PreparedText` and `library: LibraryEntry | None`;
    - `planted: tuple[PlantedPattern, ...]` and `distractors: tuple[Distractor, ...]`;
    - `levels: tuple[int, ...]` and `lengths: tuple[int, ...]`: each written note's hymn level and length.
  - `check(case: MinerCase) -> list[str]`: the problems "The check" below finds, empty when the case is clean.
  - `planted_case(seed: int) -> MinerCase`. It raises `ValueError` for `seed < 3000`, with the message "seeds below 3000 belong to other milestones". Attempt `n` draws from `random.Random(f"pattern-miner:{seed}:{n}")`, and after `MAX_ATTEMPTS` failed attempts it raises `RuntimeError`.
  - `miner_input(case: MinerCase, realism: bool = False) -> tuple[MinerInput, tuple[tuple[float, float], ...]]`.
    - It returns the node's input, from `true_values` of the string under the settings, passed through `realistic(settings, seed)` when `realism` is set.
    - It also returns the exact (start, end) of every written note as sung, from `build_score(...).notes`.

**Generation rules** (D11–D13). Draws are uniform unless weights are given.

- **Settings:**
  - 1 or 2 sections; a second section starts at a phrase between 4 and n − 4;
  - per section, `half_note_s` U(0.15, 0.5) and `step_cents` U(80, 240);
  - `base_hz` U(100, 180), `vibrato_rate_hz` U(4.5, 6.5) and `vibrato_width_cents` U(60, 140);
  - `hop_s` from {0.005, 0.01, 0.02} and `slope_s` from {0.04, 0.08, 0.12};
  - wobble and drift as in D12.
- **Hymn:**
  - n = max(a draw from 8–14, hosts + 2) phrases, where hosts is the number of phrases that hold a planted occurrence or a distractor;
  - one text line per phrase, and every phrase after the first has a join, so the hymn is one chain;
  - levels stay within −5..5;
  - background moves have weights −2:1, −1:3, 0:2, +1:3, +2:1, and lengths have weights 1:3, 2:4, 3:1, 4:2;
  - vibrato p 0.15;
  - each note starts a syllable with p 0.5, and a phrase's first note always does;
  - a pause `.2` ends a phrase with p 0.4.
  - Syllables are Coptic consonant-plus-vowel pairs. Line texts are all distinct, except for planted text patterns and text distractors.
- **Planted patterns:**
  - **Audio, same level:** 1–2 patterns, each exact (m 6–9 notes) or near (m 9–10) with p 0.5. A near pattern has one stretch (×2 or ×½), split or merge, on one occurrence other than the first, at an inner note at least 2 notes from either end. k = 2 (p 0.7) or 3.
  - **Audio, rising or falling:** p 0.6, exact. m 6–9, k 2–3, and a shift per occurrence of ±1 (p 0.8) or ±2. With p 0.5 the copies are adjacent in one phrase.
  - **Text:** p 0.5. k = 2–3 whole phrases with the same syllables, exact (p 0.6) or near: one stretch, split, or merge whose second note starts no syllable.
  - **Library:** p 0.5, label 1, k = 2. Exact (p 0.5, m 6–9), near (p 0.2, m 9–10), or shifted ±1, which is rising or falling (p 0.3).
  - Every occurrence lies inside one phrase and never spans a pause. All of a pattern's occurrences lie in one section (D13).
- **Distractors**, each a copy of the first occurrence of a planted audio or library pattern:
  - 1–3 look-alikes:
    - `contour`: lengths kept, moves redrawn;
    - `rhythm`: moves kept, every length changed by a ratio of at least 2;
    - `prefix`: the first 4 notes kept, the rest redrawn.
  - `text`, p 0.3: a later phrase repeats an earlier line's syllables to a freshly drawn melody.
  - `library`, p 0.3 when there is a library pattern, label 2. The source is the first occurrence of a planted audio same-level pattern, and the copy is a contour look-alike that starts on its source's level. The library string marks both with `#2`.
  - A distractor that fails the check is redrawn, up to 20 times, before the whole hymn is redrawn.
- **The library string** is the sung string with three changes:
  - `#1[...]` brackets on the library pattern's occurrences: plain, or `#1+s` for each shifted one;
  - `#2[...]` on the stale pair;
  - each near-edited or stale occurrence written as its source's shape, with its own lyrics and levels re-joined around it.

  It must validate as a `HymnString`.
- **The check.** A failure redraws the hymn.
  - `find_matches(written_features(levels, lengths), GEN_PITCH_TOL, GEN_LENGTH_TOL, GEN_MIN_NOTES, GEN_MIN_NEAR, GEN_AUDIO_EDITS)` must give only explained matches. A match is explained when every range of its `occurrences`, trimmed by up to one note at each end, lies inside the occurrences of one planted pattern.
  - Each planted pattern's consecutive occurrences must be linked by some match. Those links have 0 edits, except links touching a near occurrence, which have 1.
  - For `text` and `library` distractors, `compare_ranges(source, copy, max_edits=GEN_SEEDED_EDITS + 1)` must be `None`.

- [ ] **Step 1: Write the failing tests.** They use seeds 3000–3039 only.
  - `test_same_seed_same_case`.
  - `test_low_seeds_are_refused`: `planted_case(2199)` raises `ValueError`.
  - `test_cases_are_valid_and_singable` (3000–3004):
    - the string and library string validate as `HymnString`;
    - `text` covers every syllable;
    - `miner_input` runs, and its note times count `len(levels)`.
  - `test_check_holds` (3000–3039): `check(case) == []`, and every planted pattern has k occurrences of the stated size.
  - `test_check_catches_a_chance_repeat`: copying a 6-note background stretch of a clean case over another background stretch makes `check` report an unexplained match.
  - `test_the_mix` (3000–3039):
    - every seed and every kind appears at least 5 times;
    - every distractor type appears at least 3 times;
    - at least 10 cases have two sections.
  - `test_miner_stays_inside_the_test_set`:
    - `config.MIN_NOTES == GEN_MIN_NOTES`, and the same for `MIN_NEAR`, `AUDIO_EDITS` and `SEEDED_EDITS`;
    - `config.PITCH_TOL <= GEN_PITCH_TOL` and `config.LENGTH_TOL <= GEN_LENGTH_TOL`, so the miner never looks for a match the test set didn't rule out.
  - `test_fingerprint`: the SHA-256 of the strings, plus the `repr` of `planted`, for seeds 3000–3004. Record the digest once the other tests pass. Later tasks must not change it; a change needs the controller's approval, because it changes the test set.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** `planted.py`. It writes canonical notation (the writer's forms: `^`, `v2`, `~2`, `.2`, `ⲡⲁ:2`, `=` for a zero join), and `HymnString` validates it.
- [ ] **Step 4: Run them green, then the whole suite.** Report the mean attempts per case over 3000–3039.
- [ ] **Step 5: Commit:** "Pattern miner: a planted test set of repeats and look-alikes, checked free of chance repeats".

---

### Task 6: Scoring and the evaluation command

**Files:**
- Create: `hymnstring/nodes/pattern_miner/evaluate.py`
- Test: `tests/test_pattern_miner_evaluate.py`

**Interfaces:**
- **Consumes:** `planted_case` and `miner_input` (Task 5); `run` (Task 4).
- **Produces:**
  - `CLASS = {"exact": "same", "near": "same", "rising": "rising", "falling": "falling"}`.
  - `spans_match(a: tuple[float, float], b: tuple[float, float]) -> bool`: intersection over union ≥ 0.5.
  - `Judged`, a frozen dataclass: `found: tuple[bool, ...]` (per planted pattern) and `real: tuple[bool, ...]` (per reported pattern).
  - `judge(planted: Sequence[tuple[str, tuple[tuple[float, float], ...]]], reported: Patterns) -> Judged`: D14, where `planted` holds (kind, spans). Occurrences are matched one to one, greedily, highest IoU first.
  - `Heard`, a frozen dataclass:
    - `case: MinerCase` and `reported: Patterns`;
    - `planted_spans: tuple[tuple[tuple[float, float], ...], ...]`;
    - `distractor_spans: tuple[tuple[float, float], ...]`.
  - `hear(seed: int, realism: bool = False) -> Heard`.
  - `main(argv: list[str] | None = None) -> int`.
- **The command:** `python -m hymnstring.nodes.pattern_miner.evaluate --first-seed S --count N [--realism] [--held-out]`. It prints:
  - `seeds S to E (H hymns, P planted, R reported)`;
  - `found: x/P = 0.xxx`, then indented lines by seed (text, library, audio) and by kind;
  - `real: y/R = 0.xxx`, then an indented line by reported seed (a share of 1.000 when nothing is reported);
  - `kind right among found: a/b`;
  - `distractors reported: d`, the reported patterns with an occurrence that matches a distractor's copy;
  - `misses (hymn seed:kind:pattern seed): …`, then `false (hymn seed:pattern_id): …`.
- **The last line** is either:
  - `planted found >= 0.95 and reported real >= 0.95: F R PASS|FAIL`, exiting 0 on PASS and 1 on FAIL; or
  - with `--realism`, `realism (no bar): found F, real R`, exiting 0.
- **Guards:** each is checked before any seed runs, and exits 2 with no traceback.
  - Any seed below 3000: "seeds below 3000 belong to other milestones; the pattern miner's are 3000–3499".
  - Any seed in 3300–3499 without `--held-out`: "seeds 3300–3499 are held out: pass --held-out, once, on the final code".
  - `--count` below 1.

- [ ] **Step 1: Write the failing tests:**
  - `test_judge_found_needs_two_thirds_and_the_class`:
    - k = 3, with 2 matched: found;
    - k = 3, with 1 matched: not found;
    - k = 2, with 2 matched: found;
    - a `rising` report against a planted `exact` one: not found.
  - `test_judge_real_needs_every_occurrence`:
    - a report of 2 planted occurrences and 1 stray span: not real;
    - a report of 2 planted occurrences: real.
  - `test_judge_is_one_to_one`: two reported spans can't both claim one planted span.
  - `test_spans_match_at_half`: an IoU of 0.5 matches and 0.49 doesn't.
  - `test_hear_runs_a_dev_seed`: `hear(3000)` returns planted spans that align with `case.planted`.
  - `test_cli_prints_and_exits_by_result`:
    - `main(["--first-seed", "3000", "--count", "3"])`: the first line starts `seeds 3000 to 3002 (3 hymns`;
    - the last line matches the format above, and the exit code matches PASS or FAIL;
    - `--realism` ends with the realism line and exits 0.
  - `test_cli_guards` (each through `main`, checking the exit code and stderr):
    - `--first-seed 2100`;
    - `--first-seed 3290 --count 20`, with no `--held-out`;
    - `--count 0`.
- [ ] **Step 2: Run them.** They fail.
- [ ] **Step 3: Implement** `evaluate.py`.
- [ ] **Step 4: Run them green, then the whole suite.**
- [ ] **Step 5: Commit:** "Pattern miner: score found and real patterns on the planted test set".

---

### Task 7: Tune on the choose seeds, confirm, and record

**Files:**
- Modify:
  - `hymnstring/nodes/pattern_miner/config.py`: values, with their choose figures in comments, as `step_size/config.py` has;
  - `hymnstring/nodes/pattern_miner/__init__.py`: "Known limits" with the figures.
- Test: `tests/test_pattern_miner_evaluate.py` (`test_choose_seeds_pass`).

- [ ] **Step 1: Baseline.** Run `.venv/bin/python -m hymnstring.nodes.pattern_miner.evaluate --first-seed 3000 --count 150`, then the same with `--realism`. Keep both outputs for the report.
- [ ] **Step 2: Tune on seeds 3000–3149 only**, with throwaway scripts in the session scratchpad.
  - Settings and bounds:

    | Setting | Bounds |
    |---|---|
    | `PITCH_TOL` | 0.2 to 0.5 |
    | `LENGTH_TOL` | 0.2 to log2(1.5) |
    | `RISE_MIN` | 0.4 to 0.8 |
    | `MID` | 0.3 to 0.8 |
    | `MIN_FRAMES` | 1 to 5 |
    | `MOVE_MIN_CENTS` | 25 to 60 |
    | `EDGE_HALF_NOTES` | 0.1 to 0.5 |

  - The fixed settings (`MIN_NOTES`, `MIN_NEAR`, `AUDIO_EDITS`, `SEEDED_EDITS`) and `planted.py` don't change.
  - **Choose target:** found and real both at least 0.97, a margin over the 0.95 bar. Maximise the smaller of the two.
  - Write each chosen value into `config.py` with a one-line comment giving its choose figures, and those of its nearest alternatives.
  - If a miss turns out to be a test-set bug, stop and report: changing `planted.py` changes the fingerprint, and the controller decides.
- [ ] **Step 3: Confirm once** on seeds 3150–3299, with `--first-seed 3150 --count 150` and then `--realism`.
  - If found or real falls below 0.95, report DONE_WITH_CONCERNS with both outputs.
  - Don't re-tune against the confirm seeds.
- [ ] **Step 4: Add `test_choose_seeds_pass`.** Seeds 3000–3019, plain, pooled, must give found ≥ 0.95 and real ≥ 0.95. It must run in under 15 s.
- [ ] **Step 5: Update "Known limits"** with the choose and confirm figures, plain and realism, including kind accuracy and distractors reported.
- [ ] **Step 6: Run the whole suite and commit:** "Pattern miner: tune on seeds 3000–3149, confirm on 3150–3299".

---

## After the tasks (controller)

1. Run the whole-branch review.
2. **Held-out, once, on the reviewed code:**
   1. `.venv/bin/python -m hymnstring.nodes.pattern_miner.evaluate --first-seed 3300 --count 200 --held-out`.
   2. The same with `--realism`, as a figure only.
   3. Record both outputs in "Known limits", as a docs-only commit. After this, only docs change.
3. Report against the Done-when with the held-out numbers. Name decisions D1–D14 for the owner to check, and note that no contract, dependency or licence changed.

---

## Results

- **Dev, choose seeds 3000–3149** (Task 7, after Fix A): plain, at the final `LENGTH_TOL` 0.45, found and real both 0.997 (378/379). With `LENGTH_TOL` 0.41 they were 379/379. Realism (no bar) at 0.45: found 0.599, real 0.951.
- **Dev, confirm seeds 3150–3299**, run once at 0.41 (since rejected): plain found 378/379 = 0.997, real 378/378 = 1.000; realism found 0.499, real 0.898.
- **Held-out seeds 3300–3499**, once, at `829cc80`, plain (the gate): PASS. Found 493/495 = 0.996, real 493/497 = 0.992, distractors reported 0. By source: audio 340/340, library 99/101, text 54/54. By kind: exact 161/161, falling 65/65, near 201/201, rising 66/68. Library marking fewer copies of a k≥4 rising or falling run: 33/35. Misses: rising library patterns in hymns 3449 and 3481 (not diagnosed). Realism (no bar): found 0.580, real 0.922, D7 subset 26/35. Background chance: 0.173 per 100 notes (15.5% of hymns) at the test set's tolerances, 0.041 (4.5%) at the miner's.
- **D7 amendment's effect:** on the Fix A set, found 366 to 378 of 379, and the ruling-1 subset 7/19 to 19/19. (Before Fix A: 352 to 363, subset 5/19 to 16/19, real unchanged 0.958.)
- **Fix A:** the test set's `_settings` drew its own section boundary while `_assign` kept patterns on a different split, so 47/379 planted patterns crossed a synthesised section. Fix A passes the split to `_settings` and keeps the old RNG draw. Hymns are unchanged (150/150); only boundaries and verse indexes moved. A D13 test covers seeds 3000–3149, the fingerprint was re-pinned, and dev figures from before the fix are void.
- **`LENGTH_TOL`:** 0.45 is kept. 0.41 was tried because it joins seed 3077's 4 sung as 3 + 1 (plain 1.000), but it cut realism (found 0.599 to 0.551, real 0.951 to 0.930). Controller ruling: back to 0.45; 0.41 recorded as tried and rejected.
- **Caveat:** the confirm half (3150–3299) informed the return to 0.45, since its one miss (3219) lies inside 0.45. Held-out 3300–3499 is therefore the one clean test of the final settings.

