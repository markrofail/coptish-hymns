"""Excerpts, variants and twins for the library's matching tests.

A variant maps raw text to raw text that is the same hymn, spelt or laid out differently.
A twin is a different hymn that shares most of its words with the original."""

import json
from collections.abc import Callable
from pathlib import Path

from hymnstring.contracts.text import HymnText, PreparedText
from hymnstring.text import prepare
from hymnstring.text.words import JINKIM, OVERLINE, is_coptic_letter

_LINES = json.loads((Path(__file__).parent.parent / "fixtures/text_prep/hand_counts.json").read_text("utf-8"))["lines"]

EXCERPTS: dict[str, str] = {}
for _entry in _LINES:
    EXCERPTS.setdefault(_entry["hymn"], []).append(_entry["line"])
EXCERPTS = {name: "\n".join(lines) for name, lines in EXCERPTS.items()}


def prepared(raw: str) -> PreparedText:
    return prepare(HymnText(text=raw, tradition="greco_bohairic"))


def _map_words(raw: str, change: Callable[[str], str]) -> str:
    """Applies `change` to each run of Coptic letters and marks, except one that holds an overline.

    Text prep refuses an abbreviation that isn't in its table, so altering one would make the variant unreadable."""
    out, word = [], ""
    for char in raw + "\0":
        if is_coptic_letter(char) or (word and char in JINKIM + OVERLINE):
            word += char
            continue
        if word:
            out.append(word if OVERLINE in word else change(word))
            word = ""
        out.append(char)
    return "".join(out[:-1])


def no_jinkims(raw: str) -> str:
    return raw.replace(JINKIM, "")


def ei_for_i(raw: str) -> str:
    seen = 0  # the ⲓ and Ⲓ with no ⲉ before them that have been counted so far, across the text

    def change(word: str) -> str:
        nonlocal seen
        out = ""
        for char in word:
            if char in "ⲓⲒ":
                before = out.rstrip(JINKIM)[-1:]
                if before not in ("ⲉ", "Ⲉ"):
                    seen += 1
                    if seen % 3 == 0:
                        char = ("Ⲉ" if char == "Ⲓ" else "ⲉ") + "ⲓ"
            out += char
        return out

    return _map_words(raw, change)


def doubled(raw: str) -> str:
    return _map_words(raw, lambda word: word.replace("ⲗ", "ⲗⲗ"))


def swapped_abbreviations(raw: str) -> str:
    return (
        raw.replace("Ⲡ̀ϭⲟⲓⲥ", "Ⲡ̅ⲟ̅ⲥ̅")
        .replace("Ⲓⲏ̅ⲥ̅", "Ⲓⲏⲥⲟⲩⲥ")
        .replace("Ⲡⲭ̅ⲥ̅", "Ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ")
    )


def _has_word(token: str) -> bool:
    return any(is_coptic_letter(char) for char in token)


def resplit(raw: str) -> str:
    lines = []
    for line in raw.split("\n"):
        tokens = line.split(" ")
        at = [i for i, token in enumerate(tokens) if _has_word(token)]
        if len(at) >= 3:
            first, second = at[:2]
            tokens = tokens[:first] + ["".join(tokens[first : second + 1])] + tokens[second + 1 :]
        lines.append(" ".join(tokens))
    return "\n".join(lines)


def relaid(raw: str) -> str:
    lines = raw.split("\n")
    joined = [" ".join(lines[i : i + 2]) for i in range(0, len(lines), 2)]
    out = []
    for number, line in enumerate(joined, start=1):
        out.append(line)
        if number % 3 == 0 and number < len(joined):
            out.append("")
    return "\n".join(out)


def dropped_line(raw: str) -> str:
    return "\n".join(raw.split("\n")[:-1])


def typo(raw: str) -> str:
    words = []
    _map_words(raw, lambda word: words.append(word) or word)
    longest = max(words, key=lambda word: sum(is_coptic_letter(char) for char in word))
    done = False

    def change(word: str) -> str:
        nonlocal done
        if done or word != longest:
            return word
        done = True
        letters = [i for i, char in enumerate(word) if is_coptic_letter(char)]
        at = letters[2]
        return word[:at] + ("ⲧ" if word[at] == "ⲕ" else "ⲕ") + word[at + 1 :]

    return _map_words(raw, change)


VARIANTS: dict[str, Callable[[str], str]] = {
    "no_jinkims": no_jinkims,
    "ei_for_i": ei_for_i,
    "doubled": doubled,
    "swapped_abbreviations": swapped_abbreviations,
    "resplit": resplit,
    "relaid": relaid,
    "dropped_line": dropped_line,
    "typo": typo,
}


_SINGLE = tuple(VARIANTS.values())


def all_at_once(raw: str) -> str:
    for variant in _SINGLE:
        raw = variant(raw)
    return raw


VARIANTS["all_at_once"] = all_at_once


def renamed(raw: str, old: str, new: str) -> str:
    return raw.replace(old, new)


def lines_swapped(raw: str, other: str) -> str:
    return "\n".join(other.split("\n")[:2] + raw.split("\n")[2:])


# (excerpt, old, new)
TWINS: dict[str, tuple[str, str, str]] = {
    "other_saint": ("doxologies-introduction", "Ⲙⲁⲣⲓⲁⲙ", "Ⲉⲗⲓⲥⲁⲃⲉⲧ"),
    "close_name": ("doxologies-introduction", "Ⲙⲁⲣⲓⲁⲙ", "Ⲙⲁⲣⲑⲁ"),
    "other_angel": ("doxologies-conclusion", "ⲛ̀Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ", "ⲛ̀Ⲅⲁⲃⲣⲓⲏⲗ"),
    "other_city": ("tenthino", "Ⲥⲓⲱⲛ", "Ⲓⲉⲣⲟⲩⲥⲁⲗⲏⲙ"),
}
