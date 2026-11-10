"""The cantor's list: the words worth checking by hand, and the score of the cantor's answers."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from hymnstring.contracts.text import PreparedText, Sounds, Syllable
from hymnstring.pronounce.letters import letter_sounds
from hymnstring.text.words import JINKIM

# RULES.md's context rules: a letter (or letter pair) and a sound it can have.
OUTCOMES = (
    ("ⲓ", "j"), ("ⲓ", "i"), ("ⲏⲓ", "i"),
    ("ⲟⲩ", "u"), ("ⲟⲩ", "w"),
    ("ⲩ", "v"), ("ⲩ", "i"),
    ("ⲃ", "b"), ("ⲃ", "v"),
    ("ⲅ", "g"), ("ⲅ", "ɣ"), ("ⲅ", "ŋ"),
    ("ⲇ", "ð"),
    ("ⲑ", "θ"), ("ⲑ", "t"),
    ("ⲭ", "x"), ("ⲭ", "ʃ"), ("ⲭ", "k"),
    ("ϫ", "dʒ"), ("ϫ", "g"),
    ("ϭ", "tʃ"), ("ϭ", "ʃ"),
)


@dataclass(frozen=True)
class CheckWord:
    word: str
    syllables: tuple[str, ...]
    sounds: tuple[tuple[str, ...], ...]
    romanised: str
    corrected: bool
    reason: str | None


@dataclass(frozen=True)
class Score:
    checked: int
    matched: int
    rate: float | None
    wrong: tuple[str, ...]


@dataclass(frozen=True)
class _Word:
    word: str
    syllables: tuple[str, ...]
    sounds: tuple[tuple[str, ...], ...]
    romanised: tuple[str, ...]
    greek: tuple[bool, ...]  # each syllable's flag


def _covers(word: _Word, outcome: tuple[str, str]) -> bool:
    """Whether that letter itself gives that sound in the table's reading of the word."""
    letter, sound = outcome
    entries = letter_sounds(word.syllables, word.greek)
    if letter == "ⲏⲓ":  # rule 4's silent ⲓ: only when the ⲓ after the ⲏ gives no sound is the ⲏ's i this rule's
        return any(
            a == "ⲏ" and b == "ⲓ" and not b_sounds and sound in a_sounds
            for (a, a_sounds), (b, b_sounds) in zip(entries, entries[1:])
        )
    return any(entry == letter and sound in sounds for entry, sounds in entries)


def _words(texts: Sequence[PreparedText], sounds: Sequence[Sounds]) -> list[_Word]:
    found: dict[str, _Word] = {}
    for text, text_sounds in zip(texts, sounds, strict=True):
        by_index = {s.syllable_index: s for s in text_sounds.syllables}
        grouped: dict[int, list[Syllable]] = {}
        for syllable in text.syllables:
            grouped.setdefault(syllable.word_index, []).append(syllable)
        for word_index in sorted(grouped):
            members = grouped[word_index]
            word = "".join(s.text for s in members)
            if word in found:
                continue
            found[word] = _Word(
                word,
                tuple(s.text for s in members),
                tuple(tuple(by_index[s.index].sounds) for s in members),
                tuple(by_index[s.index].romanised for s in members),
                tuple(s.is_greek for s in members),
            )
    return list(found.values())


def _has_jinkim(word: _Word) -> bool:
    return any(JINKIM in s for s in word.syllables)


def _is_greek(word: _Word) -> bool:
    return any(word.greek)


def pick_words(
    texts: Sequence[PreparedText],
    sounds: Sequence[Sounds],
    reasons: Mapping[str, str],
    n: int = 200,
) -> tuple[CheckWord, ...]:
    words = _words(texts, sounds)
    chosen: dict[str, _Word] = {}

    def take(word: _Word) -> None:
        if len(chosen) < n:
            chosen.setdefault(word.word, word)

    for word in words:
        if word.word in reasons:
            take(word)

    # A corrected word shows an exception, so it never stands in for a rule's normal reading.
    def uncorrected() -> list[_Word]:
        return [w for w in chosen.values() if w.word not in reasons]

    def cover(test: Callable[[_Word], bool]) -> None:
        if not any(test(w) for w in uncorrected()):
            for word in words:
                if word.word not in reasons and test(word):
                    take(word)
                    break

    for outcome in OUTCOMES:
        cover(lambda w, outcome=outcome: _covers(w, outcome))
    cover(_has_jinkim)
    cover(_is_greek)
    for word in words:
        take(word)
    return tuple(
        CheckWord(
            w.word, w.syllables, w.sounds, "-".join(w.romanised),
            w.word in reasons, reasons.get(w.word),
        )
        for w in chosen.values()
    )


def score(words: Sequence[CheckWord], answers: Mapping[str, Mapping]) -> Score:
    checked = matched = 0
    wrong: list[str] = []
    for word in words:
        answer = answers.get(word.word)
        if answer is None:
            continue
        verdict = answer.get("verdict")
        if verdict not in ("right", "wrong", "unsure"):
            raise ValueError(f"unknown verdict {verdict!r} for {word.word}")
        if verdict == "unsure":
            continue
        checked += 1
        if verdict == "right":
            matched += 1
        else:
            wrong.append(word.word)
    return Score(checked, matched, matched / checked if checked else None, tuple(wrong))
