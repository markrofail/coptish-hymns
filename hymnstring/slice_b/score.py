"""Scoring a written hymn against the true one: the interpreter's tokens (D4) and the joins, and the aligner's start errors."""

from dataclasses import dataclass

from hymnstring.contracts import HymnString, SyllableTimes
from hymnstring.nodes.hazzat_interpreter.score import PhraseScore, join_change, score_phrase, true_join_changes
from hymnstring.nodes.lyric_aligner.evaluate import StartScore, score_starts
from hymnstring.notation import parse_hymn


@dataclass(frozen=True)
class HymnScore:
    phrases: tuple[PhraseScore, ...]
    joins: tuple[bool | None, ...]  # None for phrase 0, and where the true join is None

    @property
    def matched(self) -> int:
        return sum(p.matched for p in self.phrases)

    @property
    def slots(self) -> int:
        return sum(p.slots for p in self.phrases)


def score_hymn(written: HymnString, true: HymnString) -> HymnScore:
    if len(written.phrases) != len(true.phrases):
        raise ValueError(f"the written hymn has {len(written.phrases)} phrases, the true one {len(true.phrases)}")
    written_hymn, true_hymn = parse_hymn(written.text), parse_hymn(true.text)
    changes = true_join_changes(true_hymn)
    phrases, joins = [], []
    for k, (w, t) in enumerate(zip(written_hymn.phrases, true_hymn.phrases)):
        phrases.append(score_phrase(w, t))
        joins.append(None if k == 0 or changes[k] is None else join_change(w) == changes[k])
    return HymnScore(tuple(phrases), tuple(joins))


def start_error(times: SyllableTimes, truth: SyllableTimes) -> StartScore:
    """How far the syllable starts are from the true ones."""
    return score_starts(times, [t.start_s for t in truth.syllables])
