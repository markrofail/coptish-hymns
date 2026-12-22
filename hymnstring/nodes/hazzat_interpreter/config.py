"""The interpreter's settings. Starting values; Task 7 tunes the two marked baseline-only."""

MAX_TRIES = 3
SAMPLE_HALF_NOTES = 0.25  # contour spacing
MID_SHARE = 0.6  # the middle share of a candidate whose voiced frames give its pitch
MIN_VOICED_FRAMES = 3
VIBRATO_OVERLAP = 0.5  # the share of a candidate a vibrato span must cover
GLIDE_LOOKAHEAD_S = 0.1
SAME_STEPS = 0.5
LEAP_STEPS = 1.5
ABRUPT_MS = 25  # baseline only; tuned in Task 7
FAST_HALF_NOTES = 0.75  # baseline only; tuned in Task 7
VIBRATO_GLIDE_MS = 10  # baseline only: extra glide a vibrato note's wobble adds to an abrupt move after it
