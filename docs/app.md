# The pipeline app

A local page that takes a recording and its Coptic text, runs the Slice C pipeline with a live step-by-step status, and
ends on the review page. It serves `127.0.0.1` only and needs nothing beyond the repo's Python environment.

## Start it

    .venv/bin/python -m hymnstring.app            # opens the page in your browser
    .venv/bin/python -m hymnstring.app --no-browser --port 8765 --library DIR

It prints the page's address (`http://127.0.0.1:<port>/`). Ctrl-C stops a run in progress and exits. `--library` is the
folder the review page saves fixes to (default `work/library`).

## The four sections

1. **Your hymn.** Choose the recording (mp3, wav, flac, m4a, ogg; 300 MiB at most) and paste the text or load it from a
   `.txt` file (256 KiB at most). The text must be Greco-Bohairic Coptic, one hymn line per line, with no title, verse
   numbers or Latin letters. **Check** uploads the recording and tests both. A bad line is named under the form
   (`the text: line 2: …`) and nothing runs.
2. **Before it runs.** The number of lines and how many Claude calls pronunciation needs. Two buttons:
   **Write with Claude** (names the typical and the largest number of calls; they use your Claude Code login and your
   plan) and **Write with rules only** (only the pronunciation calls, or none). The server computes the cap; a run never
   makes more live calls than the button names. Answers already recorded replay free.
3. **Working on it.** One row per step: ○ waiting, a spinner while running, ✓ done with its time, ✓ "from an earlier run"
   when a finished step was reused, ✗ failed. The "write the notation" row shows its line and try. **Cancel** stops the
   pipeline (it gets Ctrl-C first, so it logs its calls). Reloading the page, or opening a second tab, shows the live run.
4. **Result.** Done: how many lines were written, how many pass the playback check, how many are flagged, the Claude calls
   this run made, the note that the strings are "written by the chain, not reviewed by a cantor", and **Open the review
   page** (new tab: synced playback, fixes). Stopped early (a usage limit, say): **Resume** continues with the calls
   left of the cap, never more. Failed: the last lines of the log in red and **Start again**.

## Where files go

`work/app/<job>/` holds `recording.<ext>`, `text.txt`, `progress.jsonl`, `run-log.txt` and `run/` (the pipeline's own
output). The job name comes from the recording and the text, so the same pair again reuses the folder: finished steps are
reused and recorded answers replay with no new calls. Uploads in flight sit in `work/app/.incoming/`. Nothing under
`work/` is committed.

## Limits

- One run at a time; a second Check or Run while one is going is refused (409).
- Local only: other hosts and other websites get 403.
- The MMS aligner's weights are licensed for non-commercial use only (CC-BY-NC 4.0).
- The strings are not reviewed by a cantor. The known limits of the pipeline itself are in `docs/slice-c.md`.

## Manual check (about 10 minutes; no browser automation covers the page)

1. Start the app. The page opens on "Your hymn" with an empty form.
2. Choose a recording and a text file; the textarea fills. Click **Check**: the button reads "Checking…", then section 2
   shows the line count and both buttons with their call counts.
3. Add a title line to the text and Check again: the message names the line and you stay on section 1.
4. Click **Back**, fix the text, Check, click **Write with rules only**. The steps appear; the running row has a spinner
   and its time counts; finished rows get ✓ and a time. The overall time counts up.
5. When it finishes: the counts, the "not reviewed by a cantor" note and **Open the review page**. The link opens a new tab;
   play a line and check the highlight follows.
6. Run the same pair again: steps show "from an earlier run".
7. Start a run and reload the page mid-run: the live steps come back. Open a second tab and try to run: refused.
8. Click **Cancel** mid-run: "Cancelled." and **Start again**. Check that no `hymnstring.slice_c` process is left (`ps`).
9. Narrow the window to laptop width: nothing overflows.
