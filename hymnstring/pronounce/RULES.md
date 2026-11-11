# Pronunciation rules

**Status: draft, 2026-11-09.** Greco-Bohairic, as sung.

Source: tasbeha.org's page "Read the Coptic letters". It follows Shenouda Maher Ishak's *Saji Neman* and Sameh Younan's Bohairic grammar, and states the reading the Church has used since the 1850s reform.

The pronunciation node turns each syllable from text prep into the sounds sung, a romanised form for the aligner, and the letters written but not sung (gray) or sung but not written (red). Its output is `Sounds` in `hymnstring/contracts/text.py`. A rule table handles the regular letters. Claude corrects the exceptions the table can't know (rule 20).

## Sounds

1. Sounds are IPA, one list element per sound: `ʃ`, `tʃ` and `dʒ` are one element each, and `ks` and `ps` are two.
2. The vowels are a, e, i, o and u. The consonants are b v g ɣ ŋ ð d z k l m n p r s t θ f x ʃ h dʒ tʃ j w.

## Letters

Rules 3 to 15 read one word at a time, in lowercase, with jinkims set aside. "Before" and "after" mean the next and previous letter in the same word. A word's Greek flag comes from text prep.

3. Plain vowels: ⲁ a, ⲉ e, ⲏ i, ⲟ o, ⲱ o. ⲓ is i, but rule 4 makes some ⲓ a y.
4. ⲓ is j where text prep reads it as the consonant y (its rule 12); it then shares a syllable with the vowel after it: Ⲓⲁⲕⲱⲃ ya-kob, ⲛ̀Ⲓⲁⲕⲱⲃ en-ya-kob. It is also j when it joins the vowel before it into one syllable (text prep's rule 16): ⲁⲓ a j, ⲟⲓ o j, ⲱⲓ o j, ⲉⲓ e j, even with a vowel after it, as in ⲁⲓⲉⲣⲉ̀ⲡⲓⲑⲩⲙⲓⲛ ay-e-re-pi-thi-min. After ⲏ it is silent: ⲏⲓ is just i, as in ⲙ̀ⲙⲏⲓ em-mee and ⲛⲏⲓ nee.
5. ⲟⲩ is u. Inside a word before a vowel other than ⲓ, it is o, and a w opens the next syllable: ⲉⲑⲟⲩⲁⲃ e-tho-wab. Names follow it too: Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ em-ma-no-wil. At the start of a word before a vowel other than ⲓ it is a short o with no w (ⲟⲩⲱϣⲧ o-osht, ⲟⲩⲟⲛ o-on), except in ⲟⲩⲟϩ and ⲟⲩⲁⲓ, which take the w. Before ⲓ it stays u: ⲙⲟⲩⲓ mou-i, ⲁⲗⲗⲏⲗⲟⲩⲓⲁ al-lee-lou-i-a. In ⲛⲟⲩϯ, 'God', ending a word, the ⲟⲩ is o: ⲫ̀ⲛⲟⲩϯ ef-no-ti, ⲡⲉⲛⲛⲟⲩϯ pen-no-ti. Names ending in it keep u (ϣⲉⲛⲟⲩϯ she-nu-ti, from rule 20), and so does ⲙⲟⲩϯ, 'call'.
6. ⲩ is i, except right after ⲁ, ⲉ or ⲏ, where it is v: ⲉⲩⲁⲅⲅⲉⲗⲓⲟⲛ e-van-ge-li-on.
7. ⲃ is v: ⲛⲓⲃⲉⲛ ni-ven, ⲉ̀ⲃⲟⲗ e-vol. It is b when doubled, at the end of a word, or in a name (rule 20): ϩⲱⲃ hob, ⲉⲑⲟⲩⲁⲃ ethowab.
8. ⲅ is g before ⲉ ⲏ ⲓ ⲩ; ɣ before ⲁ ⲟ ⲱ, before a consonant, or at the end of a word; and ŋ before ⲅ ⲕ ⲭ ⲝ: ⲁⲅⲅⲉⲗⲟⲥ aŋ-ge-los.
9. ⲇ is ð, as in "then". It is d in a name (rule 20).
10. ⲑ is θ, as in "think". It is t after ⲥ or ϣ: ⲡⲓⲥ̀ⲑⲟⲓⲛⲟⲩϥⲓ.
11. ⲭ depends on the word. In a Greek word it is x, or ʃ before ⲉ ⲏ ⲓ ⲩ: Ⲭⲉⲣⲉ she-re, ⲯⲩⲭⲏ psi-shee, ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ pi-ekh-ris-tos. In a Coptic word it is k: ⲉ̀ⲡ̀ⲭⲱ e-ep-ko.
12. ϫ is dʒ before ⲉ ⲏ ⲓ ⲩ, and g otherwise: ⲉ̀ϫⲱⲛ e-gon.
13. ϭ is tʃ, except in ϭⲟⲓⲥ, "Lord", where it is ʃ: ⲡⲉⲛϭⲟⲓⲥ pen-shois.
14. ϯ is t then i.
15. The rest have one sound each: ⲍ z, ⲕ k, ⲗ l, ⲙ m, ⲛ n, ⲝ k s, ⲡ p, ⲣ r, ⲥ s, even before ⲙ (ⲥ̀ⲙⲟⲩ es-mu), ⲧ t, ⲫ f, ⲯ p s, ϣ ʃ, ϥ f, ϧ x, ϩ h.

## Syllables and marks

16. A consonant with a jinkim is sung with an e before it, so its syllable's sounds start with e. That is text prep's implied vowel; it isn't an added letter.
17. A syllable's sounds are its letters' sounds in order. The exception is the w of rule 5, which comes first in the next syllable.

## Romanised form

18. The romanised form is what the aligner reads: lowercase a to z, and the apostrophe, nothing else. Each sound maps to letters:
    - a e i o u, and b d f g h k l m n p r s t v w z, stay as they are;
    - j becomes y, ŋ becomes n, ɣ becomes gh, x becomes kh, ʃ becomes sh, θ and ð both become th, tʃ becomes ch, and dʒ becomes j.

    A syllable's romanised form is its sounds' letters run together, so ⲡⲉⲛϭⲟⲓⲥ's syllables are `pen` and `shoys`.

## Gray and red letters

19. A letter written but not sung is gray (`silent`). A sound sung but not written is red (`added`). Neither comes from the letter rules: rule 4's silent ⲓ in ⲏⲓ is a spelling, not a gray letter. Gray and red letters come only from rule 20, for the words where a cantor would mark them.

## Exceptions, from Claude

20. Claude reads each word on its own, one request per distinct word, with its rule-table sounds, and returns a correction only where it is confident the table is wrong for this word as sung in Greco-Bohairic. Asking word by word means a word reads the same in every hymn, whatever words surround it. A word is asked in lowercase, so a capital at the start of a line doesn't make it a different word. Corrections cover:
    - names, which take b for ⲃ and d for ⲇ, and other name-specific readings;
    - Greek words whose reading differs from rules 3 to 15;
    - words with gray or red letters;
    - any other word-specific sound.

    Each correction gives the whole word's sounds by syllable, any gray or red letters by position, and a one-line reason. Words it returns no correction for keep the table's sounds.

## Open questions

tasbeha.org stood in for the cantor's check, at the owner's direction (2026-11-11).

Settled by tasbeha.org:

- ⲥ before ⲙ is s, which overrules the books' z;
- ⲛⲟⲩϯ is no;
- Emmanuel follows rule 5;
- no e before ⲯ (tapsishee, psishee, aripsalin);
- ⲉⲓ is e then y (enrefmei, pierfei, enowerfei).

Still open:

- ⲙⲉ̀ⲓ: no example on tasbeha.org.
- Ⲇⲟⲝⲁ's syllable break: the English letters write thoksa 62 times, which doesn't show it. tho-ksa stays, as Greek divides.

The books settle three earlier questions: ⲃ before a consonant is v, except in names (ⲧⲱⲃϩ tovh, 59 to 1); ϫⲉ is je; and Greek ⲭ between vowels is ʃ (ⲯⲩⲭⲏ psi-shi). The books read rule 15's ⲥ before ⲙ as z (ⲥ̀ⲙⲟⲩ ez-mu, 92% of 85+ cases; Greek does the same, kozmos), but tasbeha.org's recordings overrule them: it is s. Source: the printed Psalmody and St Basil (Arabic and Latin spellings), checked by the owner, 2026-11-10.
