"""Slice D: feed Slice C's stand-in corrections into a separate hymn library, then run the same hymn again with it.

Every correction and every printed line says "stand-in, not a cantor": the reader was Claude, not a cantor.
Slice D never writes into work/slice-c and never uses the default library. 
Figures (stand-in, not a cantor, 2026-12-24), phrases not accepted of 16, run 1 against the second run:
  run 2 (fixes as hints): 13 -> 15, syllables 106 -> 112 of 158, tokens 258/498 -> 271/499: DOES NOT HOLD.
  run 2r (same-recording reuse): 13 -> 3, syllables 106 -> 4 of 158, tokens 258/498 -> 474/484: HOLDS.
Same recording, same stand-in: an upper bound, not evidence that fixes carry to another recording.

    python -m hymnstring.slice_d feed --run RUN --corrections FILE --library DIR [--interpreter claude]
    python -m hymnstring.slice_d prepare --from RUN --out DIR
    python -m hymnstring.slice_d settle-packet --run RUN2 --packet PKT --a … --b … --old-key K1 --old-decisions C1… --out DIR --key K2 --reused FILE
    python -m hymnstring.slice_d retest-packet --run RUN1 --packet PKT --a … --b … --old-key K1 --phrases p… --out DIR --key FILE
"""
