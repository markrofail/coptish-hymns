"""The letter rules: a word's syllables to the sounds sung, as IPA, and the romanised form (rules 1 to 18)."""

from collections.abc import Callable
from dataclasses import dataclass

from hymnstring.text.syllables import I_JOINS, V_AFTER, VOWELS
from hymnstring.text.words import JINKIM, LETTER_AND_MARKS, normalised

# Rule 2.
INVENTORY = frozenset(
    "a e i o u b v g ɣ ŋ ð d z k l m n p r s t θ f x ʃ h dʒ tʃ j w".split()
)

# Rule 18: the sounds that are not spelt as themselves.
ROMAN = {"j": "y", "ŋ": "n", "ɣ": "gh", "x": "kh", "ʃ": "sh", "θ": "th", "ð": "th", "tʃ": "ch", "dʒ": "j"}

SOFT = frozenset("ⲉⲏⲓⲩ")  # the letters that soften ⲅ, ⲭ and ϫ (rules 8, 11, 12)
NASAL = frozenset("ⲅⲕⲭⲝ")  # the letters that make ⲅ ŋ (rule 8)

LORD = "ϭⲟⲓⲥ"  # the exception to rule 13
W_WORDS = ("ⲟⲩⲟϩ", "ⲟⲩⲁⲓ")  # the exceptions to rule 5: at the start of a word, ⲟⲩ takes the w
NOUTI = "ⲛⲟⲩϯ"  # the exception to rule 5: at the end of a word, its ⲟⲩ is o, with no w
# The exceptions of rules 5 and 13, found in a word that equals or ends with them.
EXCEPTIONS = (*W_WORDS, LORD, NOUTI)


class UnreadableLetter(ValueError):
    """A letter that no rule reads."""


@dataclass(frozen=True)
class Ctx:
    """One letter in its word. The word is its letters in lowercase, without marks."""

    word: tuple[str, ...]
    syllable_of: tuple[int, ...]  # the syllable each letter is in
    greek: bool  # the flag of this letter's own syllable (rule 11)
    i: int
    starts: dict[str, int]  # where each exception word begins in this word; absent if it isn't there

    @property
    def before(self) -> str:
        return self.word[self.i - 1] if self.i else ""

    @property
    def after(self) -> str:
        return self.word[self.i + 1] if self.i + 1 < len(self.word) else ""


def _alpha(c: Ctx) -> tuple[str, ...]:
    return ("a",)


def _iota(c: Ctx) -> tuple[str, ...]:  # rule 4
    if c.after in VOWELS and c.syllable_of[c.i + 1] == c.syllable_of[c.i]:  # text prep read it as y
        return ("j",)
    joined = c.i > 0 and c.syllable_of[c.i - 1] == c.syllable_of[c.i] and c.before in I_JOINS
    if joined and c.before == "ⲏ":
        return ()
    return ("j",) if joined else ("i",)


def _upsilon(c: Ctx) -> tuple[str, ...]:  # rule 6
    return ("v",) if c.before in V_AFTER else ("i",)


def _beta(c: Ctx) -> tuple[str, ...]:  # rule 7
    return ("b",) if "ⲃ" in (c.before, c.after) or not c.after else ("v",)


def _gamma(c: Ctx) -> tuple[str, ...]:  # rule 8
    if c.after in SOFT:
        return ("g",)
    return ("ŋ",) if c.after in NASAL else ("ɣ",)  # before ⲁ ⲟ ⲱ, a consonant or the end


def _theta(c: Ctx) -> tuple[str, ...]:  # rule 10
    return ("t",) if c.before in ("ⲥ", "ϣ") else ("θ",)


def _chi(c: Ctx) -> tuple[str, ...]:  # rule 11
    if not c.greek:
        return ("k",)
    return ("ʃ",) if c.after in SOFT else ("x",)


def _djandja(c: Ctx) -> tuple[str, ...]:  # rule 12
    return ("dʒ",) if c.after in SOFT else ("g",)


def _kjima(c: Ctx) -> tuple[str, ...]:  # rule 13
    return ("ʃ",) if c.starts.get(LORD) == c.i else ("tʃ",)


def _ou(c: Ctx) -> tuple[str, bool]:  # rule 5: the sound of ⲟⲩ, and whether a w opens the next syllable
    if c.starts.get(NOUTI) == c.i - 1:  # the ⲟⲩ of ⲛⲟⲩϯ is o, with no w
        return "o", False
    if c.i + 2 >= len(c.word) or c.word[c.i + 2] not in VOWELS or c.word[c.i + 2] == "ⲓ":  # before ⲓ it stays u
        return "u", False
    if c.i == 0:  # at the start of the word: a short o, with a w only in ⲟⲩⲟϩ and ⲟⲩⲁⲓ
        return "o", any(c.starts.get(w) == 0 for w in W_WORDS)
    return "o", True


# Rules 3, 9 and 14 to 15, then the letters that read by their neighbours.
LETTERS: dict[str, Callable[[Ctx], tuple[str, ...]]] = {
    "ⲁ": _alpha,
    "ⲃ": _beta,
    "ⲅ": _gamma,
    "ⲇ": lambda c: ("ð",),
    "ⲉ": lambda c: ("e",),
    "ⲍ": lambda c: ("z",),
    "ⲏ": lambda c: ("i",),
    "ⲑ": _theta,
    "ⲓ": _iota,
    "ⲕ": lambda c: ("k",),
    "ⲗ": lambda c: ("l",),
    "ⲙ": lambda c: ("m",),
    "ⲛ": lambda c: ("n",),
    "ⲝ": lambda c: ("k", "s"),
    "ⲟ": lambda c: ("o",),
    "ⲡ": lambda c: ("p",),
    "ⲣ": lambda c: ("r",),
    "ⲥ": lambda c: ("s",),
    "ⲧ": lambda c: ("t",),
    "ⲩ": _upsilon,
    "ⲫ": lambda c: ("f",),
    "ⲭ": _chi,
    "ⲯ": lambda c: ("p", "s"),
    "ⲱ": lambda c: ("o",),
    "ϣ": lambda c: ("ʃ",),
    "ϥ": lambda c: ("f",),
    "ϧ": lambda c: ("x",),
    "ϩ": lambda c: ("h",),
    "ϫ": _djandja,
    "ϭ": _kjima,
    "ϯ": lambda c: ("t", "i"),
}


def _read(syllables: tuple[str, ...], greek: tuple[bool, ...]) -> list[tuple[str, int, tuple[str, ...], int | None]]:
    """Read one word once: for each letter (ⲟⲩ is one), its lowercase form, its syllable, the sounds
    it gives in its own syllable, and the syllable that a w opens (rule 17), if any."""
    if len(syllables) != len(greek):
        raise ValueError(f"{len(syllables)} syllables but {len(greek)} Greek flags")
    letters = []  # (letter with its marks, syllable)
    for number, text in enumerate(syllables):
        letters += [(letter, number) for letter in LETTER_AND_MARKS.findall(normalised(text))]
    word = tuple(letter[0].lower() for letter, _ in letters)
    text = "".join(word)
    for letter in word:
        if letter not in LETTERS:
            raise UnreadableLetter(f"no rule reads the letter {letter!r} in the word {''.join(syllables)!r}")
    syllable_of = tuple(number for _, number in letters)
    starts = {w: len(text) - len(w) for w in EXCEPTIONS if text.endswith(w)}
    out: list[tuple[str, int, tuple[str, ...], int | None]] = []
    i = 0
    while i < len(letters):
        mark_and_letter, number = letters[i]
        c = Ctx(word, syllable_of, greek[number], i, starts)
        if word[i] == "ⲟ" and c.after == "ⲩ":  # rule 5
            sound, w = _ou(c)
            out.append(("ⲟⲩ", number, (sound,), syllable_of[i + 2] if w else None))
            i += 2
            continue
        sounds = LETTERS[word[i]](c)
        consonant_upsilon = word[i] == "ⲩ" and sounds == ("v",)  # rule 6's v is a consonant
        if JINKIM in mark_and_letter and (word[i] not in VOWELS or consonant_upsilon):  # rule 16
            sounds = ("e", *sounds)
        out.append((word[i], number, sounds, None))
        i += 1
    return out


def word_sounds(syllables: tuple[str, ...], greek: tuple[bool, ...]) -> tuple[tuple[str, ...], ...]:
    """The sounds of each syllable of one word (rules 3 to 17).

    The syllables are as text prep wrote them, with case and jinkims; `greek` is each syllable's flag."""
    out: list[list[str]] = [[] for _ in syllables]
    for _, number, sounds, w_syllable in _read(syllables, greek):
        out[number] += sounds
        if w_syllable is not None:  # rule 17: the w is the first sound of the syllable the next vowel begins
            out[w_syllable].insert(0, "w")
    return tuple(tuple(sounds) for sounds in out)


def letter_sounds(
    syllables: tuple[str, ...], greek: tuple[bool, ...]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Each letter of one word in order (lowercase, marks set aside; ⲟⲩ is one), with the sounds the
    rules give it. A w that rule 5 puts at the start of the next syllable belongs to the ⲟⲩ."""
    return tuple(
        (letter, (*sounds, "w") if w_syllable is not None else sounds)
        for letter, _, sounds, w_syllable in _read(syllables, greek)
    )


def romanise(sounds: tuple[str, ...]) -> str:
    """The sounds as lowercase letters a to z, for the aligner (rule 18)."""
    if not sounds:
        raise ValueError("a syllable with no sounds has no romanised form")
    unknown = [sound for sound in sounds if sound not in INVENTORY]
    if unknown:
        raise ValueError(f"{unknown[0]!r} is not one of the sounds in INVENTORY")
    return "".join(ROMAN.get(sound, sound) for sound in sounds)
