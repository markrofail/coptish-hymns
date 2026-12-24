# Manual check of the review page

No automated test drives a browser, so playback, highlighting and the Save button have to be checked
by a person. The owner has no cantor yet, so the first run of this list is the owner's own, on a demo made
from synthetic audio. A real cantor's review comes later (PLAN.md, "What I need from you").

The Done-when itself ("a fix made on the page appears in the next run's library lookup") is proven by
`tests/test_review_end_to_end.py`; this list covers what that test cannot see.

1. Make the demo: `python -m hymnstring.review demo --out work/review-demo`.
   Expected: it prints "demo written to work/review-demo" and one `python -m hymnstring.review --in ... --text ... --library ...` command.
2. Run that printed command.
   Expected: one line, `http://127.0.0.1:<port>/`, and the program keeps running.
3. Open the address in a browser.
   Expected: the page shows the demo phrase `p1` in hazzat signs with its syllables under it, and an audio bar.
4. Press play.
   Expected: the syllable being sung, and its phrase, are highlighted in step with the sound, and move on as each syllable ends.
5. Click a lyric.
   Expected: the audio jumps to that syllable and keeps playing from there.
6. Drag the audio bar to the middle and let go.
   Expected: playback continues from there and the highlight follows (this needs the server's Range support).
7. Find the failed-phrase flag.
   Expected: `p1` is marked as failed, with the demo's message ("planted failure").
8. Open `work/review-demo/string.html` straight from disk (a `file://` address).
   Expected: playback and highlighting still work; Save is disabled, with a line explaining that saving needs the served page.
9. On the served page, enter a deliberately broken fix for `p1` (for example `2 ^ (`) and press Save.
   Expected: the parser's message appears next to the phrase; nothing is saved and the page does not reload.
10. Enter a valid fix written in hazzat signs (change the last hold from 4 to 6, using the signs the page shows) with a reviewer name, and press Save. After a save, the phrase's failed flag stays until the next round-trip run.
    Expected: the page reloads with the changed phrase, written in the canonical notation.
11. Stop the server (Ctrl-C), then run `python -m hymnstring.library lookup --text work/review-demo/prepared_text.json --library work/review-demo/library`.
    Expected: JSON with a correction for `p1` whose `after` is the fix from step 10 and whose `reviewer` is the name you entered.
12. Hand-edit `work/review-demo/render_input.json` so `syllable_times.syllables` has fewer entries than the phrase has syllables, then serve it again.
    Expected: the page shows a warning banner about the missing times, and still loads.
13. Right-to-left: edit `render_input.json` so the phrase `direction` is `"rtl"` and serve it again.
    Expected: the phrase reads right to left, and playback highlights each syllable in the right place, moving leftward.
14. Serve with the recording's digest (`--recording $(shasum -a 256 <audio file> | cut -d' ' -f1)` added to the step 2 command) and reload.
    Expected: each phrase has a "Mark as right" button (without `--recording` there is none). Enter a name in a Fix form, press the button: "marked as right" appears, and `library lookup` (step 11) then lists an approval for that phrase whose `recording` is the digest. A fix saved now also carries that `recording`.

Record the date, browser and result here when done:

- Date:
- Browser and version:
- Result (each step: pass or fail, and what was seen):

## Known limits

- After a restart the page starts from the `--in` string, not the saved fixes, so corrections do not chain across restarts. Nothing reads corrections yet.
- A motif used in two phrases cannot be changed one phrase at a time: both fixes are refused with `motif_shape`. A multi-phrase fix is a later feature.
