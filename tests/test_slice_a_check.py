"""The syllable check: every prepared syllable sits once, in order, under its lyric."""

import unicodedata

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.notation import parse_hymn, render_hymn
from hymnstring.slice_a.check import SyllableCheck, check_syllables

STRING = "p1 ltr: <-ϩ>ⲁ:2 ⲃⲉ:2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"
TEXTS = ["ϩⲁ", "ⲃⲉ", "ⲧⲛ"]
SILENT = {0: (0, "ϩ")}  # syllable -> (position, letter)
ADDED = {2: (1, "ⲉ")}


def prepared(texts=TEXTS, split=(2, 1)):
    syllables, lines, first = [], [], 0
    for i, t in enumerate(texts):
        syllables.append({"index": i, "text": t, "word_index": i, "is_greek": False, "implied_vowel": None})
    for k, n in enumerate(split):
        lines.append({"index": k, "verse_index": 0, "text": "x", "first_syllable": first,
                      "last_syllable": first + n - 1, "repeat_of": None})
        first += n
    return PreparedText.model_validate(
        {"fingerprint": "t", "tradition": "greco_bohairic", "syllables": syllables, "lines": lines}
    )


def flag(pair):
    position, letter = pair
    return [{"position": position, "letter": letter}]


def sounds(count=3, silent=SILENT, added=ADDED):
    return Sounds.model_validate(
        {
            "tradition": "greco_bohairic",
            "syllables": [
                {"syllable_index": i, "sounds": ["a"], "romanised": "a",
                 "silent": flag(silent[i]) if i in silent else [],
                 "added": flag(added[i]) if i in added else []}
                for i in range(count)
            ],
        }
    )


def page(string=STRING):
    return render_hymn(parse_hymn(string))


def test_a_matching_page_passes():
    result = check_syllables(page(), prepared(), sounds())
    assert result.ok, result.problems
    assert result.syllables_checked == 3
    assert result.to_json()["ok"] is True


def test_a_missing_lyric_fails_naming_the_syllable():
    result = check_syllables(page("p1 ltr: <-ϩ>ⲁ:2 2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"), prepared(), sounds())
    assert not result.ok
    assert any("syllable 1" in p for p in result.problems)


def test_an_extra_lyric_fails():
    result = check_syllables(page(STRING + " ⲕⲁ:2"), prepared(), sounds())
    assert not result.ok


def test_two_swapped_syllables_fail_both():
    swapped = "p1 ltr: ⲃⲉ:2 <-ϩ>ⲁ:2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"
    result = check_syllables(page(swapped), prepared(), sounds())
    assert not result.ok
    assert any("syllable 0" in p for p in result.problems)
    assert any("syllable 1" in p for p in result.problems)


def test_a_vowel_label_is_not_a_syllable():
    result = check_syllables(page("p1 ltr: <-ϩ>ⲁ:2 (ⲁ):1 ⲃⲉ:2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"), prepared(), sounds())
    assert result.ok, result.problems
    assert result.syllables_checked == 3


def test_page_text_split_into_decomposed_chunks_still_equals_the_nfc_syllable():
    # Coptic letters have no precomposed form and parse_hymn rejects non-NFC lyrics, so this
    # only covers the check's own NFC comparison of ⲛ + combining jinkim; it is not an NFD-input test.
    jinkim = "ⲛ̀"
    nfd = unicodedata.normalize("NFD", "ⲃⲉⲛ̀")
    string = f"p1 ltr: ⲁ:2 {nfd}:2"
    text = prepared(["ⲁ", unicodedata.normalize("NFC", "ⲃⲉⲛ̀")], split=(2,))
    assert jinkim  # the mark is a combining one
    result = check_syllables(page(string), text, sounds(2, {}, {}))
    assert result.ok, result.problems


def test_an_added_letter_at_the_wrong_position_fails_naming_the_syllable():
    for string in ("p1 ltr: <-ϩ>ⲁ:2 ⲃⲉ:2\np2 ltr: ⲧⲛ<+ⲉ>:2", "p1 ltr: <-ϩ>ⲁ:2 ⲃⲉ:2\np2 ltr: <+ⲉ>ⲧⲛ:2"):
        result = check_syllables(page(string), prepared(), sounds())
        assert not result.ok
        assert any("syllable 2" in p for p in result.problems)


def test_added_letter_right_after_first_letter_passes_and_others_fail():
    texts = ["ⲡⲉ"]
    snd = sounds(1, {}, {0: (1, "ⲛ")})
    assert check_syllables(page("p1 ltr: ⲡ<+ⲛ>ⲉ:2"), prepared(texts, (1,)), snd).ok
    for string in ("p1 ltr: ⲡⲉ<+ⲛ>:2", "p1 ltr: <+ⲛ>ⲡⲉ:2"):
        result = check_syllables(page(string), prepared(texts, (1,)), snd)
        assert not result.ok and any("syllable 0" in p for p in result.problems)


def test_a_silent_letter_position_is_told_apart_for_a_repeated_letter():
    texts = ["ⲁⲁ"]
    first = sounds(1, {0: (0, "ⲁ")}, {})
    assert check_syllables(page("p1 ltr: <-ⲁ>ⲁ:2"), prepared(texts, (1,)), first).ok
    assert not check_syllables(page("p1 ltr: ⲁ<-ⲁ>:2"), prepared(texts, (1,)), first).ok
    second = sounds(1, {0: (1, "ⲁ")}, {})
    assert check_syllables(page("p1 ltr: ⲁ<-ⲁ>:2"), prepared(texts, (1,)), second).ok
    assert not check_syllables(page("p1 ltr: <-ⲁ>ⲁ:2"), prepared(texts, (1,)), second).ok


def test_a_syllable_with_no_sounds_entry_is_a_problem():
    snd = sounds(2, SILENT, {})  # sounds stop short of syllable 2; the contract forbids gaps
    result = check_syllables(page(), prepared(), snd)
    assert not result.ok
    assert any("sounds has no entry for syllable 2" in p for p in result.problems)


def test_an_rtl_phrase_passes_and_x_decreases():
    string = "p1 rtl: <-ϩ>ⲁ:2 ⲃⲉ:2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"
    html = page(string)
    assert 'dir="rtl"' in html
    result = check_syllables(html, prepared(), sounds())
    assert result.ok, result.problems
    # an ltr page read as rtl has x increasing: the check must catch it
    bad = html.replace('<figure dir="rtl">', "<figure>")
    assert not check_syllables(bad, prepared(), sounds()).ok


def test_a_phrase_with_the_wrong_lyric_count_fails_naming_the_phrase():
    result = check_syllables(page(), prepared(split=(1, 2)), sounds())
    assert not result.ok
    assert any("phrase 0" in p for p in result.problems)


def test_a_silent_letter_that_sounds_do_not_flag_fails():
    result = check_syllables(page(), prepared(), sounds(silent={}))
    assert not result.ok
    assert any("syllable 0" in p for p in result.problems)
