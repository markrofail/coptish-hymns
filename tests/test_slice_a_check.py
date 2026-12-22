"""The syllable check: every prepared syllable sits once, in order, under its lyric."""

import unicodedata

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.notation import parse_hymn, render_hymn
from hymnstring.slice_a.check import SyllableCheck, check_syllables

STRING = "p1 ltr: <-ϩ>ⲁ:2 ⲃⲉ:2\np2 ltr: ⲧ<+ⲉ>ⲛ:2"
TEXTS = ["ϩⲁ", "ⲃⲉ", "ⲧⲛ"]
SILENT = {0: "ϩ"}
ADDED = {2: "ⲉ"}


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


def flag(letter):
    return [{"position": 0, "letter": letter}]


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


def test_nfd_page_text_equals_nfc_syllable():
    jinkim = "ⲛ̀"
    nfd = unicodedata.normalize("NFD", "ⲃⲉⲛ̀")
    string = f"p1 ltr: ⲁ:2 {nfd}:2"
    text = prepared(["ⲁ", unicodedata.normalize("NFC", "ⲃⲉⲛ̀")], split=(2,))
    assert jinkim  # the mark is a combining one
    result = check_syllables(page(string), text, sounds(2, {}, {}))
    assert result.ok, result.problems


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
