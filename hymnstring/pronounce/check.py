"""The cantor's list: the words worth checking by hand, and the score of the cantor's answers."""

import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from hymnstring.contracts.text import PreparedText, Sounds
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
    greek: bool


def _letters(word: str) -> str:
    plain = unicodedata.normalize("NFD", word.lower())
    return "".join(c for c in plain if not unicodedata.combining(c))


def _has_letter(letters: str, pattern: str) -> bool:
    if pattern == "ⲩ":
        return any(c == "ⲩ" and (i == 0 or letters[i - 1] != "ⲟ") for i, c in enumerate(letters))
    return pattern in letters


def _covers(word: _Word, outcome: tuple[str, str]) -> bool:
    letter, sound = outcome
    return _has_letter(_letters(word.word), letter) and any(sound in s for s in word.sounds)


def _words(texts: Sequence[PreparedText], sounds: Sequence[Sounds]) -> list[_Word]:
    found: dict[str, _Word] = {}
    for text, text_sounds in zip(texts, sounds, strict=True):
        by_index = {s.syllable_index: s for s in text_sounds.syllables}
        grouped: dict[int, list] = {}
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
                any(s.is_greek for s in members),
            )
    return list(found.values())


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
    for outcome in OUTCOMES:
        if any(_covers(w, outcome) for w in chosen.values()):
            continue
        for word in words:
            if _covers(word, outcome):
                take(word)
                break
    for test in (lambda w: any(JINKIM in s for s in w.syllables), lambda w: w.greek):
        if not any(test(w) for w in chosen.values()):
            for word in words:
                if test(word):
                    take(word)
                    break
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
