# Slice D (fixes feed back into the library, and a second run uses them)

`python -m hymnstring.slice_d` saves corrections into a separate hymn library, then the same hymn is run again with that library. The plan is `docs/superpowers/plans/2026-12-24-slice-d.md`.

**Every figure here is a stand-in's (Claude readers A, B and C), not a cantor's.** Nothing was approved by a cantor. "Stand-in, not a cantor" is the label on every line the commands print.

## What it does

- `feed` saves a run's corrections (stand-in, not a cantor) into a library folder. Each saved fix and each approval names its recording, which is the audio file's sha256.
- A second run of the same hymn gets that library with `--library`. For a phrase a reviewer fixed or approved **on the same recording**, the interpreter writes it back unchanged, with no Claude call. On any other recording a fix is only a hint in the prompt. A reused phrase still gets its round-trip check and is flagged on the page if it fails.
- `compare` reports the Done-when for run 2 against run 1: fewer phrases not accepted, and no more syllables not accepted.

## Feeding fixes

- **Stand-in fixes** (not a cantor) go to a separate library, never into `work/slice-c` and never into the default library:
  `.venv/bin/python -m hymnstring.slice_d feed --run RUN --corrections FILE --library DIR`
  `--approvals SETTLED` also saves the stand-in's accepted phrases (its `settled.json`) as approvals.
- **Your own page fixes** go to `--library`, labelled by reviewer name. Start the review page with the serve command Slice C prints. It now carries `--recording <sha256>`, so fixes saved there name the recording. The page has a **Mark as right** button: it saves a phrase as approved.
- The next run of the same recording writes every fixed or approved phrase back without a call. A different recording gets them as hints.

## Run 2 (stand-in, not a cantor)

1. `prepare --from RUN1 --out DIR` copies run 1's stage files, so the evidence stages are identical and only the library differs.
2. Run the interpreter on that folder with `--library`. Claude calls are needed only for phrases with no same-recording fix or approval.
3. `settle-packet` asks reader C only about phrases whose proposals changed. `retest-packet` asks C again about phrases already settled, to measure its noise.
4. `compare` writes the report.

## Reading the report

The first line says HOLDS or DOES NOT HOLD (stand-in, not a cantor). The report gives:
- **The bar:** phrases not accepted (corrected plus unreviewed) and syllables not accepted, run 1 against run 2.
- **The circularity sentence:** "Same recording, same stand-in: the saved fixes are the references reader C chose, so this gain is an upper bound, not evidence that fixes carry to another recording."
- **Held-out reader D:** tokens matched against a reader who never chose a fix. A and B are the ceiling.
- **C's retest:** how often C picks the same proposal when shown the same choices twice (the noise floor).
- **The copy share:** how many newly accepted phrases with a saved fix copy it exactly.
- Also: the reuse line (phrases written back without a call), phrases accepted in run 1 but corrected in run 2, and the round trip.

## Known limits

- Generalisation to another recording is unmeasured (owner's Q2): the second recording is the first job after Slice D.
- Fixes stay hints on other recordings, and run 2 showed that hints alone did not reduce corrections (stand-in, not a cantor).
- A fix that the measurements disagree with is kept and flagged, not dropped.
- The "Mark as right" button is not yet checked in a browser (`hymnstring/review/MANUAL_CHECK.md` step 14, with the rest of the manual check).
