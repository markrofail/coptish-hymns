"""Slice C: a recording and its Unicode Coptic text through every real node to the review page.

`python -m hymnstring.slice_c --audio <recording> --text <text>` runs separation (bypassed), pitch, text preparation,
pronunciation, the lyric aligner, note onsets, pulse, step size, the pattern miner, the interpreter, the round-trip
check, the syllable check and the review page. Claude writes the pronunciation exceptions and the interpreter's
phrases (`--interpreter baseline` uses rules and calls nothing). Finished stages are reused by fingerprint, calls are
capped by `--max-calls`, `--estimate` prices a run, a run stopped by a usage limit resumes with the same command, and
replay is free. How to run it on your recording: `docs/slice-c.md`.

Nothing it writes is cantor-approved: the strings are "written by the chain, not reviewed by a cantor", and the plan's
review of them is a stand-in (Claude readers), never a cantor's approval.

Figures (Z1, the Doxologies' Conclusion, `--interpreter baseline`, no Claude, 2026-12-23): 16 phrases, 5 pass the round
trip, 11 are flagged on the page, 0 by the fallback; syllable check ok (158 syllables); audio not in the text
0.0-5.4 s and 99.6-183.1 s; pulse 0.164 s (confidence 0.12), step 148 cents, 0 patterns; about 53 s, and 5.5 s when
rerun unchanged (every stage reused).

Known limits:
- The pulse unit and step on real singing are uncertain; which unit is right needs a cantor.
- The miner found no pattern on the Conclusion.
- A recording that repeats, skips or adds lines mid-hymn misaligns, because the aligner has stars only at the ends.
- Cymbals or a choir hurt pitch with separation bypassed.
- The MMS aligner's weights are non-commercial (CC-BY-NC 4.0).
"""
