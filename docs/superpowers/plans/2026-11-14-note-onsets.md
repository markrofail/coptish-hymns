# Note Onsets Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build PLAN.md Phase 2 item 4. The `note_onsets` node reads the `Voice`, the `PitchTrack` and the `SyllableTimes`. It gives every note's start and every breath:
- each syllable's first note;
- inside the syllable, new notes from pitch changes;
- inside the syllable, re-sung notes on the same pitch.

First, the lyric aligner stops losing a held final vowel to `catch_all`.

**Done when** (PLAN.md), on synthetic audio with planted same-pitch repeats and breaths: F1 is at least 0.9 within 50 ms.

How that is measured (these are my calls, and they are listed again under "Calls to check"):
- **Seeds.** Held-out seeds 1000–1199 of `random_hymn`, sung under the pitch evaluation's `conditions(seed)`:
  - 16 or 44.1 kHz;
  - noise of none, 20, 10 or 0 dB;
  - echo on half the seeds.
- **Pitch track.** The node gets RMVPE's pitch track, from the `pitch_contour` node run on the audio.
- **Syllable times.** The node gets the synthesiser's true syllable times, because the aligner can't align a sung vowel tone to text. PLAN.md's Slice B does the same.
- **What the F1 counts.** It counts the notes inside syllables, whose causes are `pitch_change` and `resung`. Each syllable's first note is left out, because the true syllable times hand it over. The F1 over all notes and the breath F1 are reported beside it.
- **Matching.** One-to-one, within ±50 ms, pooled over all hymns.

PLAN.md also asks for 30 s of real notes tapped by hand. The owner taps them on the tap page, and the score is reported with no pass bar, since PLAN.md sets none.

**Architecture:**
- **Aligner fix.** `lyric_aligner/align.py` gains `hold_last`. The last syllable keeps the frames after it while the audio stays within 20 dB of the syllable's loud part, for at most 8 s. The closing `catch_all` span shrinks to match.
- **Features.** `note_onsets/features.py` gives, on the pitch track's frames:
  - the pitch in cents;
  - a steady pitch with the vibrato averaged out;
  - a loudness in dB, limited to the voice's band.
- **Detector.** `note_onsets/detect.py` finds:
  - breaths, which are both unvoiced and quiet;
  - pitch changes: a new held level, timed where the pitch arrives at it;
  - re-sung notes: a loudness dip with the same pitch on either side;
  - the note after each breath.

  It then puts a note at each syllable start and keeps the others inside syllable windows.
- **Node.** `note_onsets/__init__.py` loads the voice and runs the detector.
- **Scoring.** `note_onsets/evaluate.py` holds:
  - the matching and F1 (Task 2);
  - the synthetic Done-when (Task 4);
  - the score against the owner's taps (Task 5).

**Tech Stack:** Python 3.12, written in 3.11 syntax, with numpy 1.26.4 and onnxruntime 1.23.2 (used only through the pitch node), and ffmpeg 7.1.1. **No new dependency.**

**Spec:**
- **PLAN.md.**
  - Phase 2 item 4.
  - Phase 2's opening: "each is tested first on synthetic audio, then on one hand-labelled real excerpt".
- **CONTEXT.md.**
  - Section 2: "A bead at the start of each note, including a re-sung note on the same level". A pause is "a dotted, silent stretch, with a breath mark above it".
  - Section 4: note onsets "works inside each syllable window" and "must not use the pulse unit". The step size also runs after onsets (the graph's ON → ST edge), so it can't be used either.
- **Contracts, unchanged.**
  - `OnsetsInput`: `voice`, `pitch_track`, `syllable_times`.
  - `NoteStarts`: `notes`, `breaths`.
  - `NoteStart`: `start_s`, `syllable_index`, `confidence`, and `cause`, which is `syllable_start`, `pitch_change` or `resung`.
  - The `NoteStarts` validator wants notes strictly in time order, never going back to an earlier syllable.
- **The synthesiser's conventions, which set the targets.** The owner hasn't confirmed them yet. They are in `GroundTruth`'s docstring and `hymnstring/synth/voice.py`:
  - A note reached by a slide starts where the slide arrives. Its pitch starts moving up to `slope_s` earlier, which is 0.04–0.12 s in random hymns.
  - Some notes dip in loudness: a note sung again on the same level, and a syllable's first note inside a run of notes. The dip is a raised-cosine notch that reaches 0.1 of full loudness (−20 dB) at the note's start, at most 15 ms either side.
  - A rest is exact silence with 10 ms ramps, and it is the breath.
- **The aligner fix** settles the aligner's open question (a). It was my proposal in the status report of 2026-11-13, which the owner asked me to plan.

**Checked in a spike on this Mac (2026-11-14).** The scripts are in the session scratchpad, under `onset-spike/`.
- **The truth on dev seeds 0–199:**
  - 6543 notes: 2103 syllable starts, 2607 pitch changes and 1833 re-sung notes;
  - 2432 notes are reached by a slide;
  - 388 rests, median 0.56 s, shortest 0.154 s;
  - 1.6% of notes start within 50 ms of the note before, and 11.3% within 100 ms.
- **A rough detector of the shape below,** on seeds 0–47 with RMVPE tracks:
  - F1 0.925 inside syllables (precision 0.943, recall 0.908), and breath F1 0.888;
  - the weakest conditions are echo (0.886) and 0 dB noise (0.891);
  - re-sung notes under echo are the hardest, because the echo fills the 30 ms dip and leaves about 5 dB of it.
- **Timing.** Slide arrivals are found a median of 12 ms early (31 ms early at the 10th percentile). Abrupt changes are found 7 ms late, and dips within ±5 ms.
- **What failed:**
  - A 10 ms loudness window: pitch ripple makes false dips, and precision falls to 0.49.
  - A loudness over all frequencies: 0 dB noise drowns the dips, and F1 falls to 0.68 there.
  - Calling any unvoiced stretch a breath: on the real doxology it marks consonants, giving 49 breaths in 94 s. When a breath must also be quiet, there are 11.
- **The real doxology** (no taps, so only a sanity check): 1.2 notes per second inside syllables, and 79 of 158 syllables have no note after their first.
- **After the last syllable,** "vol", which the aligner places at 98.30–99.36 s:
  - the audio stays within 20 dB of the syllable's loud part until about 99.6 s;
  - then there are 2.5 s of silence;
  - then more singing that isn't in the text.

## Global Constraints

- Work on branch `note-onsets`; never touch `main`.
- **No new dependency.** No scipy, librosa, madmom or torch. `pyproject.toml` and `requirements.lock` stay as they are.
- **No change to any contract.**
- **Never use the pulse unit, the step size or anything else derived from tempo** in a threshold. Both run after onsets.
- **Hazzat steps and lengths are relative.** Pitches are compared only as differences in cents; never round them to semitones or to a scale.
- **Held-out seeds.**
  - Tune only on seeds 0–199.
  - Seeds 1000–1199 are held out. Never synthesise them, look at them or tune on them, except in the final evaluation and the in-suite check on 1000–1023.
- **Never commit audio, weights, taps or tasbeha.org text.** Tests write audio into `tmp_path`.
- **Tests never use the network.** Tests that need RMVPE take the `rmvpe_weights` fixture.
- **Code style.** Keep to Python 3.11 syntax and match the surrounding code: short docstrings, frozen dataclasses, settings in `config.py`, and `ContractError` for bad input, which exits 2.
- **Running tests.** Use `rtk proxy .venv/bin/python -m pytest -q -p no:cacheprovider`. For exact counts, add `--junitxml=…` and read the XML.
- End every commit message with exactly these two lines:
  - `Co-Authored-By: <the model that wrote the commit> <noreply@anthropic.com>`
  - `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`

## Review Focus

1. **Unvoiced consonants aren't breaths.** A loud, unvoiced stretch between two sung notes, such as an s or sh, gives no breath and no note. Synthetic audio has no consonants, so only Task 3's test guards this.
2. **Audio outside the text.**
   - Nothing is reported in `catch_all` or before the first syllable.
   - No breath is reported outside the text.
   - Syllable windows may tile, as the aligner's do, or leave gaps, as the synthesiser's do. Tested in Task 3.
3. **Vibrato and slow glides aren't new notes,** and a glide's note starts where the pitch arrives. Tested in Task 3.
4. **A pitch track that doesn't fit the voice.**
   - One from another recording is refused with exit 2.
   - A hop other than 10 ms still works.

   Tested in Task 4.
5. **A long recording.** 10 minutes of features run through the detector in seconds (Task 3), and the controller times the real 183 s run.

---

### Task 1: The last syllable keeps its held vowel

**Files:**
- Modify: `hymnstring/nodes/lyric_aligner/align.py`, `hymnstring/nodes/lyric_aligner/config.py`
- Test: `tests/test_aligner_align.py`

**Interfaces:**
- Produces:
  - `hold_last(times: SyllableTimes, samples: np.ndarray) -> SyllableTimes`, where the samples are at `config.RATE_HZ`;
  - in `config.py`: `HOLD_DB = 20.0` and `HOLD_MAX_S = 8.0`, each with a one-line comment.

**Behaviour:**
- **Levels.** Frame t's level is `10·log10(mean(samples[320t : 320t + 400]²) + 1e-12)` dB. These are the frames the emissions use (`config.HOP` and `config.FIRST_FRAME`). Work in frame indices, `round(seconds / mms.FRAME_S)`.
- **The closing span** is the last `catch_all` span, when it starts at the last syllable's end frame.
- **The reference** is the 90th percentile of the levels of the last syllable's frames.
- **When nothing changes.** `times` comes back unchanged when there is no closing span, or when the reference is under −60 dB.
- **Extending.** Starting at the closing span's first frame, take frames while all of these hold:
  - the frame's level is at least the reference minus `HOLD_DB`;
  - the frame is before the closing span's end;
  - fewer than `round(HOLD_MAX_S / FRAME_S)` frames have been taken.
- **The result.** The last syllable now ends at the first frame not taken, times `FRAME_S`. The closing span starts there, or is dropped when nothing of it is left.
- **Wiring.** `_align` returns `hold_last(times_from_path(...), samples)`. `split` is untouched.
- **Docstring.** Replace the module docstring's "Known limit" paragraph with this rule. It must also say that:
  - a final melisma longer than 8 s still loses its tail to `catch_all`;
  - singing that runs on without a pause into audio not in the text adds up to 8 s to the last syllable.

- [ ] **Step 1: Write the failing tests.** They use hand-built `SyllableTimes` and 16 kHz numpy samples. "Loud" means a 220 Hz sine of amplitude 0.3.
  - **`test_hold_extends_to_the_silence`:**
    - Input: syllables `[0.5, 1.0)` and `[1.0, 2.0)`, `catch_all` `(0, 0.5)` and `(2.0, 6.0)`, and a tone from 0.5 to 3.0 s with silence after it.
    - Expect: the last syllable ends at exactly 3.00 s, `catch_all` is `(0, 0.5)` and `(3.0, 6.0)`, and the result validates.
  - **`test_hold_stops_at_a_fade`:** the tone is at 0.3 until 2.5 s, then at 0.003 (−40 dB) to 6 s. The last syllable ends within 0.04 s of 2.5.
  - **`test_hold_is_capped`:** the tone runs to 12 s and `catch_all` ends at 12 s. The last syllable ends at 10.0 s, and the closing span is `(10.0, 12.0)`.
  - **`test_hold_to_the_end_drops_the_span`:** the tone runs to 6 s. The last syllable ends at 6.0 s, and no closing span is left.
  - **`test_hold_leaves_alone`.** Each of these comes back unchanged:
    - no closing span;
    - all-zero samples;
    - the opening span, in every case.
  - **`test_align_holds_the_last_vowel`.** This test needs no weights, because `_session` is never called.
    - Write 4 s of loud tone with `write_wav` into `tmp_path`, and use two syllables.
    - Monkeypatch `mms.emissions` to return log-probs for `mms.frames(len(samples))` frames:
      - the syllables' letters peak in the first second;
      - the star costs 0;
      - everything else is −10.
    - With `config.BACKEND` "mms", `run` returns a last syllable that ends later than `times_from_path` gives on the same log-probs. The result validates.
- [ ] **Step 2: Run them, see them fail, implement, and run them green. Then run the whole suite.**
- [ ] **Step 3: Commit:** "Keep a held final vowel with the last syllable while the audio stays loud".

---

### Task 2: Scoring note starts and breaths

**Files:**
- Create: `hymnstring/nodes/note_onsets/evaluate.py` (the scoring part)
- Test: `tests/test_onsets_score.py`

**Interfaces:**
- Produces:
  - `TOLERANCE_S = 0.05`.
  - `match_pairs(truth: Sequence[float], got: Sequence[float], tolerance_s: float = TOLERANCE_S) -> list[tuple[int, int]]`.
    - It returns a maximum one-to-one matching of indices, with `|got − truth| ≤ tolerance_s + 1e-9`.
    - Both inputs must be sorted ascending; otherwise it raises `ValueError`.
    - Use two pointers: match when the two are within tolerance, otherwise advance the earlier one. This is optimal for equal windows on a line.
  - `MatchScore(truth: int, found: int, matched: int)`, a frozen dataclass.
    - Properties: `precision` (matched / found, or 1.0 when found is 0); `recall` (matched / truth, or 1.0 when truth is 0); `f1` (2PR / (P + R), or 0.0 when both are 0).
    - `__add__` pools the counts.
  - `inside(notes: NoteStarts) -> list[float]`: the start times of notes whose cause isn't `syllable_start`.
  - `score_notes(truth: NoteStarts, got: NoteStarts, inside_only: bool = True) -> MatchScore`.
  - `recall_by_cause(truth: NoteStarts, got: NoteStarts) -> dict[str, tuple[int, int]]`: for the truth's inside notes, cause → (found, total), from the inside-only matching.
  - `score_breaths(truth: Sequence[TimeSpan], got: Sequence[TimeSpan], min_iou: float = 0.5) -> MatchScore`. Two spans match when their intersection is at least `min_iou` of their union. Matching is one-to-one, in time order.

- [ ] **Step 1: Write the failing tests:**
  - **`test_match_is_maximum`:**
    - 300 seeded random cases, each with up to 6 truth and 6 got times on a 10 ms grid within 0.4 s.
    - `len(match_pairs(...))` equals a brute-force maximum, found by trying every one-to-one assignment.
    - Every pair is within tolerance, and no index appears twice.
  - **`test_tolerance_is_inclusive`:** truth `[1.0]` and got `[1.05]` give one pair; got `[1.0501]` gives none.
  - **`test_unsorted_raises`.**
  - **`test_scores`:**
    - truth 4, found 5, matched 3 give P 0.6, R 0.75 and F1 2/3;
    - truth 3, found 0 give F1 0;
    - pooling with `+` adds the counts.
  - **`test_score_notes_inside_only`:** syllable starts are ignored with `inside_only`, and counted without it.
  - **`test_recall_by_cause`:** hand-made notes give the expected (found, total) for each cause.
  - **`test_score_breaths`:**
    - truth `[1.0, 2.0]` and got `[1.2, 2.1]` match;
    - got `[1.6, 2.6]` doesn't;
    - two got spans against one truth span give at most one match.
- [ ] **Step 2: Run them, see them fail, implement, and run them green.**
- [ ] **Step 3: Commit:** "Score note starts and breaths: one-to-one within 50 ms, and breaths by overlap".

---

### Task 3: Features and the detector

**Files:**
- Create: `hymnstring/nodes/note_onsets/config.py`, `features.py`, `detect.py`; `tests/onset_helpers.py`
- Test: `tests/test_onsets_detect.py`

**Interfaces:**
- Consumes: `NoteStarts`, `PitchTrack`, `SyllableTimes`, `Vibrato` and `TimeSpan` from `hymnstring.contracts`; Task 2's scoring for the tuning.
- Produces:
  - **`config.py`:** `RATE_HZ = 16000` and the tunables below. Each has a one-line comment, and after tuning the comment gives the dev figure it was chosen at.
  - **`features.cents(f0_hz: Sequence[float | None]) -> np.ndarray`:** 1200·log2(f / 10), NaN where silent.
  - **`features.steady(cents: np.ndarray, vibratos: Sequence[Vibrato], hop_s: float) -> np.ndarray`.**
  - **`features.band_energy_db(samples: np.ndarray, frames: int, hop_s: float) -> np.ndarray`,** for samples at `RATE_HZ`.
  - **`detect.note_starts(track: PitchTrack, energy_db: np.ndarray, times: SyllableTimes) -> NoteStarts`.**
  - **`tests/onset_helpers.py`:**
    - `string_of(text)`: the `HymnString` for `p1 ltr: …` lines, as in `tests/test_synth_truth.py`.
    - `sung(text: str, **settings) -> tuple[np.ndarray, GroundTruth]`. It sings a clean hymn through `hymnstring.synth.synthesise`. The defaults are `seed=1`, `sample_rate_hz=16000`, `hop_s=0.01`, `half_note_s=0.25`, `step_cents=150`, `base_hz=130` and `slope_s=0.08`, and any of them can be overridden.

**Tunables,** with starting values from the spike:

| Name | Start | What it is |
| --- | --- | --- |
| `WINDOW_S` | 0.015 | the loudness window (Hann), centred on each pitch frame |
| `BAND_HZ` | (100, 2000) | the loudness band, which holds the voice's harmonics but little of the noise |
| `LEVEL_S` | 1.0 | how far either side the local loud level is taken, as the 90th percentile |
| `FLOOR_PCT` | 5 | the percentile of loudness over the text that is taken as the recording's quiet floor |
| `QUIET_SHARE` | 0.5 | a frame is quiet below floor + share × (level − floor) |
| `MIN_BREATH_S` | 0.12 | the shortest breath |
| `SLOPE_CENTS_PER_S` | 400 | a pitch moving slower than this counts as holding a note |
| `MIN_STEADY_S` | 0.03 | the shortest held stretch |
| `MIN_CHANGE_CENTS` | 45 | the smallest change of level that counts as a new note; tuning must keep it at most 60 |
| `ARRIVE` | 0.3 | a changed note starts once the pitch is within this share of the change from its new level |
| `DIP_DB` | 5 | the least depth of a re-sung note's dip; tuning must keep it at least 4 |
| `DIP_REACH_S` | 0.05 | how far either side of a dip the loudness is compared |
| `MIN_GAP_S` | 0.05 | the least time between two kept notes, or between a note and a syllable start |

**The detector.** This is an outline: its thresholds are tuned in Step 3, and nothing else is left open.
1. **Features.**
   - **Steady pitch.** In each vibrato span of the track, a frame's value is the mean of the cents over one period of the span's rate, centred on the frame, ignoring silent frames. Elsewhere, it is the median of three frames when all three are voiced, and otherwise the frame's own value.
   - **Loudness.**
     - Band-pass the whole signal by zeroing the FFT bins outside `BAND_HZ`.
     - Frame i's level is `10·log10(Σ(w·x)² / Σw²)`, with a Hann window `w` of `WINDOW_S` centred at sample `round(i · hop · RATE_HZ)`.
     - It is floored at −120 dB.
2. **Breaths.**
   - The text runs from the first syllable's start to the last syllable's end.
   - `level[i]` is the 90th percentile of loudness within `LEVEL_S` either side. `floor` is the `FLOOR_PCT` percentile of loudness over the text.
   - A frame is quiet when it is unvoiced **and** below `floor + QUIET_SHARE·(level − floor)`. Both are required, because a consonant is unvoiced but loud, and synthetic audio can't show that.
   - A breath is a run of quiet frames at least `MIN_BREATH_S` long that starts after the text starts and ends before it ends. Its span is `[first frame·hop, (last frame + 1)·hop]`.
3. **Pitch changes.**
   - A frame holds a note when it is voiced and `|steady[i+1] − steady[i−1]| / (2·hop) ≤ SLOPE_CENTS_PER_S`.
   - A run of such frames at least `MIN_STEADY_S` long is a held stretch. Its level is the median of its steady pitch.
   - Take each pair of consecutive held stretches with no breath between them and levels at least `MIN_CHANGE_CENTS` apart. The new note starts at the first frame from the end of the first stretch that is voiced and within `ARRIVE` × the change of the new level.
   - Its confidence is `min(1, change / (2·MIN_CHANGE_CENTS))`.
4. **Re-sung notes.** Let `K = round(DIP_REACH_S / hop)`. Frame m is a dip when:
   - it is the lowest within 2 frames either side;
   - the loudest of the K frames before it is at least `DIP_DB` above it, and so is the loudest of the K frames after it;
   - frames m−K and m+K are voiced, and their steady pitches are less than `MIN_CHANGE_CENTS` apart.

   The note starts at m. Its depth is the smaller of the two rises, and its confidence is `min(1, depth / (2·DIP_DB))`.
5. **After a breath.** The frame after each breath starts a note.
   - Its cause is `pitch_change` when the held levels on either side of the breath are at least `MIN_CHANGE_CENTS` apart, and `resung` otherwise.
   - Its confidence is 1.
6. **Assembly.**
   - Each syllable's first note is at its `start_s`, with cause `syllable_start` and the syllable's confidence.
   - The other candidates, in time order, are kept when all of these hold:
     - they lie in a syllable's window `[start_s, end_s)`;
     - they are at least `MIN_GAP_S` from every syllable start;
     - they are at least `MIN_GAP_S` after the last kept candidate.
   - Each kept candidate takes its window's `syllable_index`.
   - With no syllables, the result is empty.

- [ ] **Step 1: Write the failing tests.** They need no model. Tracks are the synthesiser's true pitch tracks, which carry exact vibrato spans, and the loudness is `band_energy_db` of the samples.
  - **Features:**
    - **`cents`:** 10 Hz gives 0, 20 Hz gives 1200, and None gives NaN.
    - **`steady`, with vibrato.** 2 s of a 5.5 Hz, 100-cent peak-to-peak sine, with its vibrato span, stays within 10 cents of the centre across the middle of the span.
    - **`steady`, a spike.** A one-frame spike of 80 cents outside any span is removed.
    - **`band_energy_db`:**
      - a 440 Hz sine of amplitude 0.5 is within 0.5 dB of 20·log10(0.5/√2);
      - a 5 kHz sine is at least 40 dB lower;
      - silence gives −120;
      - the result has `frames` values.
  - **The detector on sung strings.** With `sung`'s defaults, a half-note unit lasts 0.25 s and a level is 150 cents.
    - **A re-sung note.** `"p1 ltr: a:4 4"` gives a `syllable_start` at 0.0 and one `resung` note within 0.02 s of 1.0.
    - **A slide.** `"p1 ltr: a:4 ^ 4"` gives one `pitch_change` within 0.04 s of 1.0, where the slide arrives.
    - **An abrupt move.** `"p1 ltr: a:4 !^ 4"` gives one `pitch_change` within 0.02 s of 1.0.
    - **A breath.** `"p1 ltr: a:4 .4 4"` gives:
      - one breath whose overlap with `[1.0, 2.0]` is at least 0.8 of their union;
      - a `resung` note within 0.02 s of 2.0.
    - **Vibrato.** `"p1 ltr: a:~8"`, with `vibrato_rate_hz=4.5` and `vibrato_width_cents=140`, gives no note after the first.
    - **Quick alternating notes.** `"p1 ltr: a:2 ^ 1 v 1 ^ 1 v 2"` gives four `pitch_change` notes, each within 0.04 s of 0.5, 0.75, 1.0 and 1.25, and nothing else.
    - **A new syllable.** `"p1 ltr: a:4 e:4"` gives the two `syllable_start` notes and nothing else. The synthesiser dips at the second syllable, so this tests the gap from a syllable start.
  - **Consonant against breath,** with hand-built samples and a hand-built track. The sequence is 1 s of a 150 Hz tone with harmonics, 0.15 s of something, then 1 s of tone. The track is voiced at 150 Hz everywhere except the middle stretch, and there is one syllable `[0, 2.15)`.
    - With white noise at the tone's RMS in the middle: no breath, and no note after the first.
    - With silence in the middle: one breath, and a `resung` note at its end.
  - **Outside the text.** Take `"p1 ltr: a:4 4"`'s audio, with one syllable `[1.5, 2.0)` and `catch_all` `(0, 1.5)`.
    - No note comes before 1.5, so the dip at 1.0 isn't reported.
    - No breath comes before 1.5.
  - **The output is always valid.** For seeds 0–9, use `random_hymn` under `random_settings(seed, phrases)` with whatever hop it draws. With the true track, `note_starts` returns a valid `NoteStarts` with one `syllable_start` per syllable.
  - **Speed.** Use 10 minutes of random features at a 0.01 hop: f0 in voiced and unvoiced stretches, random loudness, and 400 syllables.
    - `note_starts` takes under 10 s.
    - `band_energy_db` on 10 minutes of noise takes under 10 s.
- [ ] **Step 2: Run them, see them fail, implement, and run them green.**
- [ ] **Step 3: Tune on dev seeds 0–199, and keep the held-out seeds for Task 4.**
  - **The cache.** Keep a tuning script and cache under `.superpowers/`, which isn't committed. For each seed, cache:
    - the hymn sung under `hymnstring.nodes.pitch_contour.evaluate.conditions(seed)`;
    - the pitch node's track;
    - the loudness;
    - the truth.

    Score with Task 2's functions.
  - **The dev target.** F1 inside syllables of at least 0.92. Report the breath F1 and the all-notes F1 too, overall and per condition.
  - **Bounds.**
    - `MIN_CHANGE_CENTS` at most 60;
    - `DIP_DB` at least 4;
    - `MIN_GAP_S` at most 0.06;
    - the breath rule keeps both of its conditions;
    - no feature may use tempo.
  - **Recording the result.** Write the chosen values into `config.py`, with their dev figures.
  - **If the target isn't reached.** If no setting reaches 0.92 on the dev seeds, stop and report DONE_WITH_CONCERNS with the best trade-offs found. Don't loosen the scoring.
- [ ] **Step 4: Run the whole suite and commit:** "Find note starts and breaths: pitch arrivals, loudness dips, quiet unvoiced stretches".

---

### Task 4: The node, and its score on synthetic hymns

**Files:**
- Modify:
  - `hymnstring/nodes/note_onsets/__init__.py`;
  - `hymnstring/nodes/note_onsets/evaluate.py`;
  - `tests/test_graph.py`: move the unbuilt-node test to `pulse_unit`, with `fixtures/contracts/pulse_input.json`, and keep what it checks.
- Test: `tests/test_note_onsets_node.py`, `tests/test_onsets_evaluate.py`

**Interfaces:**
- Consumes: Task 3's `band_energy_db` and `note_starts`; the `pitch_contour` node's `run`, and `conditions` from its `evaluate`; `hymnstring.synth`'s `random_hymn`, `synthesise` and `write_wav`.
- Produces:
  - `run(given: OnsetsInput) -> NoteStarts`, and `NODE = Node("note_onsets", OnsetsInput, NoteStarts, run)`.
  - `hear(seed: int, folder: Path) -> tuple[GroundTruth, NoteStarts]`.
  - `evaluate(seeds: range) -> tuple[MatchScore, MatchScore, MatchScore]`: inside notes, all notes and breaths, pooled over the seeds.
  - CLI: `python -m hymnstring.nodes.note_onsets.evaluate synthetic --first-seed 1000 --count 200`.

**Behaviour:**
- **`run`:**
  - Load `voice.path` at `RATE_HZ`, as given (the path convention).
  - **Checking the track.** The track covers `len(f0_hz) · hop_s` seconds. When that differs from the decoded length by more than 0.5 s, raise `ContractError("note_onsets: the pitch track covers {a:.2f} s but the voice lasts {b:.2f} s")`.
  - Then compute the loudness at the track's hop and call `note_starts`.
  - `AudioError` becomes `ContractError(f"note_onsets: {error}")`, which exits 2.
- **`hear`:**
  - Sing `random_hymn(seed)` under `conditions(seed)`.
  - Write the WAV into `folder` and build its `Voice`.
  - Run the pitch node, then `run(OnsetsInput(voice, track, truth.syllable_times))`.
  - Delete the WAV.
- **The CLI prints:**
  - the seed range and the counts;
  - overall: the F1 inside syllables with its precision and recall, the all-notes F1 and the breath F1;
  - the same per condition (sample rate, noise and echo), as the pitch CLI does;
  - the recall for each truth cause;
  - a last line, `note F1 inside syllables at least 0.9: <F1> PASS|FAIL`.

  It exits 0 on PASS and 1 on FAIL.

- [ ] **Step 1: Write the failing tests:**
  - **The node on a synthetic hymn,** with `rmvpe_weights`:
    - Use seed 3, clean, at 16 kHz.
    - Write an input with the pitch node's track and the true syllable times, and run `python -m hymnstring.nodes.note_onsets --in input.json`.
    - Expect exit 0, JSON that validates as `NoteStarts`, and one `syllable_start` per syllable.
  - **`test_track_must_fit_the_voice`:** a track of 3 s for 6 s of audio exits 2, with "pitch track covers" on stderr.
  - **`test_other_hop`:** this needs no model. For `"p1 ltr: a:4 !^ 4"`, `run` with the true track at a hop of 0.02 finds the `pitch_change` within 0.04 s of 1.0.
  - **`test_missing_audio_exits_2`.**
  - **`test_graph.py`:** the unbuilt-node test now uses `pulse_unit`.
  - **Done-when, on a small held-out sample,** with `rmvpe_weights`: `evaluate(range(1000, 1024))` has an F1 inside syllables of at least 0.9.
- [ ] **Step 2: Run them, see them fail, implement, and run them green. Then run the whole suite.**
- [ ] **Step 3: Run the full Done-when evaluation:** `.venv/bin/python -m hymnstring.nodes.note_onsets.evaluate synthetic --first-seed 1000 --count 200`.
  - Put its output in the report.
  - If it fails, report DONE_WITH_CONCERNS with the numbers. Don't tune on these seeds.
- [ ] **Step 4: Commit:** "Build the note onsets node, and score it on held-out synthetic hymns".

---

### Task 5: Scoring against the owner's note taps, and the docs

**Files:**
- Modify: `hymnstring/nodes/note_onsets/evaluate.py`, `PLAN.md`
- Test: `tests/test_onsets_evaluate.py`

**Interfaces:**
- Produces:
  - **`NoteTaps(window_s: tuple[float, float], taps: tuple[float, ...])`,** a frozen dataclass.
  - **`read_note_taps(path) -> NoteTaps`.**
    - It reads the tap page's notes document: `piece`, `recording`, `window_s: [a, b]`, `taps`, `saved_at`, and other fields, which it ignores.
    - Taps come back sorted.
    - It raises `ValueError` when the window has no length, or when a tap isn't a number or lies outside the window.
  - **`TapScore(taps: int, found: int, matched: int, offset_s: float | None, matched_shifted: int)`,** a frozen dataclass with `precision`, `recall`, `f1` and `f1_shifted` properties.
  - **`score_taps(notes: NoteStarts, taps: NoteTaps) -> TapScore`:**
    - `found` counts the node's notes of every cause that start in `[a, b)`.
    - `matched` comes from `match_pairs(taps, found)` at 50 ms.
    - `offset_s` is the median of note minus tap over `match_pairs` at 0.15 s, or None when there are none.
    - `matched_shifted` is the 50 ms match after subtracting `offset_s` from the notes.
  - **The CLI:** `python -m hymnstring.nodes.note_onsets.evaluate taps --recording AUDIO --times SYLLABLE_TIMES.json --taps NOTE_TAPS.json [--out NOTE_STARTS.json]`.
    - It builds the `Voice` through the separation bypass, then runs the pitch node, then this node.
    - It prints:
      - the number of taps;
      - the notes in the window;
      - the matches;
      - P, R and F1 at 50 ms;
      - the median offset, and the F1 after removing it.
    - It exits 0, or 2 on bad input. There is no PASS or FAIL, because PLAN.md sets no bar for the real excerpt.
- **PLAN.md, "What I need from you":** after the syllable tap line, add "- [ ] Phase 2: note starts tapped on the tap page (same link) for 30 s of the Conclusion of the Doxologies, from 0:35 to 1:05."

- [ ] **Step 1: Write the failing tests:**
  - **`score_taps`.** With the window `[10, 20)`:
    - notes at 10.0, 12.0, 15.0 and 21.0, and taps at 10.08, 12.08, 15.08 and 18.0;
    - expect found 3, matched 0, offset −0.08, matched_shifted 3, raw F1 0 and shifted F1 6/7.
  - **`read_note_taps`:** it rejects a tap outside the window, a tap that isn't a number, and a window with no length, and it sorts the taps.
  - **The CLI in-process,** as `main(["taps", ...])`, with `rmvpe_weights`:
    - sing `"p1 ltr: a:4 4 ^ 4"` into `tmp_path`;
    - write its true syllable times, and taps at its true note starts with the window covering the whole hymn;
    - expect exit 0, and a printed F1 of at least 0.8.

    A malformed taps file exits 2.
- [ ] **Step 2: Run them, see them fail, implement, and run them green. Edit PLAN.md, then run the whole suite.**
- [ ] **Step 3: Commit:** "Score the note starts against the owner's taps, and ask for 30 s of note taps".

---

## After the tasks (controller)

1. **Done-when.** Report the full held-out run's output from Task 4 Step 3, once.
2. **The aligner's tail on the real recording.**
   - Rerun the aligner on the doxology's input in `work/aligner-check/`.
   - Report where "vol" now ends (the spike expects about 99.6 s), and confirm nothing else moved.
   - Write the new times over `work/aligner-check/doxologies-conclusion.syllable_times.json`.
3. **A real run of the node on the doxology.** Report:
   - the wall time and peak memory;
   - notes per second inside syllables, and notes per syllable;
   - the breaths.
4. **Note taps.** Add a Notes tab to the tap page for 0:35–1:05.
   - **The owner's instructions:**
     - Tap every new note, including each syllable's first note and any note sung again on the same pitch.
     - A vibrato is one note.
     - Don't tap breaths.
   - **The saved document.** It goes to `notes/doxologies-conclusion`, as `{piece, recording, window_s: [35, 65], taps, edits, saved_at}`.
   - **The window** is fixed now, before any tap, and without looking at the node's output there.
5. **After the owner taps.**
   - Read the document into `work/onset-check/doxologies-conclusion.notes.json`.
   - Run the taps CLI once, and report the raw and the shifted figures.
   - Never tune on the taps.

## Calls to check

These are my calls, each with what it costs if it's wrong.

1. **The Done-when F1 counts only the notes inside syllables.** On synthetic audio, the true syllable times give away every syllable's first note, so counting those would flatter the score. The all-notes F1 is reported beside it.
   - Cost: this is stricter than PLAN.md's plain "F1". If it misses 0.9 while the all-notes F1 passes, I'll report the milestone as not met and ask you.
2. **The breath F1 is reported, not gated,** because PLAN.md's bar is on note starts.
   - Cost: you may want a bar for breaths too, since the pulse unit splits sections at long pauses.
3. **What the node gets on synthetic audio.** It gets RMVPE's pitch track and the true syllable times.
   - Cost: true syllable windows flatter the node a little compared with the aligner's windows on real audio. The real taps show that gap.
4. **The two synthesiser conventions set the targets.** A slid-into note starts where the slide arrives, and a re-sung note dips about 20 dB for about 30 ms.
   - Cost: if a cantor's re-sung note is marked differently, for example by a softer re-attack, the synthesiser changes and the detector is tuned again.
5. **A breath must be unvoiced and quiet.** This is a structural choice that synthetic audio can't test.
   - Cost: a breath taken through a voiced sigh would be missed.
6. **The held final vowel.** The last syllable keeps the audio while it stays within 20 dB of its loud part, for at most 8 s.
   - Cost: a final melisma longer than 8 s keeps its tail in `catch_all`. Singing that runs on without a pause into audio not in the text adds up to 8 s to the last syllable.
7. **The real excerpt is 0:35–1:05,** chosen before any tap. It is scored over all notes, both raw and with the tap lag removed, with no pass bar.
   - Cost: the middle of the hymn may be less ornate than its ends.
8. **Tuning bounds.**
   - `MIN_CHANGE_CENTS` stays at most 60, so that real semitone steps stay findable even though synthetic steps are at least 80 cents.
   - `DIP_DB` stays at least 4.
   - Cost: a slightly lower synthetic score than unbounded tuning could reach.
9. **A dev target of 0.92,** a margin over the 0.9 bar, because the spike's 0.925 came from 48 hymns.
   - Cost: Task 3 may stop with concerns even though 0.9 would have passed on the held-out seeds.
