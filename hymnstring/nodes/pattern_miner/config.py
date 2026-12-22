"""The pattern miner's settings, in one place. Task 7 tunes them within the bounds the plan gives."""

MID = 0.5  # the middle share of a note whose voiced frames give its fallback pitch
MIN_FRAMES = 2  # the fewest voiced frames in that middle for a fallback pitch
MOVE_MIN_CENTS = 40.0  # an adjacent interval at least this big is a move, for the yardstick
MIN_MOVES = 8  # the fewest moves a section needs for its own yardstick
SLACK_S = 0.5  # how far past the pitch track's end a note may start

# Matching (similar.py). The four fixed settings below are never tuned: the test set (Task 5) depends on them.
MIN_NOTES = 5  # the fewest notes in each occurrence of an exact match
MIN_NEAR = 8  # the fewest notes in each occurrence of a match with an edit
AUDIO_EDITS = 1  # edits allowed when the audio alone finds the match
SEEDED_EDITS = 2  # edits allowed when a text or library seed says where to look
PITCH_TOL = 0.4  # two intervals agree when they differ by at most this many yardsticks (tuned by Task 7)
LENGTH_TOL = 0.45  # two lengths agree when their log2 differ by at most this (tuned by Task 7)

# Kinds (patterns.py)
RISE_MIN = 0.6  # the offset in yardsticks between occurrences that counts as a level change
OCC_IOU = 0.5  # the note-range intersection over union at which two ranges are one occurrence
EDGE_HALF_NOTES = 0.25  # how far into a library span, in half notes, a note may start early or late
