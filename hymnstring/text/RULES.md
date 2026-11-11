# Text prep rules

**Status: draft, 2026-11-03.** Greco-Bohairic, as sung.

Sources:
- tasbeha.org's page "Read the Coptic letters", which follows Shenouda Maher Ishak's *Saji Neman* and Sameh Younan's Bohairic grammar.
- The word-by-word transliterations of the three hymns in `work/hymns/`.

Each example gives the Coptic and how it is sung, split into syllables.

Text prep turns a hymn's text into words, syllables, lines and verses. Its output is `PreparedText` in `hymnstring/contracts/text.py`.

## Reading the text

1. The text is normalised to NFC first.
2. Lines are separated by newlines. A blank line ends a stanza, which is a verse.
3. Letters come from the Coptic block, U+2C80 to U+2CFF, plus the seven letters ϣ ϥ ϧ ϩ ϫ ϭ ϯ at U+03E2 to U+03EF. Either case is allowed.
4. There are two marks, and each belongs to the letter before it:
   - the jinkim, U+0300 COMBINING GRAVE ACCENT;
   - the abbreviation overline, U+0305 COMBINING OVERLINE.
5. A word is a run of letters and their marks. Everything between words is dropped, including:
   - spaces;
   - punctuation such as `:` `.` `,` `;`;
   - the Coptic punctuation at U+2CF9 to U+2CFF;
   - the standalone `+` that opens the second half of a stanza.
6. Text prep refuses the text, naming the line and the character, when it meets any of these:
   - a letter from another script, such as Latin, Greek or Arabic, or a digit;
   - any other combining mark, or a mark with no letter before it;
   - an abbreviation that isn't in the table;
   - a word with nothing to sing (rule 21);
   - an invisible formatting character, such as a zero-width space or a soft hyphen, or a look-alike of a mark: a backtick, U+00B4 or U+203E. A U+FEFF at the very start of the text is dropped;
   - a text with no words at all.

## Abbreviations

7. A word with an overlined letter is an abbreviation. Its abbreviated part is the longest table entry that ends the word. The comparison uses lowercase letters and overlines and ignores jinkims. That part is replaced by the entry's full spelling, and the letters before it stay, such as ⲙ̀, ⲡⲉⲛ, ⲧⲉⲛ or ⲑⲏ. If the abbreviated part began with a capital, so does its replacement.
8. Every overlined letter must fall inside the matched part.
9. The table:

| Written | Full spelling | Sung |
| --- | --- | --- |
| ⲡ̅ⲟ̅ⲥ̅, ⲡⲟ̅ⲥ̅ | ⲡ̀ϭⲟⲓⲥ | ep-shois |
| ⲟ̅ⲥ̅ | ϭⲟⲓⲥ | shois, after ⲡⲉⲛ or ⲧⲉⲛ |
| ⲓⲏ̅ⲥ̅ | ⲓⲏⲥⲟⲩⲥ | i-ee-sous |
| ⲡⲭ̅ⲥ̅ | ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ | pi-ekh-ris-tos |
| ⲭ̅ⲥ̅ | ⲭ̀ⲣⲓⲥⲧⲟⲥ | ekh-ris-tos |
| ⲉ̅ⲑ̅ⲩ̅ | ⲉⲑⲟⲩⲁⲃ | e-tho-wab |
| ⲁ̅ⲗ̅ | ⲁⲗⲗⲏⲗⲟⲩⲓⲁ | al-lee-lou-i-a |

So ⲙ̀Ⲡⲟ̅ⲥ̅ is ⲙ̀Ⲡ̀ϭⲟⲓⲥ (em-ep-shois), ⲡⲉⲛⲟ̅ⲥ̅ is ⲡⲉⲛϭⲟⲓⲥ (pen-shois), and ⲑⲏⲉ̅ⲑ̅ⲩ̅ is ⲑⲏⲉⲑⲟⲩⲁⲃ (thee-e-tho-wab).

## Syllables

Rules 10 to 22 work within one word, after its abbreviation is expanded. They read the letters in lowercase, but each syllable keeps its letters exactly as written.

10. ⲟⲩ is one vowel, sung u. Inside a word, before another vowel, it is sung o with a w that opens the next syllable (ⲉⲑⲟⲩⲁⲃ e-tho-wab); at the start of a word it is a short o (ⲟⲩⲟⲛ o-on). Either way it is one syllable centre. A jinkim on either of its letters belongs to it.
11. ⲁ ⲉ ⲏ ⲓ ⲟ ⲱ are vowels. ⲩ is a vowel too, except right after ⲁ, ⲉ or ⲏ, where it is the consonant v: ⲁⲩⲕⲟⲥϥ av-kosf, ⲉⲩⲓ̀ⲣⲓ e-vi-ri.
12. ⲓ with no jinkim, before a vowel, is the consonant y at the start of a word, or when the letters before it in the word are any number of consonants with a jinkim and then at most one possessive prefix ending in a consonant: Ⲓⲁⲕⲱⲃ ya-kob, ⲛ̀Ⲓⲁⲕⲱⲃ en-ya-kob, ⲙ̀Ⲫ̀ⲓⲱⲧ em-ef-yot, ⲡⲉⲛⲓⲱⲧ pen-yot, ⲙ̀ⲡⲉⲛⲓⲱⲧ em-pen-yot. The prefixes are ⲡⲉⲛ ⲧⲉⲛ ⲛⲉⲛ ⲡⲉⲕ ⲧⲉⲕ ⲛⲉⲕ ⲡⲉϥ ⲧⲉϥ ⲛⲉϥ ⲡⲉⲥ ⲧⲉⲥ ⲛⲉⲥ ⲡⲉⲧⲉⲛ ⲧⲉⲧⲉⲛ ⲛⲉⲧⲉⲛ, matched in lowercase without marks. Exactly one counts: they don't stack, so ⲡⲓⲟⲩⲱⲓⲛⲓ doesn't become pyo-woi-ni. A vowel with a jinkim before it doesn't count, since ⲉ̀ is a vowel. Ⲓⲏⲥⲟⲩⲥ is the exception, wherever the rule would fire: when the letters from this ⲓ to the end of the word are ⲓⲏⲥⲟⲩⲥ, the ⲓ stays a vowel: i-ee-sous, ⲛ̀Ⲓⲏⲥⲟⲩⲥ en-i-ee-sous. Source for the jinkim cases: the cantor, 2026-11-09. Source for the prefixes: the printed Psalmody and St Basil (Arabic and Latin spellings), checked by the owner, 2026-11-10; the books write ⲡⲉⲛⲓⲱⲧ as two words, بين يوت, "penyot".
13. Every other letter is a consonant. That includes ϯ, which is sung ti and is always a syllable of its own: ⲧⲉⲛϯϩⲟ ten-ti-ho, ϯⲟⲩⲣⲱ ti-ou-ro.
14. A consonant with a jinkim is a syllable of its own, sung with a short e before it: ⲛ̀ⲧⲉ en-te, ⲉ̀ⲡ̀ϣⲱⲓ e-ep-shoi, ⲙ̀ⲡ̀ϭⲟⲓⲥ em-ep-shois. Its implied vowel is ⲉ.
15. Each vowel is the centre of one syllable, except as rule 16 says.
16. ⲓ joins the vowel before it into one syllable (ⲁⲓ, ⲉⲓ, ⲏⲓ, ⲟⲓ, ⲱⲓ) when the ⲓ has no jinkim, whether or not a vowel follows it: ϣⲱⲓ shoi, ⲙ̀ⲙⲏⲓ em-mee, ⲛⲁⲓ nai, ϭⲟⲓⲥ shois, ⲁⲓⲉⲣⲉ̀ⲡⲓⲑⲩⲙⲓⲛ ai-e-re-pi-thi-min. The cantor said ai is a recognised diphthong, so it blends rather than splitting a-i (2026-11-09). It never joins ⲟⲩ: ⲁⲗⲗⲏⲗⲟⲩⲓⲁ al-lee-lou-i-a. A ⲓ that follows a consonant joins nothing: ⲙⲁⲣⲓⲁⲙ ma-ri-am.
17. A vowel with a jinkim is always the centre of a syllable of its own, and never joins the vowel before it: ⲁⲛⲓⲟⲩⲓ̀ a-ni-ou-i, ⲡⲓⲉ̀ϩⲟⲟⲩ pi-e-ho-ou. A consonant before it still follows rule 20: ⲉ-ϥⲉ̀-ⲥ̀-ⲙⲟⲩ.
18. Any other two vowels side by side are two syllables: ⲛⲏⲉⲑⲟⲩⲁⲃ nee-e-tho-wab, ⲉ̀ⲣⲱⲟⲩ e-ro-ou, ϯⲑⲉⲟⲧⲟⲕⲟⲥ ti-the-o-to-kos, ⲟⲩⲟⲛ o-on.

Rules 19 and 20 say which letters go in which syllable. A syllable's centre is its vowel, its joined vowels, its jinkim consonant, or its ϯ.

19. Consonants before a word's first centre begin its first syllable. Consonants after its last centre end its last syllable.
20. Between two centres:
    - one consonant begins the later syllable: ⲛⲓ-ϣⲏ-ⲣⲓ;
    - of two or more, the last begins the later syllable and the rest end the earlier one: Ⲧⲉⲛ-ⲑⲏ-ⲛⲟⲩ, ⲡⲁⲣ-ⲑⲉ-ⲛⲟⲥ, ⲇⲟ-ⲝⲁ;
    - a jinkim consonant or ϯ takes none of them, so they all end the earlier syllable: ⲧⲉⲛ-ϯ-ϩⲟ, ⲁ̀-ⲣⲉ-ϫ̀-ⲫⲟ;
    - v (rule 11) and y (rule 12) count as consonants: ⲛⲓ-ⲁⲩ-ⲗⲏ-ⲟⲩ, ⲉ-ⲩⲓ̀-ⲣⲓ.
21. A word with no centre is refused (rule 6).
22. A syllable's text is its letters as written, with their case and jinkims. Punctuation is dropped.

## Greek words

23. A word is Greek when it is borrowed from Greek, after any Coptic prefixes are taken off. That includes:
    - Hebrew words that came through the Greek liturgy, such as ⲁⲙⲏⲛ and ⲁⲗⲗⲏⲗⲟⲩⲓⲁ;
    - titles, even with a capital: ⲭⲣⲓⲥⲧⲟⲥ, sung with Greek kh (pi-ekh-ris-tos), and ϯⲠⲁⲣⲑⲉⲛⲟⲥ, ⲡⲉⲛⲤⲱⲧⲏⲣ;
    - the vocative ⲱ̀, on its own.

    Proper names, such as Ⲓⲏⲥⲟⲩⲥ, Ⲙⲁⲣⲓⲁⲙ and Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ, are not marked.

    A Greek word of one or two letters (ⲱ, ⲥⲓ, ⲇⲉ, ⲁⲓ) counts only as a word on its own, since with a prefix it would match Coptic words such as ⲁⲩⲱ and ⲁⲩⲥⲓ. Three Greek words share their spelling with common Coptic words, so they aren't marked at all: ⲕⲉ, ⲓⲥ and ⲧⲱⲛ.
    - Examples: ⲛⲉⲛⲯⲩⲭⲏ is ⲛⲉⲛ + ⲯⲩⲭⲏ, ⲡⲓⲡ̀ⲛⲉⲩⲙⲁ is ⲡⲓ + ⲡ̀ⲛⲉⲩⲙⲁ, ϯⲑⲉⲟⲧⲟⲕⲟⲥ is ϯ + ⲑⲉⲟⲧⲟⲕⲟⲥ, and ⲉⲣⲃⲟⲏⲑⲓⲛ is ⲉⲣ + ⲃⲟⲏⲑⲓⲛ.
    - In ⲡ̀ⲣⲟⲥⲉⲩⲭⲏ the ⲡ̀ belongs to the Greek word, so the shortest prefix that leaves a Greek word wins.
24. A Greek word's prefix syllables aren't Greek. Everything from the start of the stem to the end of the word is Greek, so a Coptic ending on a Greek stem counts as Greek: ⲛⲓ-ⲁⲩ-ⲗⲏ-ⲟⲩ is Greek from ⲁⲩ. A syllable holding letters of both the prefix and the stem is Greek.

## Lines and verses

25. A line with no words, such as a line that is only punctuation or a lone `+`, is dropped. Line indices count the lines that are kept, from 0.
26. `verse_index` counts stanzas from 0. It goes up by one after a blank line. Several blank lines in a row count as one, and blank lines at the start or end are ignored.
27. `Line.text` is the line as written, with spaces at its ends trimmed.
28. `repeat_of` is the index of the first earlier line with the same words. Words are compared after abbreviations are expanded, in lowercase, with marks and punctuation removed. A line with no earlier match has null. Jinkims are ignored too, so two lines that differ only in jinkims are repeats even when their syllable counts differ.
29. `word_index` counts words across the whole hymn from 0, and syllable indices count syllables across the whole hymn from 0.
30. `fingerprint` is `sha256:` followed by the hex digest of the hymn's words as rule 28 compares them, with a space between words and a newline between lines. Phase 1's hymn library may change how it is made, but not the field.

## Open questions

The 50 hand-split lines agree with rules 10 to 18 on every word, but they hold none of the cases below, so the cantor's check in Phase 1 item 2 will have to settle them. The cantor confirmed on 2026-11-09 the two-syllable readings of ⲡⲓⲟⲩⲱⲓⲛⲓ, Ⲥⲓⲱⲛ, ϯⲉⲃϣⲓ and ⲙⲟⲩⲓ.

- A vowel with a jinkim followed by a plain ⲓ, with no vowel after it, as in ⲙⲉ̀ⲓ. Rule 16 joins them into one syllable; the jinkim could instead keep them apart.
- Where consonants go next to ϯ and jinkim consonants, and around ⲝ and ⲯ. None of these changes a count, only a syllable's letters: ϯⲛⲁⲥ̀ⲙⲟⲩ splits ϯ-ⲛⲁ-ⲥ̀-ⲙⲟⲩ; the books never write ϯⲥⲙⲟⲩ without a jinkim on ⲥ. Ⲇⲟⲝⲁ splits Ⲇⲟ-ⲝⲁ, though the k may close the first syllable; the books weakly support tho-ksa (Arabic usually ذوكسا as one word). ⲥⲧ̀ⲁ splits ⲥⲧ̀-ⲁ.
- Numerals and rubrics. tasbeha.org pages hold these, and text prep refuses each today:
  - overlined numerals, such as psalm numbers (ⲣ̅ⲙ̅ⲏ̅, ⲣ̅ⲙ̅ⲑ̅, ⲣ̅ⲛ̅) and a lone ⲉ̅;
  - the numeral sign ⲋ, as in Ⲥⲟⲟⲩ (ⲋ);
  - the bracketed rubric (ⲅ̅), meaning 'three times';
  - the form ⲉ̅ⲑ̅ⲩ̅ⲓ.

  Which of these are sung, and which are instructions to skip? A rubric in brackets is probably not sung, and a repeat mark may mean the line is sung again.

  What tasbeha.org's English letters show:
  - overlined abbreviations are read in full: ⲡⲭ̅ⲥ̅ pi-ekhristos, ⲡ̀ⲟ̅ⲥ̅ epshois, ⲉ̅ⲑ̅ⲩ̅ ethowab, ⲁ̅ⲗ̅ alleelouia, ⲓⲗ̅ⲏ̅ⲙ̅ ierousaleem;
  - numerals are read as Coptic number words: ⲁ̅ ouai, ⲅ̅ shomt, ⲉ̅ etiou, ⲋ soou;
  - whether a "(ⲅ̅)", meaning three times, is sung or obeyed isn't shown.
