# Slice A (text only)

Slice A chains text prep, pronunciation and the renderer on one hymn, then checks that every prepared syllable sits once, in order, under its lyric on the rendered page. Its "done when" is that placement, and nothing about the melody.

## The one command

```
python -m hymnstring.slice_a --hymn-text <hymn_text.json> --string <string.json> --out <folder>
```

It writes every stage's file and `page.html` and `check.json` into the folder. Exit 0: the check passed. Exit 1: it found problems (printed). Exit 2: a contract, file or replay-miss error. `--llm-store` picks the recordings folder; default `HYMNSTRING_LLM_STORE`, else `<work>/llm`. Warning: the command passes the caller's `HYMNSTRING_LLM` through, so a shell with `record` exported will spend the owner's Pro quota.

## The work folder

Real hymns, recordings and outputs live in the work folder, which is git-ignored and never committed. It is `HYMNSTRING_WORK` if set, else `work/` in the main checkout (found from any worktree), else `./work`. The real hymn is `<work>/hymns/doxologies-conclusion/hymn_text.json`; its string is `<work>/slice-a/doxologies-conclusion/string.placeholder.json`.

## The real-hymn test

`tests/test_slice_a_real.py` is opt-in: set `HYMNSTRING_REAL=1`. Without it, it skips. It also skips, naming the path, when the hymn text, the recordings or the string is missing. It replays recordings only and never calls Claude.

CI covers the same chain on a small committed fixture in `fixtures/slice_a/`.

## The string is a placeholder

The real hymn's string is a placeholder: **placeholder, not cantor-approved**. It is only a plausible melody (lengths 1, 2 and 4, up and down moves, no pitch, seconds or BPM) with one lyric per syllable and one phrase per line, so the renderer has something to draw. It is not a transcription, and the check judges syllable placement only.

## Recording new pronunciations

Replay is the default. A word with no recording makes the run stop with a replay miss. Only then, and only on purpose, record the missing answers:

```
HYMNSTRING_LLM=record python -m hymnstring.slice_a ...
```

This goes through Claude Code on the owner's Pro login, spends that allowance, and writes only new files into the recordings folder. The owner decides when.
