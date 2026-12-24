"""Slice D: feed Slice C's stand-in corrections into a separate hymn library, then run the same hymn again with it.

Every correction and every printed line says "stand-in, not a cantor": the reader was Claude, not a cantor.
Slice D never writes into work/slice-c and never uses the default library. (Figures: filled in by Task 7.)

    python -m hymnstring.slice_d feed --run RUN --corrections FILE --library DIR [--interpreter claude]
    python -m hymnstring.slice_d prepare --from RUN --out DIR
"""
