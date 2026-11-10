"""Matching a hymn's text despite small spelling differences (RULES.md)."""

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from hymnstring.contracts.text import PreparedText
from hymnstring.text.prepare import compared_words
from hymnstring.text.words import read_text

MIN_SCORE = 0.8  # awaits the owner's real texts (RULES.md, open questions)

_RUN = re.compile(r"(.)\1+")


def fold(word: str) -> str:
    """Rule 2: the word with the spellings that vary between books made the same."""
    word = word.replace("ⲉⲓ", "ⲓ").replace("ⲏ", "ⲓ").replace("ϯ", "ⲧⲓ").replace("ⲱ", "ⲟ")
    return _RUN.sub(r"\1", word)


def skeleton(text: PreparedText) -> tuple[str, ...]:
    """Rule 1: the folded, compared words of the text, in order, with no line or stanza breaks."""
    words = []
    for line in read_text("\n".join(line.text for line in text.lines)):
        words.extend(fold(word) for word in compared_words(line.words))
    return tuple(word for word in words if word)


def levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, start=1):
        row = [i]
        for j, y in enumerate(b, start=1):
            row.append(min(previous[j] + 1, row[j - 1] + 1, previous[j - 1] + (x != y)))
        previous = row
    return previous[-1]


def allowed_edits(length: int) -> int:
    return 1 + length // 8  # awaits the owner's real texts (RULES.md, open questions)


@dataclass(frozen=True)
class Comparison:
    score: float
    word_changes: tuple[tuple[str, str], ...]


def compare(a: tuple[str, ...], b: tuple[str, ...]) -> Comparison:
    """Rule 3."""
    changes = []
    unmatched = 0  # letters in dropped or added stretches
    for tag, a_start, a_end, b_start, b_end in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        x, y = "".join(a[a_start:a_end]), "".join(b[b_start:b_end])
        if not x or not y:
            unmatched += len(x) + len(y)
        elif levenshtein(x, y) > allowed_edits(max(len(x), len(y))):
            changes.append((x, y))
    total = sum(map(len, a)) + sum(map(len, b))
    score = 1 - unmatched / total if total else 1.0
    return Comparison(score, tuple(changes))


def same_hymn(c: Comparison) -> bool:
    """Rule 4."""
    return not c.word_changes and c.score >= MIN_SCORE
