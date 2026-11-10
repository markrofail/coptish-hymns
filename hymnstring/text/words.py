"""Reads a hymn's text into lines and words, and expands the abbreviations in them."""

import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass

JINKIM = "\u0300"
OVERLINE = "\u0305"
MARKS = JINKIM + OVERLINE

# Rule 9. A key is a written form in lowercase, with its overlines and without jinkims.
ABBREVIATIONS = {
    "ⲡ̅ⲟ̅ⲥ̅": "ⲡ̀ϭⲟⲓⲥ",
    "ⲡⲟ̅ⲥ̅": "ⲡ̀ϭⲟⲓⲥ",
    "ⲟ̅ⲥ̅": "ϭⲟⲓⲥ",
    "ⲓⲏ̅ⲥ̅": "ⲓⲏⲥⲟⲩⲥ",
    "ⲡⲭ̅ⲥ̅": "ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ",
    "ⲭ̅ⲥ̅": "ⲭ̀ⲣⲓⲥⲧⲟⲥ",
    "ⲉ̅ⲑ̅ⲩ̅": "ⲉⲑⲟⲩⲁⲃ",
    "ⲁ̅ⲗ̅": "ⲁⲗⲗⲏⲗⲟⲩⲓⲁ",
}

# Characters that pass for a jinkim or an overline: a backtick, an acute accent and an overscore.
LOOK_ALIKES = "\u0060\u00b4\u203e"

LETTER_AND_MARKS = re.compile(f"[^{MARKS}][{MARKS}]*")


class TextError(ValueError):
    """The text can't be read. The message says which line, and which character or word."""


@dataclass(frozen=True)
class Word:
    written: str  # as in the text: NFC, with the punctuation dropped
    letters: str  # written with its abbreviation expanded (rules 7 to 9), keeping case and jinkims


@dataclass(frozen=True)
class TextLine:
    text: str  # the line as written, trimmed (rule 27)
    stanza: int  # counts from 0 (rule 26)
    words: tuple[Word, ...]


def read_text(text: str) -> tuple[TextLine, ...]:
    """The lines of a hymn's text that have words in them (rules 1 to 6 and 25 to 27)."""
    found = []
    stanza = 0
    after_blank = False  # a blank line has come since the last line kept
    for number, written in enumerate(normalised(text).split("\n"), start=1):
        line = written.strip()
        if not line:
            after_blank = True
            continue
        try:
            words = tuple(Word(word, expand(word)) for word in _words(line))
        except TextError as error:
            raise TextError(f"line {number}: {error}") from None
        if not words:
            continue  # only punctuation or a lone +: the line is dropped and ends no stanza
        if after_blank and found:
            stanza += 1
        after_blank = False
        found.append(TextLine(line, stanza, words))
    return tuple(found)


def normalised(text: str) -> str:
    """The text in NFC, without a byte order mark at its very start."""
    return unicodedata.normalize("NFC", text.removeprefix("\ufeff"))


def expand(word: str) -> str:
    """The word with its abbreviation spelt out (rules 7 to 9). A word with no overline is returned as it is.

    The word is a run of Coptic letters, each followed by its marks, as `read_text` finds them."""
    if OVERLINE not in word:
        return word
    letters = LETTER_AND_MARKS.findall(word)
    # each letter as the table writes it: lowercase, its overline kept, its jinkim dropped
    spelt = "".join(letter[0].lower() + (OVERLINE if OVERLINE in letter else "") for letter in letters)
    ends_the_word = [written for written in ABBREVIATIONS if spelt.endswith(written)]
    if not ends_the_word:
        raise TextError(
            f"{word!r} is an abbreviation that isn't in the table: "
            "add it to ABBREVIATIONS in hymnstring/text/words.py and to RULES.md rule 9"
        )
    written = max(ends_the_word, key=len)
    start = len(letters) - len(written.replace(OVERLINE, ""))
    stray = [letter for letter in letters[:start] if OVERLINE in letter]
    if stray:
        raise TextError(f"{word!r} has an overlined letter {stray[0]!r} outside its abbreviation {written!r}")
    full = ABBREVIATIONS[written]
    if letters[start][0].isupper():
        full = full[0].upper() + full[1:]
    return "".join(letters[:start]) + full


def _words(line: str) -> Iterator[str]:
    """The words of a line: runs of Coptic letters, each with its marks. What lies between them is dropped."""
    word = ""
    for char in line:
        if is_coptic_letter(char):
            word += char
        elif char in MARKS:
            if not word:
                raise TextError(f"{_name(char)} has no letter before it")
            word += char
        else:
            _refuse_if_unreadable(char)
            if word:
                yield word
            word = ""
    if word:
        yield word


def is_coptic_letter(char: str) -> bool:
    """A letter of the Coptic block, or one of the seven at U+03E2 to U+03EF, in either case (rule 3)."""
    in_a_block = 0x2C80 <= ord(char) <= 0x2CFF or 0x03E2 <= ord(char) <= 0x03EF
    return in_a_block and unicodedata.category(char).startswith("L")


_is_coptic_letter = is_coptic_letter  # the old name, kept for use inside text prep


def _refuse_if_unreadable(char: str) -> None:
    """Rule 6, for a character between words: an invisible or look-alike character, another script, a digit, a mark."""
    category = unicodedata.category(char)
    if category == "Cf":
        raise TextError(f"{_name(char)} is an invisible formatting character")
    if char in LOOK_ALIKES:
        raise TextError(f"{_name(char)} looks like a jinkim or an overline: the text should use U+0300 or U+0305")
    if category.startswith("M"):
        raise TextError(f"{_name(char)} is a combining mark, and only the jinkim and the overline are read")
    if category.startswith("L") or char.isdigit():
        raise TextError(f"{_name(char)} is not a Coptic letter")


def _name(char: str) -> str:
    return f"{char!r} (U+{ord(char):04X} {unicodedata.name(char, 'unnamed')})"
