"""Sung hymns for the pattern miner's tests: a written string, its true audio values, and the text it is sung to."""

from functools import lru_cache

from hymnstring.contracts import HymnString, LibraryEntry, MinerInput, SynthSettings
from hymnstring.contracts.judgement import PhraseString
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.pattern_miner.planted import planted_case
from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
from hymnstring.notation import FlatNote, parse_hymn, walk_chains
from hymnstring.synth import true_values


@lru_cache(maxsize=None)
def dev_case(seed: int):
    """`planted_case(seed)`, drawn once per test session and shared by the test modules (cases are fixed by seed)."""
    return planted_case(seed)


def hymn_string(phrases: list[str]) -> HymnString:
    """The phrases as p1, p2, ... all left to right."""
    return HymnString(
        format_version=1,
        phrases=tuple(PhraseString(phrase_id=f"p{n}", direction="ltr", notation=text) for n, text in enumerate(phrases, 1)),
    )


def sung(
    phrases: list[str],
    sections=((0, 0.3, 150.0),),
    repeats: dict[int, int] | None = None,
    library: list[str] | None = None,
) -> MinerInput:
    """The miner's input for these phrases sung cleanly. `sections` are (first_phrase, half_note_s, step_cents);
    `repeats` sets repeat_of by line; `library` is the phrases of the one string in the hymn library."""
    string = hymn_string(phrases)
    settings = SynthSettings(
        seed=0,
        hop_s=0.01,
        sections=tuple(SynthSection(first_phrase=a, half_note_s=h, step_cents=c) for a, h, c in sections),
    )
    truth = true_values(string, settings)
    text = synthetic_text(string, settings)
    if repeats:
        lines = tuple(line.model_copy(update={"repeat_of": repeats.get(line.index)}) for line in text.lines)
        text = text.model_copy(update={"lines": lines})
    entry = None
    if library is not None:
        entry = LibraryEntry(fingerprint=text.fingerprint, strings=(hymn_string(library),), corrections=())
    return MinerInput(
        text=text,
        pitch_track=truth.pitch_track,
        pulse_unit=truth.pulse_unit,
        note_starts=truth.note_starts,
        syllable_times=truth.syllable_times,
        library=entry,
    )


def written(string: HymnString) -> tuple[list[int], list[float]]:
    """The hymn-level level and length of every note, in order. The hymn must be one chain."""
    chained = list(walk_chains(parse_hymn(string.text)))
    assert {c.chain for c in chained} == {0}, "the hymn must be one chain: give every phrase after the first a join"
    notes = [e for c in chained for e in c.flat.events if isinstance(e, FlatNote)]
    return [n.level for n in notes], [float(n.length) for n in notes]
