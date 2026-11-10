# Library matching rules

**Status: draft, 2026-11-10.**

These rules decide whether two texts are the same hymn despite small spelling differences. The code is `hymnstring/library/match.py`. Examples are in Coptic, after text prep.

1. **The skeleton.** Take the text's lines (`Line.text` of each line in `PreparedText.lines`, joined by newlines) and read them with `read_text`. For every word, take its `compared_words` form (expanded, lowercase, without marks) and `fold` it. Drop words that fold to nothing. Line breaks and stanzas play no part.
   Example: `Ⲡⲭ̅ⲥ̅ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ` gives `ⲡⲓⲭⲣⲓⲥⲧⲟⲥ ⲁⲗⲓⲗⲟⲩⲓⲁ`; and `Ⲡ̀ϭⲟⲓⲥ ⲛⲁⲛ` on one line, or `ⲡϭⲟⲓⲥ`, a blank line, `ⲛⲁⲛ`, give the same skeleton, `ⲡϭⲟⲓⲥ ⲛⲁⲛ`.

2. **`fold(word)`.** In order: replace `ⲉⲓ` with `ⲓ`; `ⲏ` with `ⲓ`; `ϯ` with `ⲧⲓ`; `ⲱ` with `ⲟ`; then collapse each run of one repeated letter to a single letter. Each replacement is a single pass.
   Examples: `fold("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ") == "ⲁⲗⲓⲗⲟⲩⲓⲁ"`, `fold("ⲡⲉⲛⲛⲟⲩϯ") == "ⲡⲉⲛⲟⲩⲧⲓ"`, `fold("ⲉⲉⲓ") == "ⲉⲓ"`.

3. **`compare(a, b)`.** Spelling is judged word by word.
   - **Regions.** Align the two word lists with `difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()`. Equal regions match. A region with words on one side only is dropped or added letters.
   - **Aligning a region's words.** A region with words on both sides, `A` against `B`, is aligned by a dynamic program over three kinds of step:
     - **pair** `A[i]` with `B[j]`, when `levenshtein(A[i], B[j]) <= allowed_edits(max(len(A[i]), len(B[j])))`, with `allowed_edits(n) = 1 + n // 8`;
     - **pair across a re-split:** `A[i] + A[i+1]` with `B[j]`, or `A[i]` with `B[j] + B[j+1]`, when the joined strings are within `allowed_edits` of their longer length;
     - **skip** `A[i]` or `B[j]`, at a cost of its letter count.

     The program finds the least total of skipped letters. It works out that least cost from every position to the end of the region, then reads the alignment from the start. At each position it takes the first step, in this order, that keeps the cost least: a pair of one word with one, then two words of `A` with one of `B`, then one word of `A` with two of `B`, then a skip of `A[i]`, then a skip of `B[j]`.
   - **Runs of skipped words.** After alignment, each maximal run of skipped words between pairs, or between a pair and an end of the region, is judged:
     - a run with words on one side only is dropped or added letters;
     - a run with words on both sides is joined on each side, giving `x` and `y`. It is a spelling difference when `levenshtein(x, y) <= allowed_edits(max(len(x), len(y)))`, and a word change if not.
   - **The result.**
     - `word_changes` lists `(x, y)` for each word change, in order.
     - `score = 1 - (dropped and added letters) / (letters in a + letters in b)`, where letters means the total length of the folded words. Pairs, spelling differences and word changes don't count in the score. Two empty lists score 1.0.
     - `spelling_margin` is the largest `edits - allowance` among the pairs and the spelling-difference runs. It is never above 0, and `None` if there are none.
     - `change_margin` is the smallest `edits - allowance` among the word changes. It is always above 0, and `None` if there are none.

     The margins show how close a pair of texts came to the edge, for calibration.
   - **`levenshtein(a, b, limit)`.** With a limit, it stops early and returns `limit + 1` once the distance must exceed `limit`: at once when the lengths differ by more than `limit`, and otherwise as soon as the letters still to read can't bring it back within `limit`. Every allowance test uses the limit. A word change's edits are then counted in full, for `change_margin`.

   Examples:
   - **A dropped line next to a spelling difference is the same hymn.** In `ⲙⲉⲛⲣⲓⲧ ⲛⲧⲉϥⲭⲁ ⲛⲉⲛⲟⲃⲓ ⲛⲁⲛ ⲉⲃⲟⲗ ⲭⲉⲣⲉ ⲑⲓⲉⲧⲁⲥⲙⲓⲥⲓ` against `ⲙⲉⲛⲣⲓⲧ ⲭⲁⲣⲉ ⲑⲓⲉⲧⲁⲥⲙⲓⲥⲓ`, the region is `ⲛⲧⲉϥⲭⲁ ⲛⲉⲛⲟⲃⲓ ⲛⲁⲛ ⲉⲃⲟⲗ ⲭⲉⲣⲉ` against `ⲭⲁⲣⲉ`. `ⲭⲉⲣⲉ` pairs with `ⲭⲁⲣⲉ`, 1 edit where 1 is allowed, and the 4 words before it are a dropped run of 19 letters, which is all the score counts. Joined as one string, the region would be 19 edits on 23 letters, where 3 are allowed: a word change.
   - **A close name next to a spelling difference is a different hymn.** In `ⲧⲓⲡⲁⲣⲑⲉⲛⲟⲥ ⲙⲁⲣⲓⲁⲙ` against `ⲧⲓⲡⲁⲣⲇⲉⲛⲟⲥ ⲙⲁⲣⲑⲁ`, `ⲧⲓⲡⲁⲣⲑⲉⲛⲟⲥ` pairs with `ⲧⲓⲡⲁⲣⲇⲉⲛⲟⲥ`, 1 edit where 2 are allowed. `ⲙⲁⲣⲓⲁⲙ` against `ⲙⲁⲣⲑⲁ` is a run with words on both sides: 2 edits on 6 letters, where 1 is allowed, so a word change, with `change_margin` 1. Joined as one string, the region would be 3 edits on 16 letters, within the 3 allowed, and the name change would be hidden.
   - **A re-split after a dropped stretch is the same hymn.** In `ⲍⲑⲓⲕⲗ ⲙⲛⲝⲟⲡ ⲛⲧⲉ ⲡⲓ` against `ⲛⲧⲉⲡⲓ`, `ⲛⲧⲉ ⲡⲓ` pairs across the re-split with `ⲛⲧⲉⲡⲓ`, 0 edits, and `ⲍⲑⲓⲕⲗ ⲙⲛⲝⲟⲡ` is a dropped run of 10 letters.
   - One dropped 4-letter word out of lists of 20 and 16 letters scores `1 - 4/36`. `ⲙⲁⲣⲓⲁⲙ` against `ⲙⲁⲣⲑⲁ` on its own is 2 edits on a 6-letter word, where 1 is allowed: a word change.

4. **`same_hymn(c)`** is `not c.word_changes and c.score >= MIN_SCORE`, with `MIN_SCORE = 0.8`.
   Example: `Comparison(0.8, ())` is the same hymn; `Comparison(0.79, ())` and `Comparison(1.0, (("ⲁ", "ⲃ"),))` are not.

## Open questions

- Calibrated on tasbeha.org, 2026-11-10 (plan Task 4). Data: 41 texts in all.
  - 13 hymns appear both on tasbeha's main pages and in its St. Antony Monastery edition of the Midnight Praises. 11 of these pairs differ in their text.
  - 15 near-twins: the four Cymbals verses (Apostles, Martyrs, Saints, Fathers), four female-martyr doxologies including 'Any Female Martyr', four archangel doxologies, and three St. Mary doxologies.

  Results, with tasbeha's psalm numbers and rubrics stripped (see text prep's open questions):
  - 780 pairs, 0 wrong. The 12 same-hymn pairs that could be checked all matched, with scores from 0.962 to 1.0. One pair, the Fourth Hoos, couldn't be checked: its page holds psalm numbers text prep refuses.
  - All 768 different-hymn pairs stayed apart.
  - The margins are tight. The largest `spelling_margin` among same-hymn pairs was 0, so real variants use the full allowance and it can't be tightened. The smallest `change_margin` among different pairs was 1, so it shouldn't be loosened either.
  - Two different-hymn pairs had no word change at all, and were kept apart only by their score (0.13 and 0.18). Each was a short hymn against one that largely contains it.
- Sections, measured: each of the seven parts of the Sunday Theotokia, against the whole Theotokia, shows no word change but scores only 0.13 to 0.32, so a part is judged a different hymn. The sections-and-joins question below decides whether that is right.
- One-edit twins: a one-letter name or pronoun difference (Ⲙⲁⲣⲓⲁ/Ⲙⲁⲣⲑⲁ, Ⲑⲉⲟⲇⲱⲣⲟⲥ/Ⲑⲉⲟⲇⲱⲣⲁ, ⲡⲉⲛⲛⲟⲩϯ/ⲡⲉⲕⲛⲟⲩϯ, ⲛⲁⲛ/ⲛⲁⲕ) is within the spelling allowance, so such twins match. Should names, or words capitalised mid-line, have to match exactly?
- Sections and joins: a text that is most of another (the first 12 of 19 lines), or one hymn followed by another, scores just over 0.8 and matches. Is a section, or a concatenation, the same hymn?
- A name change can hide inside a re-split pair, where the two texts divide words differently at that spot (ϮⲠⲁⲣⲑⲉⲛⲟⲥ Ⲙⲁⲣⲓⲁⲙ against ϮⲠⲁⲣⲑⲉⲛⲟⲥⲘⲁⲣⲑⲁ).
- A changed word right next to a dropped stretch can be read as part of the drop (ⲕⲁⲧⲁ ⲙⲁⲣⲓⲁⲙ against ⲕⲁⲧⲉ).
- `compare` depends on argument order in rare cases (3 in 20,000 random probes). `Library.find` always compares the text looked up against the stored text, and `check` compares files in sorted name order, so results are repeatable.
