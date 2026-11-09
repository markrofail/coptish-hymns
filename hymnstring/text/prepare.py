"""Prepares a hymn: its syllables, lines, repeats and fingerprint (rules 24 to 30)."""

import hashlib
import unicodedata

from hymnstring.contracts.text import HymnText, Line, PreparedText, Syllable
from hymnstring.text.greek import greek_stem
from hymnstring.text.syllables import split
from hymnstring.text.words import MARKS, TextError, TextLine, Word, read_text


def prepare(hymn: HymnText) -> PreparedText:
    if hymn.tradition != "greco_bohairic":
        raise TextError(f"tradition {hymn.tradition!r} isn't supported: the rules are for Greco-Bohairic only")
    text_lines = read_text(hymn.text)
    if not text_lines:
        raise TextError("the text has no words")
    # read_text doesn't keep line numbers, and a syllable error needs one
    numbers = _line_numbers(hymn.text, text_lines)

    syllables: list[Syllable] = []
    lines: list[Line] = []
    seen: dict[tuple[str, ...], int] = {}
    word_index = 0
    for index, line in enumerate(text_lines):
        first = len(syllables)
        for word in line.words:
            try:
                pieces = split(word.letters)
            except TextError as error:
                raise TextError(f"line {numbers[index]}: {error}") from None
            stem = greek_stem(word.letters)
            start = 0
            for piece in pieces:
                end = start + len(piece.text)
                # rule 24: Greek from the stem to the word's end, so a piece is Greek if it reaches the stem
                is_greek = stem is not None and end > stem
                syllables.append(
                    Syllable(
                        index=len(syllables),
                        text=piece.text,
                        word_index=word_index,
                        is_greek=is_greek,
                        implied_vowel=piece.implied_vowel,
                    )
                )
                start = end
            word_index += 1
        compared = _compared(line.words)
        lines.append(
            Line(
                index=index,
                verse_index=line.stanza,
                text=line.text,
                first_syllable=first,
                last_syllable=len(syllables) - 1,
                repeat_of=seen.get(compared),
            )
        )
        seen.setdefault(compared, index)

    return PreparedText(
        fingerprint=_fingerprint(text_lines),
        tradition=hymn.tradition,
        syllables=tuple(syllables),
        lines=tuple(lines),
    )


def _compared(words: tuple[Word, ...]) -> tuple[str, ...]:
    """The words as rule 28 compares them: expanded, lowercase, without marks."""
    return tuple("".join(char for char in word.letters.lower() if char not in MARKS) for word in words)


def _fingerprint(text_lines: tuple[TextLine, ...]) -> str:
    """Rule 30."""
    words = "\n".join(" ".join(_compared(line.words)) for line in text_lines)
    return "sha256:" + hashlib.sha256(words.encode("utf-8")).hexdigest()


def _line_numbers(text: str, text_lines: tuple[TextLine, ...]) -> list[int]:
    """The 1-based line number of each kept line, found by reading the text again as read_text does."""
    numbers = []
    expected = iter(text_lines)
    target = next(expected, None)
    for number, written in enumerate(unicodedata.normalize("NFC", text).split("\n"), start=1):
        if target is not None and written.strip() == target.text:
            numbers.append(number)
            target = next(expected, None)
    return numbers
