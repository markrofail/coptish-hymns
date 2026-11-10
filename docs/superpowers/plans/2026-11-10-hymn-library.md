# Hymn Library Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** PLAN.md Phase 1 item 3. A store of approved strings and cantor corrections per hymn, which finds a hymn's entry even when its text is spelt a little differently. Done when variants of one hymn find the same entry, and different hymns never do.

**Architecture:**
- **Storage.** The library is a folder, by default `work/library` (overridden by `HYMNSTRING_LIBRARY`), with one directory per hymn named by its fingerprint's hex digest. Each directory holds two files:
  - `entry.json`: the existing `LibraryEntry`, unchanged;
  - `text.json`: the `PreparedText` the entry was first made from.
- **Matching.** A lookup reduces the hymn to a spelling-tolerant word list (`match.py`) and aligns it with every stored text. The best entry that passes the same-hymn test wins; anything else is a new hymn.
- **Interface.** `python -m hymnstring.library` looks up, adds a string, adds a correction, and checks a folder of texts against each other. JSON goes in and out, with exit 2 on bad input.
- **Not a graph node.** The library is the graph's outside store "HL", so it gets no node folder.

**Tech Stack:** Python 3.12, standard library only (`difflib`, `json`, `os`, `argparse`). Pydantic contracts from `hymnstring.contracts`.

**Spec:**
- PLAN.md Phase 1 item 3.
- CONTEXT.md section 4: the "HL" store and "fixes become examples".
- `hymnstring/contracts/judgement.py`: `LibraryEntry`, `ReviewRecord`, `HymnString`.
- `hymnstring/text/RULES.md` rules 28 and 30: word comparison and the fingerprint.
- The design agreed with the owner in chat on 2026-11-10:
  - matching by a spelling-tolerant similarity;
  - near-twin hymns, such as two saints' Doxologies that differ in names, are different hymns;
  - `fingerprint` stays the exact hash and names the entry;
  - tests use generated variants of the committed test lines, and a real set from the owner's books calibrates.

## Global Constraints

- Work on the `library` branch in `/Users/mark/workplace/coptish/coptish-string-notation`. Never touch `main`.
- Python 3.12 in `.venv`. Run tests with `rtk proxy .venv/bin/python -m pytest`. For exact counts, use `.venv/bin/python -m pytest -q -p no:cacheprovider --junitxml=<file>` and read the XML; a hook called `rtk` hides pytest's summary line.
- **No change to any contract.** `LibraryEntry`, `ReviewRecord`, `HymnString` and `PreparedText` stay exactly as they are: the pattern miner's and interpreter's inputs already use `LibraryEntry`.
- **No new dependency.**
- **Commit only committed text.** Hymn text from `work/` is never committed, so the library's default folder is under `work/`. Tests use only `fixtures/text_prep/hand_counts.json` and literal words written in tests.
- **`tests/test_graph.py` stays green.** The library is the outside store "HL", not a node: no folder under `hymnstring/nodes/`.
- **Writes are atomic.** Write to a temporary file in the same directory, then `os.replace`.
- Match the surrounding code: short module docstrings, frozen dataclasses, no speculative options. Expected values in tests are worked by hand, never taken from the code under test.
- End every commit message with a `Co-Authored-By:` line naming the model that wrote the commit, then exactly `Claude-Session: https://claude.ai/code/session_01G42KT8b6fHhNgrLamjj7z1`.

## Review Focus

1. **A stored file that is corrupt or hand-edited** (bad JSON, or a contract violation in `entry.json` or `text.json`). Expect a `LibraryError` naming the file, and exit 2 from the CLI, never a traceback. Tests in Task 2 and Task 3.
2. **A text that matches two stored entries** (a library that already holds two variants as separate entries). Expect the highest score to win, ties broken by fingerprint, and the same answer every run. Test in Task 2.
3. **A correction added from a variant's text**, whose fingerprint differs from the entry's. Expect it stored under the entry's fingerprint, so `LibraryEntry` still validates. Test in Task 2.
4. **The same string or correction added twice.** Expect it stored once. Test in Task 2.
5. **A missing or empty library folder.** Lookup gives nothing; the first add creates the folder. Test in Task 2.

---

### Task 1: Matching

**Files:**
- Modify: `hymnstring/text/prepare.py`: rename `_compared` to `compared_words`, which is public, keeping its behaviour and its use in `_fingerprint`.
- Create: `hymnstring/library/__init__.py`, `hymnstring/library/match.py`, `hymnstring/library/RULES.md`
- Test: `tests/test_library_match.py`, `tests/library_helpers.py`

**Interfaces:**
- Consumes: `read_text` from `hymnstring.text`; `compared_words(words: tuple[Word, ...]) -> tuple[str, ...]` from `hymnstring.text.prepare`; `PreparedText`.
- Produces, in `hymnstring/library/match.py`:
  - `fold(word: str) -> str`;
  - `skeleton(text: PreparedText) -> tuple[str, ...]`;
  - `levenshtein(a: str, b: str) -> int`;
  - `allowed_edits(length: int) -> int`, returning `1 + length // 8`;
  - `MIN_SCORE = 0.8`;
  - `Comparison(score: float, word_changes: tuple[tuple[str, str], ...])`, a frozen dataclass;
  - `compare(a: tuple[str, ...], b: tuple[str, ...]) -> Comparison`;
  - `same_hymn(c: Comparison) -> bool`.
- Produces, in `tests/library_helpers.py`:
  - `EXCERPTS: dict[str, str]`: hymn name to raw text. These are the lines of `hand_counts.json` grouped by their `hymn` field, in file order, joined by `"\n"`. The names are `tenthino` (19 lines), `doxologies-introduction` (17) and `doxologies-conclusion` (14).
  - `prepared(raw: str) -> PreparedText`, which runs `prepare(HymnText(text=raw, tradition="greco_bohairic"))`.
  - The variant and twin functions below.

**The rules.** Write them as `hymnstring/library/RULES.md`, numbered, each with an example, followed by an "Open questions" section. That section says the threshold and the edit allowance await the owner's real texts (Task 4).

1. **The skeleton.** Take the text's lines (`Line.text` of each line in `PreparedText.lines`, joined by newlines) and read them with `read_text`. Then:
   - take every word's `compared_words` form, which is expanded, lowercase and without marks;
   - `fold` each word;
   - drop words that fold to nothing;
   - line breaks and stanzas play no part.
2. **`fold(word)`.** Apply, in order:
   - replace `ⲉⲓ` with `ⲓ`;
   - replace `ⲏ` with `ⲓ`;
   - replace `ϯ` with `ⲧⲓ`;
   - replace `ⲱ` with `ⲟ`;
   - collapse each run of one repeated letter to a single letter.

   For example, `fold("ⲁⲗⲗⲏⲗⲟⲩⲓⲁ") == "ⲁⲗⲓⲗⲟⲩⲓⲁ"` and `fold("ⲡⲉⲛⲛⲟⲩϯ") == "ⲡⲉⲛⲟⲩⲧⲓ"`.
3. **`compare(a, b)`.** Align the two word lists with `difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()`. For each region that isn't equal, join its words on each side, giving `x` and `y`:
   - If one side is empty, the region is a dropped or added stretch.
   - Otherwise it is a spelling difference when `levenshtein(x, y) <= allowed_edits(max(len(x), len(y)))`, and a word change if not.
   - A re-split word, such as `ⲛⲧⲉ ⲡⲓ` against `ⲛⲧⲉⲡⲓ`, joins to the same string, so it is a spelling difference with 0 edits.
   - `word_changes` lists `(x, y)` for each word change, in order.
   - `score = 1 - (letters in dropped or added stretches) / (letters in a + letters in b)`, where letters means the total length of the folded words.
4. **`same_hymn(c)`** is `not c.word_changes and c.score >= MIN_SCORE`.

**Variants and twins (`tests/library_helpers.py`).** Each function maps raw text to raw text.

Variants:
- `no_jinkims` removes every U+0300.
- `ei_for_i` writes `ⲉⲓ` for every third `ⲓ` or `Ⲓ` (counted across the text) that has no `ⲉ` or `Ⲉ` before it.
- `doubled` doubles every `ⲗ`.
- `swapped_abbreviations` writes `Ⲡ̀ϭⲟⲓⲥ` as `Ⲡ̅ⲟ̅ⲥ̅` and writes out `Ⲓⲏ̅ⲥ̅` as `Ⲓⲏⲥⲟⲩⲥ` and `Ⲡⲭ̅ⲥ̅` as `Ⲡⲓⲭ̀ⲣⲓⲥⲧⲟⲥ`, wherever they occur. Check that text prep expands both forms to the same compared word, and drop any pair it doesn't.
- `resplit` joins the first two words of every line that has at least three.
- `relaid` joins each pair of lines with a space, and puts a blank line after every third line of the result.
- `dropped_line` removes the last line.
- `typo` changes the third letter of the longest word, in its first occurrence, to `ⲕ`, or to `ⲧ` if it is already `ⲕ`.
- `all_at_once` applies every variant above in the order listed.

Twins:
- `renamed(raw, old, new)` replaces the word `old` with `new` everywhere. The cases are:
  - `doxologies-introduction`: `Ⲙⲁⲣⲓⲁⲙ` becomes `Ⲉⲗⲓⲥⲁⲃⲉⲧ`;
  - `doxologies-introduction`: `Ⲙⲁⲣⲓⲁⲙ` becomes `Ⲙⲁⲣⲑⲁ`. This is the close-name twin: 2 edits on a 6-letter word, where `allowed_edits(6) == 1`;
  - `doxologies-conclusion`: `ⲛ̀Ⲉⲙⲙⲁⲛⲟⲩⲏⲗ` becomes `ⲛ̀Ⲅⲁⲃⲣⲓⲏⲗ`;
  - `tenthino`: `Ⲥⲓⲱⲛ` becomes `Ⲓⲉⲣⲟⲩⲥⲁⲗⲏⲙ`.
- `lines_swapped(raw, other)` replaces the first two lines of `raw` with the first two lines of `other`.

- [ ] **Step 1: Write the failing tests** in `tests/test_library_match.py`:
  - **`fold`:** a table of hand-worked rows covering each rule, including the two examples above and `fold("") == ""`.
  - **`levenshtein`:** rows including `("", "ⲁⲃ") == 2`, `("ⲙⲁⲣⲓⲁⲙ", "ⲙⲁⲣⲑⲁ") == 2` and `("ⲕⲁⲧⲁ", "ⲕⲁⲧⲁ") == 0`.
  - **`allowed_edits`:** `(1) == 1`, `(7) == 1`, `(8) == 2` and `(16) == 3`.
  - **`compare` on literal word lists:**
    - identical lists give `Comparison(1.0, ())`;
    - a re-split gives score 1.0 and no word changes;
    - one dropped 4-letter word out of lists of 20 and 16 letters gives score `1 - 4/36`;
    - a name swap of 3 or more edits gives one word change, `(old, new)`;
    - two replaced words on one line give one word change of the joined pair.
  - **`same_hymn`:** literal `Comparison` values on each side of `MIN_SCORE`, with and without word changes.
  - **On the excerpts:**
    - for every excerpt and every variant, `same_hymn(compare(skeleton(prepared(raw)), skeleton(prepared(variant(raw)))))` is True;
    - for every twin listed above, it is False;
    - for every pair of different excerpts, it is False;
    - `lines_swapped` of each excerpt with the next is False.
  - **`compared_words`:** the fingerprint of the excerpts' `PreparedText` is unchanged by the rename. Pin one excerpt's fingerprint literal, taken from `main` before the rename.
- [ ] **Step 2: Run them to see them fail**, then implement `match.py` and the rename. `hymnstring/library/__init__.py` exports `Comparison`, `MIN_SCORE`, `compare`, `same_hymn` and `skeleton`.
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Match a hymn's text despite small spelling differences"`.

### Task 2: The store

**Files:**
- Create: `hymnstring/library/store.py`
- Modify: `hymnstring/library/__init__.py` (exports)
- Test: `tests/test_library_store.py`

**Interfaces:**
- Consumes: `skeleton`, `compare` and `same_hymn` from Task 1; `LibraryEntry`, `HymnString`, `ReviewRecord` and `PreparedText`.
- Produces, in `hymnstring/library/store.py`:
  - `LibraryError(Exception)`.
  - `Found(entry: LibraryEntry, score: float)`, a frozen dataclass.
  - `default_root() -> Path`, which is `Path(os.environ.get("HYMNSTRING_LIBRARY", "work/library"))`.
  - `class Library`, built as `Library(root: Path)`, with these methods:
    - `find(text: PreparedText) -> Found | None`: among stored entries whose text is `same_hymn` with this one, the highest score wins; ties go to the smallest fingerprint; no match gives `None`.
    - `lookup(text: PreparedText) -> LibraryEntry | None`, which is `find(text).entry`, or `None`.
    - `add_string(text: PreparedText, string: HymnString) -> LibraryEntry`.
    - `add_correction(text: PreparedText, correction: ReviewRecord) -> LibraryEntry`.

**Behaviour:**
- An entry lives in `root / <hex>`, where `<hex>` is the fingerprint with `sha256:` removed. The directory holds `entry.json` and `text.json`.
- **Adding:**
  - Add to the found entry. With none found, make a new entry: `LibraryEntry(fingerprint=text.fingerprint, strings=(), corrections=())`, written beside `text.json`, which holds this `text`.
  - A string already in `strings` (equal as a model) is not added again.
  - A correction is stored with its `fingerprint` set to the entry's (`model_copy(update=...)`), and is not added again if an equal record is already there.
  - Both return the saved entry.
- **Reading:**
  - Every directory in `root` holding `entry.json` is read, and validated as `LibraryEntry` and `PreparedText`.
  - Bad JSON, a contract error, a missing `text.json`, or an `entry.json` whose fingerprint doesn't match its directory name each raise `LibraryError` naming the file.
  - A missing `root` reads as empty.
- Files are written as UTF-8 JSON (`ensure_ascii=False`, `indent=2`, a final newline), atomically.

- [ ] **Step 1: Write the failing tests** in `tests/test_library_store.py`, using `tmp_path`, the excerpts and the variants:
  - **Empty library:** an empty or missing library finds nothing.
  - **First add:**
    - `add_string` on the excerpt `doxologies-conclusion` creates `<hex>/entry.json` and `<hex>/text.json`;
    - the entry holds that one string, using the string from `fixtures/contracts/hymn_string.json`.
  - **Every variant** of that excerpt looks up that same entry; **every twin**, and the other two excerpts, look up `None`.
  - **A variant's `add_string`** of a second, different string adds to the same entry. Its text isn't stored, and the entry's fingerprint stays the first text's.
  - **The same string twice** is stored once.
  - **`add_correction` from a variant:** the record is stored under the entry's fingerprint, and the saved `entry.json` validates. Added twice, it is stored once.
  - **Two matching entries:**
    - make them by writing two entry directories by hand: the excerpt, and its `dropped_line` variant under its own fingerprint;
    - a lookup of the excerpt returns the entry whose text is the excerpt (score 1.0);
    - the result is the same across two runs.
  - **Corrupt files:** a corrupt `entry.json`, a contract-violating `text.json`, and a fingerprint/directory mismatch each raise `LibraryError` whose message names the file.
  - **Atomic save:** after a save, no temporary file remains in the entry's directory.
  - **`default_root`** follows `HYMNSTRING_LIBRARY` and falls back to `work/library` (use `monkeypatch`).
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Store approved strings and corrections per hymn, found by text"`.

### Task 3: The command line

**Files:**
- Create: `hymnstring/library/__main__.py`
- Test: `tests/test_library_cli.py`

**Interfaces:**
- Consumes: `Library`, `LibraryError`, `default_root` from Task 2; `skeleton`, `compare`, `same_hymn` from Task 1; `prepare` and `HymnText`.
- Produces: `main(argv: list[str] | None = None) -> int` in `hymnstring/library/__main__.py`, run as `python -m hymnstring.library`.

**Commands.** Every command takes `--library DIR`, which defaults to `default_root()`.
- **`lookup --text FILE`.** `FILE` is a `PreparedText` JSON. Prints the matching `LibraryEntry` as JSON, or `null`. Exits 0.
- **`add-string --text FILE --string FILE`.** Prints the saved entry.
- **`add-correction --text FILE --correction FILE`.** Prints the saved entry.
- **`check DIR`.** For a folder of `<source>-<hymn>.txt` files of Unicode Coptic text:
  - prepare each as Greco-Bohairic;
  - compare every pair, where two files are expected to be the same hymn when the part after the first `-` matches;
  - print one line per pair: both names, expected, verdict, score to 3 decimals, and the first word change if any;
  - end with a summary line, `N pairs, M wrong`;
  - exit 0 even when some are wrong, since it reports and doesn't gate;
  - a file text prep refuses is reported by name and left out.
- **Errors.** Unreadable or non-JSON input, a contract error, a `TextError` or a `LibraryError` prints one line naming the file and the problem to stderr, with no traceback, and exits 2. Output is UTF-8 JSON with `ensure_ascii=False`, `indent=2`, and a final newline.

- [ ] **Step 1: Write the failing tests** in `tests/test_library_cli.py`, calling `main([...])` with `capsys` and `tmp_path`:
  - **A round trip:** `add-string`, then `lookup` with a variant's text, prints the same entry. `lookup` on an empty library prints `null`.
  - **`add-correction`** with `fixtures/contracts/review_record.json` stores the correction under the entry's fingerprint.
  - **`check`** on a `tmp_path` folder of four files written from the excerpts:
    - `a-dox.txt`, from `doxologies-introduction`;
    - `b-dox.txt`, its `all_at_once` variant;
    - `a-twin.txt`, its `Ⲙⲁⲣⲑⲁ` twin;
    - `a-ten.txt`, from `tenthino`.

    It prints 6 pair lines and `6 pairs, 0 wrong`.
  - **Exit 2 with no traceback** for each of: a missing file, non-JSON, a `HymnString` given as `--text`, and a corrupt `entry.json`.
  - **One subprocess run** of `python -m hymnstring.library lookup` with `HYMNSTRING_LIBRARY` set exits 0 and prints JSON.
- [ ] **Step 2: Run them to see them fail, then implement.**
- [ ] **Step 3: Run the whole suite and commit:** `git commit -m "Run the hymn library from the command line"`.

### Task 4: Calibrate on the owner's real texts

This task is blocked until the owner's files are in `work/library-check/`. The controller runs it; nothing here is committed except any change to the constants, the rules and RULES.md.

The calibration set should include these kinds of pair:
- a dropped line next to a spelling difference;
- dense spelling differences;
- a one-edit name twin;
- a section of a hymn;
- two hymns joined.

- [ ] **Step 1:** Run `.venv/bin/python -m hymnstring.library check work/library-check` and report every pair's line and the summary.
- [ ] **Step 2:** If any pair is wrong:
  - work out the smallest change that makes every pair right without failing the Task 1 tests. It may change a constant (`MIN_SCORE`, or the numbers in `allowed_edits`), or a rule in RULES.md, such as `fold` or rule 3, with the owner's sign-off;
  - record it as a ruling;
  - make it with a test row for the real case, written as a literal of a few folded words, not the hymn text;
  - re-run `check`.

  If no such change exists, stop and report.
- [ ] **Step 3:** Update the open questions in `hymnstring/library/RULES.md` with what the real set showed: the number of pairs, the lowest same-hymn score, the largest `spelling_margin` over same-hymn pairs, and the smallest `change_margin` over different-hymn pairs. Run the whole suite and commit: `git commit -m "Calibrate the hymn match on real second sources"`.

The milestone is done when Tasks 1 to 3 pass and Task 4's `check` reports 0 wrong on the owner's set.
