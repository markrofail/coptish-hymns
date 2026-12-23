# Slice C (your recording and its Coptic text, to the review page)

`python -m hymnstring.slice_c` takes a recording and the Unicode Coptic text of the hymn and writes string notation for it, with a review page you open in a browser. The plan is `docs/superpowers/plans/2026-12-23-slice-c.md`.

**Nothing it writes is cantor-approved.** The strings are "written by the chain, not reviewed by a cantor". The plan's review of them uses a stand-in (Claude readers), labelled "stand-in, not a cantor"; it is never counted as a cantor's approval.

## What it does

Every real node runs in order on your files: separation (bypassed, so pitch and pulse hear the full mix), pitch, text preparation, pronunciation, the lyric aligner, note onsets, pulse, step size, the pattern miner, the hazzat interpreter, the round-trip check, the syllable check and the review page. Claude is used in two places: for the pronunciation exceptions, and as the interpreter that writes each phrase. `--interpreter baseline` writes with rules instead and calls no Claude.

## What you need

- The recording, in any format ffmpeg reads.
- The text as UTF-8: one hymn line per line of Unicode Coptic, in Greco-Bohairic. Old Bohairic is not supported: text preparation refuses it. Only Coptic letters, punctuation, the jinkim (U+0300) and the overline (U+0305) are accepted. A title line, verse numbers or Latin or Arabic letters are refused: the command exits 2 with `the text: line N: … is not a Coptic letter` (or similar), naming the line, and runs nothing. A `HymnText` `.json` also works.
- Claude Code signed in, if you want to record Claude's answers. Replay and the baseline need nothing.

## Steps

1. **Estimate.** Calls nothing:
   `.venv/bin/python -m hymnstring.slice_c --audio <recording> --text <text> --estimate`
   It prints the live calls pronunciation still needs, the phrase count, and "most one run can spend: N calls".
2. **Record.** Take N from the estimate (or more, but not less):
   `HYMNSTRING_LLM=record .venv/bin/python -m hymnstring.slice_c --audio <recording> --text <text> --max-calls N`
   Without `--max-calls`, recording is refused and nothing is called. The result goes to `<work>/slice-c/<recording name as a lowercase slug>/` unless you give `--out`. A name with no ASCII letters or digits, or any non-ASCII character, gets `-<8 hex of the recording's digest>` added. If that folder already holds a different recording, the command exits 2 and asks for `--out`.
3. **Open the page.** The command prints `page: …/claude/page.html`. Open it in a browser.
4. **Fix phrases.** The command prints a `to fix phrases and save them:` line, which is a `hymnstring.review` serve command. Run it, correct a phrase on the page and save. Open the address it prints (`http://127.0.0.1:<port>/`) in a browser, not `page.html`: the fix forms post to that server. Fixes are saved to the library folder (`--library`, else `<work>/library`). The library is off in runs unless you give `--library <that folder>`; with it, the interpreter sees each saved fix as context and still writes the phrase again, which needs new calls. The review page always starts from the command's string, not from your saved fixes. Slice D is where fixes feed back properly.
5. **After a usage limit.** The run ends `unfinished` (exit 3) and tells you how many live calls the folder has made. Run the same command again with `--max-calls` set to what is left of your cap: recorded answers replay free and finished stages are reused. If nothing is left, stop and decide whether to raise the cap.
6. **Replay is free.** Without `HYMNSTRING_LLM=record`, the same command replays recorded answers and makes no call. A missing recording ends the run `unrecorded`; to fix that, rerun with `HYMNSTRING_LLM=record` and `--max-calls N`.

Exit codes: 0 done and every phrase passes or is flagged; 1 done but the syllable check or the flagging failed; 2 bad input or a crash; 3 unfinished.

## Reading the result

The command prints, and `<out>/<interpreter>/summary.json` holds:

- **passed**: the phrase's string, played back through the synthesiser and heard again, matches your recording within the round-trip bars.
- **flagged**: it failed the check. The page shows it with its errors (for example "median error 0.67 steps") so you can fix it. A flagged phrase is a finished phrase that needs a look, not a crash.
- **fallback**: the interpreter could not write a parsable phrase and the rule-based writer wrote it. The command prints the count (0 is normal).
- **caveats**: notes on a phrase, such as "step suspect: refitting section … moves its step from 148 to 113 cents". They mean the step or pulse for that part is uncertain.
- **syllable check**: every syllable of your text appears once, in order, under the strings. It must say `ok`.
- **audio not in the text**: stretches the aligner put outside the text (an introduction, a repeat, applause). They are not written as phrases.

## First result

The Doxologies' Conclusion (2026-12-23), with Claude:

- 16 phrases: 13 pass the round-trip check and 3 are flagged on the page (with the rule-based writer alone, 5 pass and 11 are flagged); none fell back to the rule-based writer.
- Every syllable appears once, in order (158).
- 28 live calls: the first run stopped after 2 on a Pro usage limit, and the same command with `--max-calls 46` finished it. Claude needed 1 try on 8 phrases, 2 on 5 and 3 on 3.
- Replaying the recorded run cost nothing and gave the same page — until the onset fix below.

**Note (2026-12-24): the onset fix changed these figures.** The note-onset node now moves a syllable start that has no onset cue of its own to the nearest onset it finds, and the fallback always writes every syllable. Because the onset node changed, the onset, pulse, step and pattern-miner stages rerun on any recording the next time you run the command. Claude then sees different evidence, so Claude runs recorded before this date (the Conclusion run above, and any you made on your own recordings) no longer replay: a replay reports `unrecorded`, and running with Claude again costs new calls (use `--estimate` first). With the rule-based writer alone, the Conclusion now passes 6 phrases and flags 10 (it was 5 and 11). Slice C's second Claude run will update the figures above.

These strings are written by the chain and have not been reviewed by a cantor. Slice C's review is done by a stand-in (Claude readers), never counted as a cantor's approval.

## The folder and reuse

`<out>/` holds each stage's `<stage>.in.json` and `.out.json` and a `.code.txt` fingerprint, `runs.jsonl` (one line per run, with its live calls) and one subfolder per interpreter with `page.html`, `summary.json` and the string. A stage is reused when its input and the fingerprint of its code are unchanged. The fingerprint follows each node's imports; for a change those cannot see, bump `SLICE_C_VERSION` in `hymnstring/slice_c/stages.py` by hand.

**Never pass `--fresh` on a resume.** Audio stages are not bit-reproducible, so a fresh run changes the inputs, the recorded answers no longer match and the run would need the calls again. Use `--fresh` only to start over on purpose.

## Known limits

- The pulse unit and step on real singing are uncertain. Which unit is right needs a cantor; the command reports its measure and a confidence, and often a caveat.
- On the Conclusion the pattern miner found no pattern, so the string has no shared patterns.
- A recording that repeats, skips or adds lines mid-hymn misaligns: the aligner has "stars" (free audio) only at the ends of the text, not in the middle.
- Cymbals or a choir hurt pitch, because separation is bypassed and pitch hears the full mix.
- The MMS aligner's weights are licensed for non-commercial use only (CC-BY-NC 4.0).

## The review page's manual check (Q4)

The page's in-browser check, `hymnstring/review/MANUAL_CHECK.md` (about 15 minutes), is still open. Please walk through it the first time you open your own page.
