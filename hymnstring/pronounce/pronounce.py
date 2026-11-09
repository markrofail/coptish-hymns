"""Sounds for a whole text: the rule table's, with Claude's corrections applied (rules 17 to 20)."""

from itertools import groupby

from hymnstring.contracts.text import LetterFlag, PreparedText, Sounds, SyllableSound
from hymnstring.llm import Recorder
from hymnstring.pronounce.agent import exceptions, words_of
from hymnstring.pronounce.letters import romanise


class PronounceError(ValueError):
    """The text can't be given sounds."""


def pronounce(text: PreparedText, recorder: Recorder) -> Sounds:
    """Each syllable's sounds, romanised form, and gray and red letters.

    Every occurrence of a word gets the sounds of its distinct entry in `words_of(text)`:
    Claude's correction if there is one, the rule table's otherwise."""
    if text.tradition != "greco_bohairic":
        raise PronounceError(f"tradition {text.tradition!r} isn't supported: the rules are for Greco-Bohairic only")
    words = words_of(text)
    corrections = {c.index: c for c in exceptions(words, recorder)}
    by_key = {(w.syllables, w.greek): w for w in words}

    out = []
    for _, group in groupby(text.syllables, key=lambda s: s.word_index):
        pieces = list(group)
        word = by_key[(tuple(s.text for s in pieces), tuple(s.is_greek for s in pieces))]
        correction = corrections.get(word.index)
        sounds = correction.sounds if correction else word.sounds
        for number, piece in enumerate(pieces):

            def flags(entries):
                return tuple(LetterFlag(position=p, letter=l) for n, p, l in entries if n == number)

            out.append(
                SyllableSound(
                    syllable_index=piece.index,
                    sounds=sounds[number],
                    romanised=romanise(sounds[number]),
                    silent=flags(correction.silent) if correction else (),
                    added=flags(correction.added) if correction else (),
                )
            )
    return Sounds(tradition=text.tradition, syllables=tuple(out))
