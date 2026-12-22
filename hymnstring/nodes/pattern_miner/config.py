"""The pattern miner's settings, in one place.

Tuned on the choose seeds 3000-3149 only (150 planted hymns, 379 planted patterns; one pattern is 0.0026), plain
(the gate, D12) and with `realistic` (reported, no bar). With these values plain found 379/379 = 1.000 and real
379/379 = 1.000; realism found 209/379 = 0.551 and real 214/230 = 0.930. Only LENGTH_TOL moved from its start (0.45:
plain 0.997 and 0.997, realism 0.599 and 0.951): every other setting is flat on plain across its bounds or worse at
the ends, so it kept its starting value. Each comment gives plain found and real, then realism found and real, with
that one setting moved and the rest as here. Confirmed once on 3150-3299: see "Known limits" in __init__.py.
"""

# the middle share of a note whose voiced frames give its fallback pitch; 0.4 gives plain 1.000/1.000, realism
# 0.551/0.930; 0.6 plain 1.000/1.000, realism 0.554/0.935 (0.3 to 0.8 all plain 1.000/1.000)
MID = 0.5
# the fewest voiced frames in that middle for a fallback pitch; 1 and 3 give plain 1.000/1.000, realism 0.551/0.930;
# 5 plain 0.995/1.000, realism 0.549/0.929
MIN_FRAMES = 2
# an adjacent interval at least this big is a move, for the yardstick; 35 gives plain 1.000/1.000, realism
# 0.551/0.939; 45 plain 1.000/1.000, realism 0.554/0.931 (25 to 60 all plain 1.000/1.000)
MOVE_MIN_CENTS = 40.0
MIN_MOVES = 8  # the fewest moves a section needs for its own yardstick
SLACK_S = 0.5  # how far past the pitch track's end a note may start

# Matching (similar.py). The four fixed settings below are never tuned: the test set (Task 5) depends on them.
MIN_NOTES = 5  # the fewest notes in each occurrence of an exact match
MIN_NEAR = 8  # the fewest notes in each occurrence of a match with an edit
AUDIO_EDITS = 1  # edits allowed when the audio alone finds the match
SEEDED_EDITS = 2  # edits allowed when a text or library seed says where to look
# two intervals agree when they differ by at most this many yardsticks; 0.35 gives plain 1.000/1.000, realism
# 0.528/0.932; 0.45 plain 1.000/1.000, realism 0.580/0.937 (0.25: plain 0.995/1.000; 0.5: realism 0.612/0.951)
PITCH_TOL = 0.4
# two lengths agree when their log2 differ by at most this. Below log2(4/3) = 0.415, so a note sung as 3 + 1 half
# notes for a written 4 is a split, not a 4 matched by its 3 (seed 3077). 0.40 gives plain 0.997/1.000, realism
# 0.538/0.925; 0.42 plain 0.997/0.997, realism 0.567/0.944 (0.405 to 0.414 all plain 1.000/1.000; 0.45 plain
# 0.997/0.997, realism 0.599/0.951; 0.585 plain 0.997/0.997, realism 0.691/0.961)
LENGTH_TOL = 0.41

# Kinds (patterns.py)
# the offset in yardsticks between occurrences that counts as a level change; 0.55 gives plain 1.000/1.000, realism
# 0.554/0.935; 0.65 plain 1.000/1.000, realism 0.551/0.930 (0.4 to 0.8 all plain 1.000/1.000; 0.8 realism 0.530/0.897)
RISE_MIN = 0.6
OCC_IOU = 0.5  # the note-range intersection over union at which two ranges are one occurrence
# how far into a library span, in half notes, a note may start early or late; 0.2 gives plain 1.000/1.000, realism
# 0.551/0.930 (kind right 369 of 379, against 370 here); 0.3 plain 1.000/1.000, realism 0.551/0.930
EDGE_HALF_NOTES = 0.25
