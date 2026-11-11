"""The letter rules of the pronunciation node (RULES.md rules 1 to 18). Every row is worked by hand from the rules."""

import re

import pytest

from hymnstring.pronounce import INVENTORY, letter_sounds, romanise, word_sounds

# (syllables, Greek flag of each syllable or one flag for all, sounds of each syllable as space-separated text, rules)
ROWS = [
    # the brief's table
    (("ⲡⲉⲛ", "ϭⲟⲓⲥ"), False, "p e n / ʃ o j s", "13 4"),
    (("ⲉ̀", "ⲡ̀", "ϣⲱⲓ"), False, "e / e p / ʃ o j", "3 16 4"),
    (("ⲛ̀", "ⲧⲉ"), False, "e n / t e", "16"),
    (("ⲉ", "ⲑⲟⲩ", "ⲁⲃ"), False, "e / θ o / w a b", "5 17 7 10"),
    (("ⲟⲩ", "ⲟⲛ"), False, "o / o n", "5"),
    (("ⲟⲩ", "ⲟϩ"), False, "o / w o h", "5"),
    (("Ⲭⲉ", "ⲣⲉ"), True, "ʃ e / r e", "11"),
    (("ⲡⲓ", "ⲭ̀", "ⲣⲓⲥ", "ⲧⲟⲥ"), (False, True, True, True), "p i / e x / r i s / t o s", "11 16"),
    (("ⲯⲩ", "ⲭⲏ"), True, "p s i / ʃ i", "6 11 15"),
    (("ⲉ̀", "ⲡ̀", "ⲭⲱ"), False, "e / e p / k o", "11"),
    (("ⲁⲅ", "ⲅⲉ", "ⲗⲟⲥ"), True, "a ŋ / g e / l o s", "8"),
    (("ⲉ", "ⲩⲁⲅ", "ⲅⲉ", "ⲗⲓ", "ⲟⲛ"), True, "e / v a ŋ / g e / l i / o n", "6 8"),
    (("Ⲓⲁ", "ⲕⲱⲃ"), False, "j a / k o b", "4 7"),
    (("Ⲓ", "ⲏ", "ⲥⲟⲩⲥ"), False, "i / i / s u s", "4 5"),
    (("ⲙ̀", "ⲙⲏⲓ"), False, "e m / m i", "4"),
    (("ⲉ̀", "ϫⲱⲛ"), False, "e / g o n", "12"),
    (("ϯ", "ⲟⲩ", "ⲣⲱ"), False, "t i / u / r o", "14 5"),
    (("ⲇⲟ", "ⲝⲁ"), True, "ð o / k s a", "9 15"),
    (("ϩⲱⲃ",), False, "h o b", "7"),
    # rule 3: the plain vowels, ⲏ and ⲱ included
    (("ⲁ", "ⲗⲉ"), False, "a / l e", "3"),
    (("ⲙⲏ", "ⲛⲱ"), False, "m i / n o", "3"),
    # rule 4
    (("ⲁⲓ",), False, "a j", "4"),
    (("ⲉⲓ",), False, "e j", "4"),
    (("ⲛⲏⲓ",), False, "n i", "4"),
    (("Ⲓⲱ", "ⲁⲛ", "ⲛⲏⲥ"), False, "j o / a n / n i s", "4"),
    (("ⲓ", "ⲛⲁ"), False, "i / n a", "4"),
    (("ⲛ̀", "Ⲓⲁ", "ⲕⲱⲃ"), False, "e n / j a / k o b", "4 16"),
    (("ⲙ̀", "Ⲫ̀", "ⲓⲱⲧ"), False, "e m / e f / j o t", "4 16"),
    (("ⲁⲓ", "ⲉ", "ⲣⲉ̀", "ⲡⲓ", "ⲑⲩ", "ⲙⲓⲛ"), (False, False, True, True, True, True), "a j / e / r e / p i / θ i / m i n", "4"),
    (("ⲛ̀", "Ⲓ", "ⲏ", "ⲥⲟⲩⲥ"), False, "e n / i / i / s u s", "4 5"),
    (("ⲁ", "ⲓ"), False, "a / i", "4"),  # not in one syllable, so it doesn't join
    (("ⲏ", "ⲓ"), False, "i / i", "4"),  # not in one syllable, so it isn't silent
    (("ⲡⲉⲛ", "ⲓⲱⲧ"), False, "p e n / j o t", "4"),  # text prep reads the ⲓ as y after ⲡⲉⲛ
    # rule 5
    (("ⲟⲩ", "ⲁⲓ"), False, "o / w a j", "5"),
    (("ⲟⲩ", "ⲱϣⲧ"), False, "o / o ʃ t", "5"),
    (("ⲛ̀", "ⲟⲩ", "ⲟⲛ"), False, "e n / o / w o n", "5 17"),
    (("ⲡⲉⲛ", "ⲟⲩ", "ⲟϩ"), False, "p e n / o / w o h", "5"),
    (("ⲟⲩ", "ⲉⲃⲓ", "ⲟⲛ"), False, "o / e v i / o n", "5"),  # ⲟⲩⲉ at the start: no w
    (("ⲙⲟⲩ", "ⲓ"), False, "m u / i", "5"),  # before ⲓ it stays u
    (("Ⲁ", "ⲛⲓ", "ⲟⲩ", "ⲓ̀"), False, "a / n i / u / i", "5"),
    (("ⲁⲗ", "ⲗⲏ", "ⲗⲟⲩ", "ⲓ", "ⲁ"), False, "a l / l i / l u / i / a", "5"),
    # rule 6
    (("ⲁⲩ",), False, "a v", "6"),
    (("ⲏⲩ",), False, "i v", "6"),
    (("ⲁⲗ", "ⲗⲩ"), False, "a l / l i", "6"),
    # rule 7
    (("ⲁⲃ", "ⲃⲁ"), False, "a b / b a", "7"),
    (("ⲃⲁ", "ⲧⲟⲥ"), False, "v a / t o s", "7"),
    (("ⲁⲃ", "ⲣⲁ", "ϩⲁⲙ"), False, "a v / r a / h a m", "7"),
    # rule 8
    (("ⲅⲁ",), False, "ɣ a", "8"),
    (("ⲅⲟ",), False, "ɣ o", "8"),
    (("ⲅⲱ",), False, "ɣ o", "8"),
    (("ⲅⲏ",), False, "g i", "8"),
    (("ⲅⲓ",), False, "g i", "8"),
    (("ⲅⲩ",), False, "g i", "8"),
    (("ⲁⲅ", "ⲗⲟⲥ"), False, "a ɣ / l o s", "8"),
    (("ⲗⲟⲅ",), False, "l o ɣ", "8"),
    (("ⲁⲅ", "ⲕⲁ"), False, "a ŋ / k a", "8"),
    (("ⲁⲅ", "ⲭⲁ"), False, "a ŋ / k a", "8 11"),
    (("ⲁⲅ", "ⲝⲁ"), False, "a ŋ / k s a", "8 15"),
    # rule 9
    (("ⲇⲁ",), True, "ð a", "9"),
    # rule 10
    (("ⲑⲉ",), False, "θ e", "10"),
    (("ⲡⲓ", "ⲥ̀", "ⲑⲟⲓ", "ⲛⲟⲩ", "ϥⲓ"), False, "p i / e s / t o j / n u / f i", "10 16"),
    (("ⲁϣ", "ⲑⲁ"), False, "a ʃ / t a", "10"),
    # rule 11
    (("ⲭⲟ",), True, "x o", "11"),
    (("ⲭⲟ",), False, "k o", "11"),
    (("ⲭⲓ",), True, "ʃ i", "11"),
    (("ⲭⲩ",), True, "ʃ i", "11"),
    (("ⲭⲓ",), False, "k i", "11"),
    # rule 11: Greek-ness is the syllable's own flag
    (("ⲭⲉ", "ⲭⲁ"), (True, False), "ʃ e / k a", "11"),
    # rule 12
    (("ϫⲉ",), False, "dʒ e", "12"),
    (("ϫⲏ",), False, "dʒ i", "12"),
    (("ϫⲓ",), False, "dʒ i", "12"),
    (("ϫⲩ",), False, "dʒ i", "12"),
    (("ϫⲁ",), False, "g a", "12"),
    # rule 13
    (("ϭⲁ",), False, "tʃ a", "13"),
    (("ϭⲟⲓ",), False, "tʃ o j", "13"),
    (("ⲙ̀", "Ⲡ̀", "ϭⲟⲓⲥ"), False, "e m / e p / ʃ o j s", "13 16"),
    # rule 14
    (("ϯ",), False, "t i", "14"),
    (("ϯ", "ⲛⲁ"), False, "t i / n a", "14"),
    # rule 15
    (("ⲍⲁ",), False, "z a", "15"),
    (("ⲕⲁ",), False, "k a", "15"),
    (("ⲗⲁ",), False, "l a", "15"),
    (("ⲙⲁ",), False, "m a", "15"),
    (("ⲛⲁ",), False, "n a", "15"),
    (("ⲝⲁ",), False, "k s a", "15"),
    (("ⲡⲁ",), False, "p a", "15"),
    (("ⲣⲁ",), False, "r a", "15"),
    (("ⲥⲁ",), False, "s a", "15"),
    (("ⲥ̀", "ⲙⲟⲩ"), False, "e s / m u", "15 16"),  # ⲥ is s even before ⲙ; the jinkim adds the e
    (("ⲡⲓ", "ⲥ̀", "ⲙⲟⲩ"), False, "p i / e s / m u", "15 16"),
    (("ⲑⲏ", "ⲉ̀", "ⲧⲁⲥ", "ⲙⲓ", "ⲥⲓ"), False, "θ i / e / t a s / m i / s i", "15"), 
    (("ⲕⲟⲥ", "ⲙⲟⲥ"), True, "k o s / m o s", "15"),  # Greek too
    # rule 5, ⲛⲟⲩϯ: the ⲟⲩ is o, and no w follows
    (("ⲫ̀", "ⲛⲟⲩ", "ϯ"), False, "e f / n o / t i", "5 16"),
    (("ⲡⲉⲛ", "ⲛⲟⲩ", "ϯ"), False, "p e n / n o / t i", "5"),
    (("ⲟⲩ", "ⲛⲟⲩ", "ϯ"), False, "u / n o / t i", "5"),
    (("ϯ", "ⲙⲉⲑ", "ⲛⲟⲩ", "ϯ"), False, "t i / m e θ / n o / t i", "5"),
    (("ⲥⲉ", "ⲙⲟⲩ", "ϯ"), False, "s e / m u / t i", "5"),  # ⲙⲟⲩϯ, 'call', and names ending in it, keep u
    (("ⲑⲱ", "ⲟⲩ", "ϯ"), False, "θ o / u / t i", "5"),
    (("ⲉ", "ⲙ", "ⲙⲁ", "ⲛⲟⲩ", "ⲏⲗ"), False, "e / m / m a / n o / w i l", "5"),  # names follow rule 5
    (("ⲧⲁ",), False, "t a", "15"),
    (("ⲫⲁ",), False, "f a", "15"),
    (("ⲯⲁ",), False, "p s a", "15"),
    (("ϣⲁ",), False, "ʃ a", "15"),
    (("ϥⲁ",), False, "f a", "15"),
    (("ϧⲁ",), False, "x a", "15"),
    (("ϩⲁ",), False, "h a", "15"),
    # rule 16
    (("ϧ̀", "ⲁ"), False, "e x / a", "16"),
    (("ⲉ̀", "ⲃ̀", "ⲟⲗ"), False, "e / e v / o l", "16 7"),
    (("ϯ̀",), False, "e t i", "16"),
    # a jinkim on a ⲩ that rule 6 reads as v (after ⲁ ⲉ ⲏ) is a consonant, so it gets the e
    (("ⲁ", "ⲩ̀", "ⲥⲱ", "ⲧⲉⲙ"), False, "a / e v / s o / t e m", "6 16"),
    # rule 17: the w moves to the next syllable and the rest keep their order
    (("ⲉ", "ⲑⲟⲩ", "ⲁⲃ", "ⲟⲩ", "ⲉ"), False, "e / θ o / w a v / o / w e", "5 17"),
    # case never changes a sound
    (("Ⲡⲉ", "ⲛⲓ"), False, "p e / n i", "3"),
    (("ϢⲀⲢⲈ",), False, "ʃ a r e", "15"),
]


def rows():
    for syllables, greek, sounds, rules in ROWS:
        flags = greek if isinstance(greek, tuple) else (greek,) * len(syllables)
        expected = tuple(tuple(part.split()) for part in sounds.split(" / "))
        yield pytest.param(syllables, flags, expected, id=f"{''.join(syllables)}-rules-{rules.replace(' ', '+')}")


@pytest.mark.parametrize(("syllables", "greek", "expected"), rows())
def test_word_sounds(syllables, greek, expected):
    assert word_sounds(syllables, greek) == expected


def test_a_syllable_for_every_flag():
    with pytest.raises(ValueError, match="flags"):
        word_sounds(("ⲡⲉ", "ⲛⲓ"), (False,))


def test_an_unreadable_letter_names_itself_and_the_word():
    with pytest.raises(ValueError, match=r"ⳁ.*ⲁⳁ"):
        word_sounds(("ⲁⳁ",), (False,))


@pytest.mark.parametrize(
    ("sounds", "expected"),
    [
        (("ʃ", "o", "j"), "shoy"),
        (("θ", "o"), "tho"),
        (("ð", "o"), "tho"),
        (("e", "x"), "ekh"),
        (("dʒ", "i"), "ji"),
        (("tʃ", "a"), "cha"),
        (("ɣ", "a", "ŋ"), "ghan"),
        (("p", "s", "w", "v", "z"), "pswvz"),
    ],
)
def test_romanise(sounds, expected):
    assert romanise(sounds) == expected


def test_every_sound_romanises_to_letters():
    assert len(INVENTORY) == 30
    for sound in INVENTORY:
        assert re.fullmatch("[a-z]+", romanise((sound,))), sound


def test_an_unknown_sound_is_refused():
    with pytest.raises(ValueError, match="q"):
        romanise(("q",))


def test_an_empty_syllable_has_no_romanised_form():
    with pytest.raises(ValueError, match="no sounds"):
        romanise(())


def test_no_syllable_of_the_table_rows_is_empty():
    for syllables, greek, _, _ in ROWS:
        flags = greek if isinstance(greek, tuple) else (greek,) * len(syllables)
        assert all(word_sounds(syllables, flags)), syllables


# (syllables, Greek flags, each letter with its sounds) worked by hand from RULES.md.
LETTER_ROWS = [
    # rule 10 (ⲑ after ⲥ is t), rule 16 (jinkim ⲥ̀ has an e), rule 4 (ⲓ after ⲟ is j)
    (("ⲡⲓ", "ⲥ̀", "ⲑⲟⲓ"), (False,) * 3,
     [("ⲡ", "p"), ("ⲓ", "i"), ("ⲥ", "e s"), ("ⲑ", "t"), ("ⲟ", "o"), ("ⲓ", "j")]),
    # ϯ is t i (14); ⲑ after ϯ is θ (10); the jinkim vowel ⲟ̀ has no e (16)
    (("ϯ", "ⲑⲉ", "ⲟ̀", "ⲧⲟ", "ⲕⲟⲥ"), (False, True, True, True, True),
     [("ϯ", "t i"), ("ⲑ", "θ"), ("ⲉ", "e"), ("ⲟ", "o"), ("ⲧ", "t"), ("ⲟ", "o"),
      ("ⲕ", "k"), ("ⲟ", "o"), ("ⲥ", "s")]),
    # ⲩ after ⲉ is v (6); a jinkim ⲓ after it is still the vowel i (4)
    (("ⲙⲉ", "ⲩⲓ̀"), (False, False), [("ⲙ", "m"), ("ⲉ", "e"), ("ⲩ", "v"), ("ⲓ", "i")]),
    # ⲟⲩ is one entry; between ⲑ and ⲁ it is o with a w (5, 17)
    (("ⲉ", "ⲑⲟⲩ", "ⲁⲃ"), (False,) * 3,
     [("ⲉ", "e"), ("ⲑ", "θ"), ("ⲟⲩ", "o w"), ("ⲁ", "a"), ("ⲃ", "b")]),
    # the silent ⲓ after ⲏ has no sounds (4)
    (("ⲙ̀", "ⲙⲏⲓ"), (False, False), [("ⲙ", "e m"), ("ⲙ", "m"), ("ⲏ", "i"), ("ⲓ", "")]),
    # ⲟⲩ before a consonant is u; at the start before a vowel it is a bare o (5)
    (("ⲟⲩⲛ",), (False,), [("ⲟⲩ", "u"), ("ⲛ", "n")]),
    (("ⲟⲩ", "ⲁⲛ"), (False, False), [("ⲟⲩ", "o"), ("ⲁ", "a"), ("ⲛ", "n")]),
    # capitals are lowercased
    (("Ⲟⲩ",), (False,), [("ⲟⲩ", "u")]),
]


@pytest.mark.parametrize(
    ("syllables", "greek", "expected"), LETTER_ROWS, ids=["".join(r[0]) for r in LETTER_ROWS]
)
def test_letter_sounds(syllables, greek, expected):
    assert letter_sounds(syllables, greek) == tuple((letter, tuple(s.split())) for letter, s in expected)


@pytest.mark.parametrize(("syllables", "greek", "expected"), rows())
def test_letter_sounds_agree_with_word_sounds(syllables, greek, expected):
    # a pin on agreement, not a value
    joined = [sound for _, sounds in letter_sounds(syllables, greek) for sound in sounds]
    assert joined == [sound for syllable in word_sounds(syllables, greek) for sound in syllable]
