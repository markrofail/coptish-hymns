"""Finds where the Greek part of a word starts, after its Coptic prefixes (rules 23 and 24)."""

from itertools import accumulate

from hymnstring.text.words import LETTER_AND_MARKS

# Short Greek words (rule 23) that share letters with Coptic words, as ⲱ does in ⲁⲩⲱ and ⲥⲓ in ⲁⲩⲥⲓ.
# They match only with no prefix.
WHOLE_WORD_ONLY = frozenset({"ⲱ", "ⲥⲓ", "ⲇⲉ", "ⲁⲓ"})

# Greek words, and the Hebrew ones that came through the Greek liturgy, in lowercase without marks (rule 23).
# A word is listed in each form it takes, such as ⲁⲅⲓⲟⲥ, ⲁⲅⲓⲁ and ⲁⲅⲓⲱ. A form is never derived by stripping an
# ending, so a Greek stem with a Coptic ending is listed as it stands (ⲁⲩⲗⲏⲟⲩ).
GREEK_WORDS = frozenset(
    form
    for forms in (
        "ⲅⲁⲣ",  # for
        "ⲇⲉ",  # and, but
        "ⲁⲗⲗⲁ",  # but
        "ⲕⲁⲧⲁ",  # according to
        "ⲡⲁⲗⲓⲛ",  # again
        "ϩⲟⲡⲱⲥ",  # so that
        "ϩⲓⲛⲁ",  # in order that
        "ⲁⲙⲏⲛ",  # amen
        "ⲁⲗⲗⲏⲗⲟⲩⲓⲁ",  # hallelujah
        "ⲱⲥⲁⲛⲛⲁ",  # hosanna
        "ⲥⲁⲃⲁⲱⲑ",  # Sabaoth
        "ⲡⲁⲥⲭⲁ",  # Passover
        "ⲭⲉⲣⲟⲩⲃⲓⲙ ⲥⲉⲣⲁⲫⲓⲙ",  # cherubim, seraphim
        "ⲱ",  # the vocative
        "ⲭⲣⲓⲥⲧⲟⲥ",  # Christ
        "ⲥⲱⲧⲏⲣ",  # Saviour
        "ⲕⲩⲣⲓⲉ ⲕⲩⲣⲓⲟⲥ",  # Lord
        "ⲉⲗⲉⲏⲥⲟⲛ",  # have mercy
        "ⲑⲉⲟⲧⲟⲕⲟⲥ",  # Mother of God
        "ⲡⲁⲣⲑⲉⲛⲟⲥ",  # virgin
        "ⲁⲅⲅⲉⲗⲟⲥ ⲁⲣⲭⲁⲅⲅⲉⲗⲟⲥ",  # angel, archangel
        "ⲁⲡⲟⲥⲧⲟⲗⲟⲥ ⲡⲣⲟⲫⲏⲧⲏⲥ ⲙⲁⲣⲧⲩⲣⲟⲥ ⲉⲩⲁⲅⲅⲉⲗⲓⲥⲧⲏⲥ",  # apostle, prophet, martyr, evangelist
        "ⲡⲁⲧⲣⲓⲁⲣⲭⲏⲥ ⲉⲡⲓⲥⲕⲟⲡⲟⲥ ⲇⲓⲁⲕⲱⲛ ⲙⲟⲛⲁⲭⲟⲥ",  # patriarch, bishop, deacon, monk
        "ⲡⲣⲟⲥⲧⲁⲧⲏⲥ",  # protector
        "ⲃⲁⲥⲓⲗⲉⲩⲥ ⲇⲉⲥⲡⲟⲧⲏⲥ ⲕⲣⲓⲧⲏⲥ ⲁⲣⲭⲱⲛ",  # king, master, judge, ruler
        "ⲫⲓⲗⲁⲛⲑⲣⲱⲡⲟⲥ",  # lover of mankind
        "ⲙⲟⲛⲟⲅⲉⲛⲏⲥ",  # only-begotten
        "ⲟⲣⲑⲟⲇⲟⲝⲟⲥ",  # orthodox
        "ⲁⲅⲁⲑⲟⲥ ⲁⲅⲁⲑⲟⲛ",  # good
        "ⲁⲅⲓⲟⲥ ⲁⲅⲓⲁ ⲁⲅⲓⲱ ⲁⲅⲓⲟⲛ ⲁⲅⲓⲟⲩ",  # holy
        "ⲁⲗⲏⲑⲓⲛⲟⲥ ⲁⲗⲏⲑⲓⲛⲏ ⲁⲗⲏⲑⲓⲛⲟⲛ ⲁⲗⲏⲑⲱⲥ",  # true, truly
        "ⲁⲝⲓⲟⲥ ⲁⲝⲓⲱⲙⲁ",  # worthy, dignity
        "ⲯⲩⲭⲏ",  # soul
        "ⲡⲛⲉⲩⲙⲁ ⲡⲛⲉⲩⲙⲁⲧⲓ ⲡⲛⲉⲩⲙⲁⲧⲟⲥ",  # spirit
        "ⲥⲱⲙⲁ ⲥⲁⲣⲝ",  # body, flesh
        "ⲕⲟⲥⲙⲟⲥ",  # world
        "ⲥⲧⲁⲩⲣⲟⲥ",  # cross
        "ⲉⲕⲕⲗⲏⲥⲓⲁ ⲕⲁⲑⲟⲗⲓⲕⲏ ⲁⲡⲟⲥⲧⲟⲗⲓⲕⲏ ⲥⲩⲛⲁⲅⲱⲅⲏ",  # church, catholic, apostolic, synagogue
        "ⲁⲅⲁⲡⲏ ⲉⲗⲡⲓⲥ ⲡⲓⲥⲧⲓⲥ",  # love, hope, faith
        "ⲡⲣⲟⲥⲉⲩⲭⲏ ⲡⲣⲉⲥⲃⲓⲁ",  # prayer, intercession
        "ⲃⲟⲏⲑⲟⲥ ⲃⲟⲏⲑⲓⲁ",  # helper, help
        "ⲉⲡⲓⲑⲩⲙⲓⲁ",  # desire
        "ⲙⲉⲧⲁⲛⲟⲓⲁ",  # repentance
        "ⲇⲟⲝⲁ ⲇⲟⲝⲟⲗⲟⲅⲓⲁ",  # glory, doxology
        "ⲇⲩⲛⲁⲙⲓⲥ ⲉⲝⲟⲩⲥⲓⲁ ⲥⲟⲫⲓⲁ",  # power, authority, wisdom
        "ⲙⲩⲥⲧⲏⲣⲓⲟⲛ ⲑⲩⲥⲓⲁ ⲑⲩⲥⲓⲁⲥⲧⲏⲣⲓⲟⲛ",  # mystery, sacrifice, altar
        "ⲡⲁⲣⲁⲇⲓⲥⲟⲥ",  # paradise
        "ⲛⲟⲙⲟⲥ ⲉⲛⲧⲟⲗⲏ ⲇⲓⲁⲑⲏⲕⲏ ⲅⲣⲁⲫⲏ",  # law, commandment, covenant, scripture
        "ⲡⲉⲧⲣⲁ ⲗⲁⲟⲥ ⲑⲣⲟⲛⲟⲥ",  # rock, people, throne
        "ⲅⲉⲛⲟⲥ ⲅⲉⲛⲉⲁ",  # race, generation
        "ⲧⲁⲅⲙⲁ ⲧⲣⲓⲁⲥ ⲫⲩⲥⲓⲥ",  # order, Trinity, nature
        "ⲁⲛⲁⲥⲧⲁⲥⲓⲥ ⲡⲉⲛⲧⲏⲕⲟⲥⲧⲏ ⲕⲩⲣⲓⲁⲕⲏ",  # resurrection, Pentecost, Sunday
        "ⲁⲣⲭⲏ",  # beginning
        "ⲁⲩⲗⲏ ⲁⲩⲗⲏⲟⲩ",  # court, courts
        "ⲉⲩⲁⲅⲅⲉⲗⲓⲟⲛ",  # gospel
        "ⲃⲟⲏⲑⲓⲛ ⲡⲣⲉⲥⲃⲉⲩⲓⲛ ⲉⲡⲓⲑⲩⲙⲓⲛ ⲙⲉⲧⲁⲛⲟⲓⲛ",  # to help, to intercede, to desire, to repent
        "ⲟⲙⲟⲗⲟⲅⲓⲛ ⲉⲩⲗⲟⲅⲓⲛ ⲇⲟⲝⲁⲍⲓⲛ ⲙⲁⲕⲁⲣⲓⲍⲓⲛ",  # to confess, to bless, to glorify, to call blessed
        "ⲡⲣⲉⲡⲓ",  # it is fitting
        "ⲏⲙⲁⲥ",  # us
        "ⲧⲟⲩⲥ",  # the (accusative plural)
        "ⲡⲁⲧⲣⲓ",  # to the Father
        "ⲩⲓⲱ",  # to the Son
        "ⲥⲱⲙⲁⲧⲓⲕⲱⲥ",  # bodily
        "ⲛⲟⲩⲥ",  # mind
        "ⲛⲩⲙⲫⲓⲛ",  # to be watchful (νήφειν)
        "ⲛⲩⲛ",  # now
        "ⲉⲱⲛⲁⲥ ⲉⲱⲛⲱⲛ",  # as written in the hymn, with the Greek article attached
        "ⲟⲙⲟⲛⲟⲅⲉⲛⲏⲥ",  # only-begotten, with the Greek article attached
        "ⲁⲓ",  # as written in the hymn; whole word only
        "ⲥⲓ",  # to you (σοι), as in "glory to you"
        "ⲫⲓⲗⲁⲛⲑⲣⲱⲡⲉ",  # lover of mankind, in the vocative
        "ⲭⲉⲣⲉ",  # hail
        "ϩⲓⲣⲏⲛⲏ",  # peace
    )
    for form in forms.split()
)

# The Coptic prefixes that may come before a Greek word, without marks. They stack, in any order.
PREFIXES = frozenset(
    prefix
    for prefixes in (
        "ⲡⲓ ⲛⲓ ϯ ⲡ ⲧ ⲫ ⲑ ⲛ",  # the definite articles
        "ⲟⲩ ϩⲉⲛ",  # the indefinite articles
        "ⲡⲁ ⲧⲁ ⲛⲁ ⲡⲉⲕ ⲧⲉⲕ ⲛⲉⲕ ⲡⲉϥ ⲧⲉϥ ⲛⲉϥ ⲡⲉⲥ ⲧⲉⲥ ⲛⲉⲥ",  # my, your, his, her
        "ⲡⲉⲛ ⲧⲉⲛ ⲛⲉⲛ ⲡⲉⲧⲉⲛ ⲧⲉⲧⲉⲛ ⲛⲉⲧⲉⲛ ⲡⲉⲩ ⲧⲉⲩ ⲛⲉⲩ",  # our, your (plural), their
        "ⲙ ⲛⲧⲉ ⲉ",  # of, to
        "ⲉⲧ",  # the relative
        "ⲉⲣ ⲁⲣⲓ",  # makes a verb of a Greek infinitive, and its imperative
        "ⲙⲉⲧ ⲣⲉϥ",  # make a noun
        "ⲁⲓ ⲁⲕ ⲁϥ ⲁⲥ ⲁⲛ ⲁⲩ",  # the perfect with its pronoun
        "ⲉⲓ ⲉⲕ ⲉϥ ⲉⲥ ⲉⲛ ⲉⲩ",  # the circumstantial with its pronoun
        "ⲛⲧⲉϥ ⲛⲧⲉⲕ ⲛⲧⲉⲥ ⲛⲧⲉⲛ ⲛⲧⲉⲩ",  # the conjunctive with its pronoun
    )
    for prefix in prefixes.split()
)


def greek_stem(word: str) -> int | None:
    """Where the Greek part of a word starts, or None if the word is not Greek (rules 23 and 24).

    The word has its abbreviation expanded. It is matched in lowercase with the jinkims left out, but the index
    counts them, so it is a position in the word as given. Prefixes are tried from the shortest sequence to the
    longest and the first that leaves a Greek word wins, which keeps ⲡ̀ⲣⲟⲥⲉⲩⲭⲏ whole. The Greek part runs from
    the index to the end of the word."""
    letters = LETTER_AND_MARKS.findall(word)
    bare = "".join(letter[0].lower() for letter in letters)
    starts = list(accumulate((len(letter) for letter in letters), initial=0))  # where each letter begins in the word
    reachable = [True] + [False] * len(bare)  # reachable[k]: the first k letters are a sequence of prefixes
    for k in range(len(bare)):
        if not reachable[k]:
            continue
        if bare[k:] in GREEK_WORDS and (k == 0 or bare[k:] not in WHOLE_WORD_ONLY):
            return starts[k]
        for end in range(k + 1, len(bare) + 1):
            if bare[k:end] in PREFIXES:
                reachable[end] = True
    return None
