"""Token scoring (D4): a phrase becomes its audible tokens, and a written phrase is scored against
the true one by a longest-common-subsequence alignment."""

from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction

from hymnstring.notation import FlatNote, FlatPause, Hymn, Move, Phrase, SameLevel, flatten, walk_chains
from hymnstring.notation.flatten import chain_offsets

Token = tuple  # ("note"|"vibrato"|"fast"|"pause", Fraction) or ("move", bool, int)


def phrase_tokens(phrase: Phrase) -> tuple[Token, ...]:
    """The phrase's audible tokens: repeats expanded, motif brackets, lyrics and the join left out,
    and what the synthesiser sings identically written the same way."""
    tokens: list[Token] = []
    after_pause = False
    for event in flatten(phrase.items).events:
        if isinstance(event, FlatPause):
            if tokens and tokens[-1][0] == "pause":
                tokens[-1] = ("pause", tokens[-1][1] + event.length)
            else:
                tokens.append(("pause", Fraction(event.length)))
            after_pause = True
            continue
        move = event.move
        if move is not None and not (move.abrupt and move.change == 0):
            tokens.append(("move", False if after_pause else move.abrupt, move.change))
        kind = "note" if event.kind == "fast" and event.length.denominator == 1 else event.kind
        tokens.append((kind, Fraction(event.length)))
        after_pause = False
    return tuple(tokens)


def matched_pairs(written: Sequence[Token], true: Sequence[Token]) -> list[tuple[int, int]]:
    """One longest-common-subsequence alignment, as (written index, true index) pairs."""
    n, m = len(written), len(true)
    table = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            table[i][j] = (
                table[i + 1][j + 1] + 1
                if written[i] == true[j]
                else max(table[i + 1][j], table[i][j + 1])
            )
    pairs, i, j = [], 0, 0
    while i < n and j < m:
        if written[i] == true[j]:
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif table[i + 1][j] >= table[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


@dataclass(frozen=True)
class PhraseScore:
    matched: int
    slots: int
    true_by_type: dict[str, int]
    matched_by_type: dict[str, int]

    @property
    def accuracy(self) -> float:
        """matched / slots. Two empty phrases count as 1/1 (accuracy 1.0); an empty phrase against
        a non-empty one is 0 over the longer length."""
        return self.matched / self.slots if self.slots else 1.0


def score_phrase(written: Phrase, true: Phrase) -> PhraseScore:
    w, t = phrase_tokens(written), phrase_tokens(true)
    true_by_type: dict[str, int] = {}
    for token in t:
        true_by_type[token[0]] = true_by_type.get(token[0], 0) + 1
    matched_by_type: dict[str, int] = {}
    pairs = matched_pairs(w, t)
    for _, j in pairs:
        matched_by_type[t[j][0]] = matched_by_type.get(t[j][0], 0) + 1
    return PhraseScore(len(pairs), max(len(w), len(t)), true_by_type, matched_by_type)


def join_change(phrase: Phrase) -> int | None:
    """A move join's change, 0 for `=`, None for no join."""
    if isinstance(phrase.join, Move):
        return phrase.join.change
    if isinstance(phrase.join, SameLevel):
        return 0
    return None


def true_join_changes(hymn: Hymn) -> list[int | None]:
    """For each phrase, the hymn level of its first note minus that of the previous phrase's last
    note, carried across pause-only phrases. None for phrase 0 and for a phrase with no note."""
    walked = list(walk_chains(hymn))
    offsets = chain_offsets(walked)

    def level(w, first: bool) -> int | None:
        notes = [e for e in w.flat.events if isinstance(e, FlatNote)]
        return offsets[w.chain] + (notes[0] if first else notes[-1]).level if notes else None

    changes: list[int | None] = [None]
    last: int | None = None  # the last note level seen, carried across pause-only phrases
    for prev, cur in zip(walked, walked[1:]):
        last = level(prev, False) if level(prev, False) is not None else last
        b = level(cur, True)
        changes.append(None if last is None or b is None else b - last)
    return changes


def bracket_counts(phrase: Phrase) -> tuple[int, int]:
    """The number of motif uses and repeats in the phrase. A motif inside a repeat counts once per copy,
    so `(#1[2 ^ 1])x3` gives (3, 1)."""
    flat = flatten(phrase.items)
    return len(flat.motifs), len(flat.repeats)
