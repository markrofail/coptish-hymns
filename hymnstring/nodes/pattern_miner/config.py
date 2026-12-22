"""The pattern miner's settings, in one place.

Tuned on the choose seeds 3000-3149 only (150 planted hymns, 379 planted patterns; one pattern is 0.0026), plain
(the gate, D12) and with `realistic` (reported, no bar). With these values plain found 378/379 = 0.997 and real
378/379 = 0.997 (the one miss, seed 3077, is the split limit under LENGTH_TOL); realism found 227/379 = 0.599 and
real 232/244 = 0.951. Every setting kept its starting value: each is flat on plain across its bounds or worse at the
ends, and the one plain gain on offer (LENGTH_TOL 0.41) cost realism, so it was rejected (controller ruling). Each
comment gives plain found and real, then realism found and real, with that one setting moved and the rest as here.
Confirmed once on 3150-3299 (at LENGTH_TOL 0.41): see "Known limits" in __init__.py.
Held-out 3300-3499, once, at these values: found 0.996, real 0.992.
"""

# the middle share of a note whose voiced frames give its fallback pitch; 0.4 gives plain 0.997/0.997, realism
# 0.599/0.951; 0.6 plain 0.997/0.997, realism 0.602/0.955 (0.3 to 0.8 all plain 0.997/0.997)
MID = 0.5
# the fewest voiced frames in that middle for a fallback pitch; 1 and 3 give plain 0.997/0.997, realism 0.599/0.951;
# 5 plain 0.992/0.997, realism 0.596/0.950
MIN_FRAMES = 2
# an adjacent interval at least this big is a move, for the yardstick; 35 gives plain 0.997/0.997, realism
# 0.599/0.955; 45 plain 0.997/0.997, realism 0.602/0.951 (25 to 60 all plain 0.997/0.997)
MOVE_MIN_CENTS = 40.0
MIN_MOVES = 8  # the fewest moves a section needs for its own yardstick
SLACK_S = 0.5  # how far past the pitch track's end a note may start

# Matching (similar.py). The four fixed settings below are never tuned: the test set (Task 5) depends on them.
MIN_NOTES = 5  # the fewest notes in each occurrence of an exact match
MIN_NEAR = 8  # the fewest notes in each occurrence of a match with an edit
AUDIO_EDITS = 1  # edits allowed when the audio alone finds the match
SEEDED_EDITS = 2  # edits allowed when a text or library seed says where to look
# two intervals agree when they differ by at most this many yardsticks; 0.35 gives plain 0.997/0.997, realism
# 0.562/0.935; 0.45 plain 0.997/0.997, realism 0.631/0.953 (0.25: plain 0.992/0.997; 0.5: realism 0.657/0.962)
PITCH_TOL = 0.4
# two lengths agree when their log2 differ by at most this; 0.42 gives plain 0.997/0.997, realism 0.567/0.944; 0.5
# plain 0.995/0.995, realism 0.633/0.958. Tried and rejected: 0.41 (0.405 to 0.414), under log2(4/3), joins seed
# 3077's 4 sung as 3 + 1, plain 1.000/1.000, but realism falls to 0.551/0.930 (0.585: plain 0.997/0.997, realism
# 0.691/0.961)
LENGTH_TOL = 0.45

# Kinds (patterns.py)
# the offset in yardsticks between occurrences that counts as a level change; 0.55 gives plain 0.997/0.997, realism
# 0.602/0.955; 0.65 plain 0.997/0.997, realism 0.599/0.951 (0.4 to 0.8 all plain 0.997/0.997; 0.8 realism 0.575/0.915)
RISE_MIN = 0.6
OCC_IOU = 0.5  # the note-range intersection over union at which two ranges are one occurrence
# how far into a library span, in half notes, a note may start early or late; 0.2 gives plain 0.997/0.997, realism
# 0.596/0.951 (kind right 369 of 378, against 370 here); 0.3 plain 0.997/0.997, realism 0.599/0.951
EDGE_HALF_NOTES = 0.25
