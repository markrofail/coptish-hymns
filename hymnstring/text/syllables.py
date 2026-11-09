"""Splits a word into Greco-Bohairic syllables (rules 10 to 22)."""

from dataclasses import dataclass

from hymnstring.text.words import JINKIM, LETTER_AND_MARKS, TextError

# Sets, not strings, so that the empty string before or after the word is in none of them.
VOWELS = frozenset("ⲁⲉⲏⲓⲟⲱⲩ")  # rule 11
V_AFTER = frozenset("ⲁⲉⲏ")  # ⲩ right after one of these is the consonant v (rule 11)
I_JOINS = frozenset("ⲁⲉⲏⲟⲱ")  # the vowels that a ⲓ after them can join (rule 16)
IESOUS = "ⲓⲏⲥⲟⲩⲥ"  # the exception to rule 12

# What a word is read into (rules 10 to 18).
CONSONANT = "consonant"
VOWEL = "vowel"  # a centre: a vowel, ⲟⲩ, or a vowel with the ⲓ that joined it
ALONE = "alone"  # a centre that takes no consonant from before it: ϯ or a jinkim consonant


@dataclass(frozen=True)
class Piece:
    text: str  # the syllable's letters as written, with case and jinkims (rule 22)
    implied_vowel: str | None  # ⲉ for a jinkim consonant's syllable (rule 14), otherwise None


def split(word: str) -> tuple[Piece, ...]:
    """The syllables of a word whose abbreviation is already expanded (rules 10 to 22).

    Raises TextError for a word with no centre (rule 21)."""
    syllables = []  # each is [text, implied vowel]
    waiting = []  # the consonants since the last centre
    for text, kind in _units(word):
        if kind == CONSONANT:
            waiting.append(text)
            continue
        if not syllables:  # rule 19: they all begin the first syllable
            ending, beginning = [], waiting
        elif kind == ALONE:  # rule 20: ϯ and a jinkim consonant take none, so all end the earlier one
            ending, beginning = waiting, []
        else:  # rule 20: the last begins the later syllable and the rest end the earlier one
            ending, beginning = waiting[:-1], waiting[-1:]
        if ending:
            syllables[-1][0] += "".join(ending)
        implied = "ⲉ" if kind == ALONE and JINKIM in text else None
        syllables.append(["".join(beginning) + text, implied])
        waiting = []
    if not syllables:
        raise TextError(f"{word!r} has nothing to sing: it has no vowel, jinkim consonant or ϯ")
    syllables[-1][0] += "".join(waiting)  # rule 19
    return tuple(Piece(text, implied) for text, implied in syllables)


def _units(word: str) -> list[tuple[str, str]]:
    """The word as (text, kind) units, kind being CONSONANT, VOWEL or ALONE (rules 10 to 18)."""
    letters = LETTER_AND_MARKS.findall(word)
    bare = [letter[0].lower() for letter in letters]  # the letters without marks, in lowercase
    units = []
    i = 0
    while i < len(letters):
        letter, here = letters[i], bare[i]
        before = bare[i - 1] if i else ""
        after = bare[i + 1] if i + 1 < len(bare) else ""
        if here == "ⲟ" and after == "ⲩ":  # rule 10: ⲟⲩ is one vowel, read before ⲩ is judged alone
            units.append((letter + letters[i + 1], VOWEL))
            i += 1
        elif (  # rule 12: every letter before is a consonant with a jinkim, or there is none
            here == "ⲓ"
            and JINKIM not in letter
            and after in VOWELS
            and "".join(bare[i:]) != IESOUS
            and all(JINKIM in prior and prior[0].lower() not in VOWELS for prior in letters[:i])
        ):
            units.append(_consonant(letter))
        elif here == "ⲓ" and JINKIM not in letter and before in I_JOINS:  # rule 16
            units[-1] = (units[-1][0] + letter, VOWEL)
        elif here in VOWELS and not (here == "ⲩ" and before in V_AFTER):  # rule 11
            units.append((letter, VOWEL))
        else:
            units.append(_consonant(letter))
        i += 1
    return units


def _consonant(letter: str) -> tuple[str, str]:
    """A consonant, which is a syllable of its own if it is ϯ or has a jinkim (rules 13 and 14)."""
    alone = letter[0].lower() == "ϯ" or JINKIM in letter
    return letter, ALONE if alone else CONSONANT
