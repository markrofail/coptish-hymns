"""Pattern miner: repeats and known motifs.

From the audio alone it finds repeats of at least `MIN_NOTES` notes, and of `MIN_NEAR` with one edit, exact, near,
rising or falling (see `similar` and `patterns`). Text and library seeds are added by later tasks.

Known limits.
- Notes that start more than `SLACK_S` past the end of the pitch track are a ContractError, not dropped.
- One unpitched note breaks repeats shorter than `MIN_NOTES` + 2 notes (D10)."""

from hymnstring.contracts import MinerInput, Patterns
from hymnstring.harness import ContractError, Node
from hymnstring.nodes.pattern_miner import config
from hymnstring.nodes.pattern_miner.notes import measure, measured_features, yardsticks
from hymnstring.nodes.pattern_miner.patterns import audio_drafts, to_patterns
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
    return to_patterns(audio_drafts(matches, notes, yard), notes)


NODE = Node("pattern_miner", MinerInput, Patterns, run)
