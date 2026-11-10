import pytest

from hymnstring.contracts.text import Line, PreparedText, Sounds, Syllable, SyllableSound
from hymnstring.pronounce import word_sounds
from hymnstring.pronounce.check import OUTCOMES, CheckWord, Score, _covers, _Word, pick_words, score
from hymnstring.text.words import JINKIM


def build(words, sounds_by_word=None, greek=()):
    """Words are lists of syllable texts. Each syllable's sounds default to its letters."""
    syllables, sounds = [], []
    for word_index, word in enumerate(words):
        for text in word:
            index = len(syllables)
            syllables.append(
                Syllable(index=index, text=text, word_index=word_index, is_greek=word_index in greek, implied_vowel=None)
            )
            given = (sounds_by_word or {}).get(text, ("a",))
            sounds.append(
                SyllableSound(syllable_index=index, sounds=tuple(given), romanised="a", silent=(), added=())
            )
    line = Line(index=0, verse_index=0, text=" ".join("".join(w) for w in words),
                first_syllable=0, last_syllable=len(syllables) - 1, repeat_of=None)
    text = PreparedText(fingerprint="f", tradition="greco_bohairic", syllables=tuple(syllables), lines=(line,))
    return text, Sounds(tradition="greco_bohairic", syllables=tuple(sounds))


def picked(words, **kw):
    text, sounds = build(words, kw.pop("sounds_by_word", None), kw.pop("greek", ()))
    return pick_words([text], [sounds], kw.pop("reasons", {}), **kw)


def names(result):
    return [w.word for w in result]


def test_corrected_words_come_first_with_reasons():
    result = picked([["ⲁ"], ["ⲉ", "ⲉ"], ["ⲟ"]], reasons={"ⲟ": "because"}, n=3)
    assert names(result) == ["ⲟ", "ⲁ", "ⲉⲉ"]
    assert result[0].corrected and result[0].reason == "because"
    assert not result[1].corrected and result[1].reason is None


def test_word_fields():
    result = picked([["ⲁ", "ⲃ"]], sounds_by_word={"ⲁ": ("a",), "ⲃ": ("b", "a")})
    assert result == (CheckWord("ⲁⲃ", ("ⲁ", "ⲃ"), (("a",), ("b", "a")), "a-a", False, None),)


def test_each_outcome_gets_its_first_word():
    words = [["ⲁ"], ["ⲅⲉ"], ["ⲅⲉⲅⲉ"], ["ⲅⲁ"], ["ⲅⲅⲉ"]]
    # ⲅ is g before ⲉ and ɣ before ⲁ; the first word with g is ⲅⲉ and the first with ɣ is ⲅⲁ
    assert names(picked(words, n=2)) == ["ⲅⲉ", "ⲅⲁ"]


def test_outcomes_are_picked_before_filler():
    words = [["ⲁ"], ["ⲉ"], ["ⲅⲉ"], ["ⲅⲁ"]]
    assert names(picked(words, n=2)) == ["ⲅⲉ", "ⲅⲁ"]


def test_missing_outcome_skipped():
    assert names(picked([["ⲁ"], ["ⲉ"]], n=5)) == ["ⲁ", "ⲉ"]


def test_upsilon_inside_ou_does_not_count():
    for sound in ("v", "i"):
        assert not _covers(entry(("ⲟⲩ",)), ("ⲩ", sound))
        assert not _covers(entry(("ⲉ", "ⲑⲟⲩ", "ⲁⲃ")), ("ⲩ", sound))


def test_ou_and_hi_sequences_and_case():
    # ⲏⲓ comes before ⲟⲩ in the outcome order; Ⲟⲩ is read as ⲟⲩ
    assert names(picked([["ⲁ"], ["Ⲟⲩ"], ["ⲏⲓ"]], n=2)) == ["ⲏⲓ", "Ⲟⲩ"]


def test_jinkim_and_greek_words():
    jin = "ⲉ" + JINKIM
    result = picked([["ⲁ"], ["ⲉ"], [jin], ["ⲟ"]], greek={3}, n=3)
    assert names(result) == [jin, "ⲟ", "ⲁ"]


def test_distinct_deterministic_and_capped():
    words = [["ⲁ"], ["ⲁ"], ["ⲉ"], ["ⲉ"], ["ⲟ"]]
    first = picked(words, n=2)
    assert first == picked(words, n=2)
    assert names(first) == ["ⲁ", "ⲉ"]
    assert names(picked(words, n=200)) == ["ⲁ", "ⲉ", "ⲟ"]
    assert len(set(names(picked(words, n=200)))) == 3


def test_words_across_texts_in_order():
    t1, s1 = build([["ⲁ"]])
    t2, s2 = build([["ⲉ"], ["ⲁ"]])
    assert names(pick_words([t1, t2], [s1, s2], {})) == ["ⲁ", "ⲉ"]


def test_first_to_appear_among_several():
    assert names(picked([["ⲅⲉ"], ["ⲅⲏ"]], n=1)) == ["ⲅⲉ"]


def test_corrected_word_does_not_cover_an_outcome():
    result = picked([["ⲅⲉ"], ["ⲅⲏ"]], reasons={"ⲅⲉ": "r"}, n=2)
    assert names(result) == ["ⲅⲉ", "ⲅⲏ"]
    assert [w.corrected for w in result] == [True, False]


def test_corrected_jinkim_and_greek_words_do_not_count():
    jin = "ⲉ" + JINKIM
    result = picked([[jin], ["ⲁ"], [jin + "ⲛ"]], greek={0}, reasons={jin: "r"}, n=2)
    assert names(result) == [jin, jin + "ⲛ"]


def test_more_corrected_than_n():
    reasons = {"ⲁ": "1", "ⲉ": "2", "ⲟ": "3"}
    assert names(picked([["ⲁ"], ["ⲉ"], ["ⲟ"]], reasons=reasons, n=2)) == ["ⲁ", "ⲉ"]


def test_recurring_word_keeps_first_sounds():
    t1, s1 = build([["ⲃ"]], {"ⲃ": ("b",)})
    t2, s2 = build([["ⲃ"]], {"ⲃ": ("v",)})
    (word,) = pick_words([t1, t2], [s1, s2], {})
    assert word.sounds == (("b",),)


def test_reason_for_unknown_word_ignored():
    assert names(picked([["ⲁ"]], reasons={"ⲉ": "r"})) == ["ⲁ"]


def entry(syllables, greek=False):
    """A _Word as text prep and the table would give it."""
    flags = (greek,) * len(syllables)
    sounds = word_sounds(syllables, flags)
    return _Word("".join(syllables), syllables, sounds, ("a",) * len(syllables), flags)


# One real word per outcome, each worked by hand from RULES.md: (syllables, Greek, letters, sound).
OUTCOME_WORDS = [
    (("ⲓⲁ",), False, "ⲓ", "j"),            # rule 4
    (("ⲡⲓ",), False, "ⲓ", "i"),
    (("ⲙⲏⲓ",), False, "ⲏⲓ", "i"),         # rule 4: ⲓ after ⲏ is silent, the ⲏ is i
    (("ⲟⲩⲛ",), False, "ⲟⲩ", "u"),         # rule 5
    (("ⲛⲟⲩⲁ",), False, "ⲟⲩ", "w"),        # rule 5: o + w inside a word
    (("ⲉⲩⲁ",), False, "ⲩ", "v"),          # rule 6: ⲩ after ⲉ
    (("ⲛⲩ",), False, "ⲩ", "i"),
    (("ⲁⲃ",), False, "ⲃ", "b"),           # rule 7: ⲃ at the end
    (("ⲃⲉ",), False, "ⲃ", "v"),
    (("ⲅⲉ",), False, "ⲅ", "g"),           # rule 8
    (("ⲅⲁ",), False, "ⲅ", "ɣ"),
    (("ⲅⲅ",), False, "ⲅ", "ŋ"),
    (("ⲇⲁ",), False, "ⲇ", "ð"),           # rule 9
    (("ⲑⲁ",), False, "ⲑ", "θ"),           # rule 10
    (("ⲥⲑ",), False, "ⲑ", "t"),
    (("ⲭⲁ",), True, "ⲭ", "x"),            # rule 11: Greek
    (("ⲭⲉ",), True, "ⲭ", "ʃ"),
    (("ⲭⲱ",), False, "ⲭ", "k"),
    (("ϫⲉ",), False, "ϫ", "dʒ"),          # rule 12
    (("ϫⲱ",), False, "ϫ", "g"),
    (("ϭⲁ",), False, "ϭ", "tʃ"),          # rule 13
    (("ϭⲟⲓⲥ",), False, "ϭ", "ʃ"),
]


def test_outcome_table_is_the_agreed_twenty_two():
    assert [(letter, sound) for _, _, letter, sound in OUTCOME_WORDS] == list(OUTCOMES)


@pytest.mark.parametrize(("syllables", "greek", "letter", "sound"), OUTCOME_WORDS)
def test_each_outcome_is_covered_by_its_word(syllables, greek, letter, sound):
    assert _covers(entry(syllables, greek), (letter, sound))
    # and it is what pick_words reaches for when only one word fits
    word = "".join(syllables)
    text, sounds = build([["ⲁ"], list(syllables)], greek={1} if greek else ())
    assert names(pick_words([text], [sounds], {}, n=1)) == [word]


def test_a_word_where_the_sound_comes_from_another_letter_does_not_cover():
    # ϯⲑⲉⲟ̀ⲧⲟⲕⲟⲥ: its ⲑ is θ; the t is from ϯ and ⲧ
    theotokos = entry(("ϯ", "ⲑⲉ", "ⲟ̀", "ⲧⲟ", "ⲕⲟⲥ"), True)
    assert not _covers(theotokos, ("ⲑ", "t"))
    assert _covers(theotokos, ("ⲑ", "θ"))
    assert _covers(entry(("ⲡⲓ", "ⲥ̀", "ⲑⲟⲓ")), ("ⲑ", "t"))
    # ⲙⲉⲩⲓ̀: its ⲩ is v; the i is from ⲓ
    assert not _covers(entry(("ⲙⲉ", "ⲩⲓ̀")), ("ⲩ", "i"))
    assert _covers(entry(("ⲙⲉ", "ⲩⲓ̀")), ("ⲩ", "v"))
    assert _covers(entry(("ⲯⲩ", "ⲭⲏ"), True), ("ⲩ", "i"))


def test_hi_needs_an_hi_followed_by_an_iota():
    assert _covers(entry(("ⲙ̀", "ⲙⲏⲓ")), ("ⲏⲓ", "i"))
    assert not _covers(entry(("ⲙⲏ",)), ("ⲏⲓ", "i"))      # an ⲏ with no ⲓ after it
    assert not _covers(entry(("ⲡⲓ", "ⲏ")), ("ⲏⲓ", "i"))   # an ⲓ before the ⲏ


def test_a_word_that_only_borrows_the_sound_does_not_stand_in_for_it():
    # ϯⲑⲉⲟ̀ⲧⲟⲕⲟⲥ covers ⲑ θ and nothing before it; its t is not the ⲑ's, so ⲥⲑⲁ is still needed for ⲑ t,
    # ahead of the filler ⲁ
    words = [["ϯ", "ⲑⲉ", "ⲟ̀", "ⲧⲟ", "ⲕⲟⲥ"], ["ⲁ"], ["ⲥⲑⲁ"]]
    text, sounds = build(words, greek={0})
    assert names(pick_words([text], [sounds], {}, n=2)) == ["ϯⲑⲉⲟ̀ⲧⲟⲕⲟⲥ", "ⲥⲑⲁ"]


def test_pisthoi_is_picked_for_the_t_of_theta():
    # the brief's pair: ⲡⲓⲥ̀ⲑⲟⲓ is picked (it also covers ⲓ i, which comes earlier, so this does not
    # show the fix alone; the test above does). ϯⲑⲉⲟ̀ⲧⲟⲕⲟⲥ covers ⲑ θ, so the pair is ordered for ⲑ t only.
    words = [["ϯ", "ⲑⲉ", "ⲟ̀", "ⲧⲟ", "ⲕⲟⲥ"], ["ⲡⲓ", "ⲥ̀", "ⲑⲟⲓ"]]
    text, sounds = build(words, greek={0})
    assert names(pick_words([text], [sounds], {}, n=1)) == ["ⲡⲓⲥ̀ⲑⲟⲓ"]


WORDS = [CheckWord(w, (w,), (("a",),), "a", False, None) for w in ("ⲁ", "ⲃ", "ⲅ", "ⲇ")]


def test_score_counts():
    answers = {
        "ⲁ": {"verdict": "right", "correction": ""},
        "ⲃ": {"verdict": "wrong", "correction": "x"},
        "ⲅ": {"verdict": "unsure", "correction": ""},
        "ⲱ": {"verdict": "wrong", "correction": ""},
    }
    assert score(WORDS, answers) == Score(checked=2, matched=1, rate=0.5, wrong=("ⲃ",))


def test_score_nothing_checked():
    assert score(WORDS, {}) == Score(checked=0, matched=0, rate=None, wrong=())


def test_score_bad_verdict():
    with pytest.raises(ValueError, match="ⲁ"):
        score(WORDS, {"ⲁ": {"verdict": "maybe"}})


def test_hi_is_not_covered_when_the_iota_after_it_is_sung():
    # text prep splits ⲛⲏ | ⲓ̀: the ⲓ starts its own syllable and is sung, so the ⲏ's i is not rule 4's
    sung = entry(("ⲛⲏ", "ⲓ̀"))
    assert sung.sounds == (("n", "i"), ("i",))
    assert not _covers(sung, ("ⲏⲓ", "i"))
