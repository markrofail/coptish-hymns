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
- D13: levels have no fixed pitch across a step change, so the kind of a pattern whose copies lie in different
  tempo-and-step sections is only approximate.
- D5: a mixed cluster (some copies a level up, some not) keeps only its largest same-level group; the other
  copies are dropped. A link with no pitched pair is left out of the kind decision, and so is the copy it alone
  would connect.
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
  grows with the square of the length: about 50 per 1500 notes at the test set's tolerances."""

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
