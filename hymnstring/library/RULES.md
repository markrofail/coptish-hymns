# Library matching rules

**Status: draft, 2026-11-10.**

These rules decide whether two texts are the same hymn despite small spelling differences. The code is `hymnstring/library/match.py`. Examples are in Coptic, after text prep.

1. **The skeleton.** Take the text's lines (`Line.text` of each line in `PreparedText.lines`, joined by newlines) and read them with `read_text`. For every word, take its `compared_words` form (expanded, lowercase, without marks) and `fold` it. Drop words that fold to nothing. Line breaks and stanzas play no part.
   Example: `Ⲡⲭ̅ⲥ̅ ⲁⲗⲗⲏⲗⲟⲩⲓⲁ` gives `ⲡⲓⲭⲣⲓⲥⲧⲟⲥ ⲁⲗⲓⲗⲟⲩⲓⲁ`; and `Ⲡ̀ϭⲟⲓⲥ ⲛⲁⲛ` on one line, or `ⲡϭⲟⲓⲥ`, a blank line, `ⲛⲁⲛ`, give the same skeleton, `ⲡϭⲟⲓⲥ ⲛⲁⲛ`.

2. **`fold(word)`.** In order: replace `ⲉⲓ` with `ⲓ`; `ⲏ` with `ⲓ`; `ϯ` with `ⲧⲓ`; `ⲱ` with `ⲟ`; then collapse each run of one repeated letter to a single letter. Each replacement is a single pass.
   Examples: `fold("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ") == "ⲁⲗⲓⲗⲟⲩⲓⲁ"`, `fold("ⲡⲉⲛⲛⲟⲩϯ") == "ⲡⲉⲛⲟⲩⲧⲓ"`, `fold("ⲉⲉⲓ") == "ⲉⲓ"`.

3. **`compare(a, b)`.** Align the two word lists with `difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()`. For each region that isn't equal, join its words on each side, giving `x` and `y`.
   - If one side is empty, the region is a dropped or added stretch.
   - Otherwise it is a spelling difference when `levenshtein(x, y) <= allowed_edits(max(len(x), len(y)))`, with `allowed_edits(n) = 1 + n // 8`, and a word change if not.
   - A re-split word, such as `ⲛⲧⲉ ⲡⲓ` against `ⲛⲧⲉⲡⲓ`, joins to the same string, so it is a spelling difference with 0 edits.
   - `word_changes` lists `(x, y)` for each word change, in order.
   - `score = 1 - (letters in dropped or added stretches) / (letters in a + letters in b)`, where letters means the total length of the folded words. Two empty lists score 1.0.
   Example: one dropped 4-letter word out of lists of 20 and 16 letters scores `1 - 4/36`. `ⲙⲁⲣⲓⲁⲙ` against `ⲙⲁⲣⲑⲁ` is 2 edits on a 6-letter word, where 1 is allowed: a word change.

4. **`same_hymn(c)`** is `not c.word_changes and c.score >= MIN_SCORE`, with `MIN_SCORE = 0.8`.
   Example: `Comparison(0.8, ())` is the same hymn; `Comparison(0.79, ())` and `Comparison(1.0, (("ⲁ", "ⲃ"),))` are not.

## Open questions

- The threshold `MIN_SCORE = 0.8` and the edit allowance `1 + length // 8` are first guesses. They await the owner's real texts (Task 4).
