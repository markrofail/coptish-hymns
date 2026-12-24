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

R1 (the same, with Claude, 2026-12-23, code 83a3ea8; its replay is identical at 416a563): 16 phrases, 13 pass the
round trip, 3 are flagged on the page, 0 by the fallback; tries 8 × 1, 5 × 2, 3 × 3; 28 live calls (2 before a Pro
usage limit, 26 on the resumed run; 27 answered), about 1.75 calls per phrase; thinking on in every call (mean about
5,300 thinking tokens, far more than on synthetic hymns). These strings are written by the chain, not reviewed by a
cantor.

R2 (the same, 2026-12-24, after the onset fix; replays identically): 13 pass, 3 flagged (p5, p6, p10), 0 by the
fallback; 24 live calls (52 of 150 in all); thinking on in 24 of 24 calls.

Stand-in review (2026-12-24; stand-in, not a cantor; `hymnstring.slice_c.standin`): the Done-when holds. 13 corrections,
all traced to a node (note_onsets 8, lyric_aligner 2, pulse_unit 2, step_size 1); acceptance 3/16 phrases, 52/158
syllables, 258/498 tokens. The stand-in string's round trip is 5/16 joined (the chain's 13/16), 8/16 with joins dropped
(14/16) and 10/16 redrawn with the readers' own step (13/16): not like for like, and the chain's string was selected
against that check. The readers' half-note grid doubles across verses, 7 of 13 references are marked "not sure", and
the readers read the same pitch track the chain used, so these figures show the method works, not that a node is wrong.

Known limits:
- The pulse unit and step on real singing are uncertain; which unit is right needs a cantor.
- The miner found no pattern on the Conclusion.
- A recording that repeats, skips or adds lines mid-hymn misaligns, because the aligner has stars only at the ends.
- Cymbals or a choir hurt pitch with separation bypassed.
- The MMS aligner's weights are non-commercial (CC-BY-NC 4.0).
"""
