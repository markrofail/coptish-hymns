"""Pattern miner: repeats and known motifs.

It finds repeats of at least `MIN_NOTES` notes in the sung notes, exact, near (up to a few edits), rising or
falling (see `similar` and `patterns`). Three sources name where to look, and all agree with the audio or are dropped:
- the audio alone, with exact repeats of 5+ notes and repeats with one edit of 8+ notes;
- repeated text lines, compared with up to `SEEDED_EDITS` edits (`seeds.text_drafts`);
- motifs of the hymn library's string, compared the same way (`seeds.library_drafts`).
Drafts are merged by priority, library, then text, then audio (D7), then written out with their time spans. A
rising or falling audio draft that shares a copy with a seed draft lends it the copies the seed lacks, when the
levels still climb (or fall) by `RISE_MIN` at every step (D7 as amended 2026-12-22).

Known limits.
- Notes that start more than `SLACK_S` past the end of the pitch track are a ContractError, not dropped.
- D1, D9: a repeat shorter than 5 notes (8 with an edit) is not reported, nor is a periodic run with a period
  under 5 notes or one with no move. Short motifs are left to the interpreter.
- D10: one unpitched note breaks repeats shorter than `MIN_NOTES` + 2 notes.
- D2: an edit is one mismatched pair, one split or one merge. A longer variation is reported as two shorter patterns.
- A split such as a 4 sung as 3 + 1, one note sung as two whose longer part sits within `LENGTH_TOL` of the
  original, can't be joined: the longer part pairs with the original, and joins start only from the last pair of a
  run. Seed 3077 is the example. `LENGTH_TOL` 0.41, under log2(4/3), would join it, but costs realism (`config.py`; tried and rejected).
- D13: levels have no fixed pitch across a step change, so the kind of a pattern whose copies lie in different
  tempo-and-step sections is only approximate. The planted set keeps each pattern inside one section (tested), so
  the figures below don't measure this.
- D5: a mixed cluster (some copies a level up, some not) keeps only its largest same-level group; the other
  copies are dropped. A link with no pitched pair is left out of the kind decision, and so is the copy it alone
  would connect.
- The kind is decided before `_distinct` drops overlapping members. A member that overlaps another can turn a
  rising cluster into a mixed one and lose it. This affects recall only and is not seen on plain dev.
- Library comparison is against the first use only, so a stale or short first use drops the label.
- Cantor fixes saved by the review page go to `LibraryEntry.corrections`, which D6 ignores, so the miner never sees
  reviewed fixes. For the owner to decide later.
- D6, library: only the last string is used, `corrections` are ignored, and a motif use is placed in time by its
  written offsets within its syllable, scaled onto the aligned syllable window (a syllable fraction, not a
  measured time). A string with a different syllable count than the text gives nothing.
- A drift of more than `RISE_MIN` yardsticks between copies reads as a level change.
- D12: the gate runs on the true inputs, with no errors from the onset node.
- D11: the planted test set accepts a hymn only when this node's own matcher, at the looser test-set tolerances,
  sees exactly the planted links. Because of that filtering, the 95% bars test the miner's resilience to noise
  and to look-alikes beyond the test set's tolerances, not chance repeats in real music. Measured on plain
  110-note background walks (seeds 3000-3149, 1 edit, 5 and 8 notes), the matcher finds 0.21 chance matches per
  100 notes at the test set's tolerances (21% of hymns hold one) and 0.10 at the miner's own (11%). The rate
  grows with the square of the length: about 50 per 1500 notes at the test set's tolerances.
- Figures (Task 7; settings and the figure for each alternative in `config.py`). Planted hymns, true inputs:
  - choose seeds 3000-3149, plain: found 378/379 = 0.997, real 378/379 = 0.997 (the miss and its false report:
    seed 3077, the split limit above); kind right 370 of 378 found (exact against near); distractors reported 0;
    library marking fewer of a rising or falling run 19/19.
  - the same with `realistic` (no bar): found 227/379 = 0.599, real 232/244 = 0.951; kind right 181 of 227;
    distractors reported 0; library marking fewer 11/19.
  - confirm seeds 3150-3299, run once, at `LENGTH_TOL` 0.41 (since rejected), plain: found 378/379 = 0.997, real
    378/378 = 1.000; kind right 371 of 378; distractors reported 0; library marking fewer 20/20. Its one miss
    (3219, a near pair with a merge sung with timing wobble 0.15) has one aligned pair 0.42 apart in log2 length,
    inside 0.45. The confirm half therefore informed the return to 0.45, and held-out 3300-3499 is the one clean
    test of these settings.
  - the same with `realistic`, at 0.41 (no bar): found 189/379 = 0.499, real 193/215 = 0.898; kind right 152 of
    189; distractors reported 1; library marking fewer 13/20.
  - held-out seeds 3300-3499, run once at the final settings (`LENGTH_TOL` 0.45), plain, the gate: PASS. Found
    493/495 = 0.996 (audio 340/340, library 99/101, text 54/54; exact 161/161, falling 65/65, near 201/201, rising
    66/68), real 493/497 = 0.992, distractors reported 0, library marking fewer copies of a rising or falling run
    of 4+ notes 33/35.
  - the same with `realistic` (no bar): found 287/495 = 0.580, real 294/319 = 0.922; library marking fewer 26/35.
  - the two held-out misses are rising library patterns in hymns 3449 and 3481. Each also gave a false library
    report and a false audio report. They are not diagnosed; that needs new runs.
  - chance matches on the held-out background walks: 0.173 per 100 notes at the test set's tolerances (15.5% of
    hymns hold one) and 0.041 per 100 notes at the miner's own (4.5% of hymns hold one). The D11 filtering
    means the bars test noise and look-alike resilience, not chance repeats in real music.
  - Realism found is lowest for near repeats (about 0.5) and audio-only ones. Looser tolerances raise it: on the
    choose half, `LENGTH_TOL` 0.585 gives realism found 0.691 and real 0.961, against plain 0.997 and 0.997."""

from hymnstring.contracts import MinerInput, Patterns
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import measure, measured_features, yardsticks
from hymnstring.nodes.pattern_miner.patterns import audio_drafts, merge, to_patterns
from hymnstring.nodes.pattern_miner.seeds import library_drafts, text_drafts
from hymnstring.nodes.pattern_miner.similar import find_matches

_EPS = 1e-6


def _check(given: MinerInput) -> None:
    """Raise a ContractError for input the contract can't rule out on its own."""
    n_text = len(given.text.syllables)
    if len(given.syllable_times.syllables) != n_text:
        raise ContractError(
            f"pattern_miner: {len(given.syllable_times.syllables)} syllable times for {n_text} syllables in the text"
        )
    for note in given.note_starts.notes:
        if note.syllable_index >= n_text:
            raise ContractError(
                f"pattern_miner: a note at {note.start_s:.2f} s names syllable {note.syllable_index}, "
                f"but the text has {n_text}"
            )
    covers = given.pitch_track.hop_s * len(given.pitch_track.f0_hz)
    for note in given.note_starts.notes:
        if note.start_s > covers + config.SLACK_S + _EPS:
            raise ContractError(
                f"pattern_miner: the pitch track covers {covers:.2f} s but a note starts at {note.start_s:.2f} s"
            )


def run(given: MinerInput) -> Patterns:
    _check(given)
    if not given.note_starts.notes:
        return Patterns(patterns=())
    notes = measure(given.pitch_track, given.note_starts, given.pulse_unit)
    yard = yardsticks(notes)
    features = measured_features(notes, yard)
    matches = find_matches(
        features, config.PITCH_TOL, config.LENGTH_TOL, config.MIN_NOTES, config.MIN_NEAR, config.AUDIO_EDITS
    )
    drafts = library_drafts(
        given.library, given.text, given.syllable_times, notes, features, yard, given.pulse_unit
    )
    drafts += text_drafts(given.text, notes, features, yard)
    drafts += audio_drafts(matches, notes, yard)
    return to_patterns(merge(drafts), notes)


NODE = Node("pattern_miner", MinerInput, Patterns, run)
