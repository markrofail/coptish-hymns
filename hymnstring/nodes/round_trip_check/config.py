"""The round-trip check's settings, in one place."""

TRACK_SLACK_S = 0.5  # how far outside a phrase's syllable times its pitch frames may still count for it
DRIFT_CAP_CENTS_PER_S = 0.6  # the hymn-wide linear drift fitted to the track is clipped to this (36 c/min)
FOLD_CENTS = 900  # a residual beyond this is an octave jump of the tracker and is folded by whole octaves
SNAP_MIN_LOG = 0.15  # a phrase may snap only to a neighbouring step section whose step differs by this much (log)
SNAP_MARGIN = 0.7  # ... and only when its median error there is below this share of the error at its own step
MERGE_LOG = 0.05  # adjacent step sections whose steps differ by less than this (log) are one offset unit
REFIT_MIN_NOTES = 6  # a step section needs this many measured notes before its step is refitted

# The phrase rule. Steps and half notes only: nothing here is a semitone, an absolute pitch or a tempo.
RUN_HALF_NOTES = 1.25  # a phrase fails when this long a stretch of its voiced frames is more than RUN_BAD_STEPS off
RUN_BAD_STEPS = 0.5  # how far off a frame is "off", in steps
RUN_TIME_TOL = 0.25  # a frame is also fine when the line is right within this many half notes of it, in time
RUN_MAX_GAP_FRAMES = 2  # unvoiced frames bridged inside a run
MED_STEPS = 0.4  # a phrase fails when its median error is over this, in steps
JOIN_STEPS = 0.3  # ... or when its median error jumps this much from the phrase before it in the same chain and unit
MOTIF_STEPS = 0.35  # two uses of a motif in one step section must agree to this, in steps
MIN_FRAMES = 5  # a phrase needs this many compared frames for any of the statistics
DRIFT_SUSPECT = 0.15  # a step section whose refitted step differs from its estimate by this share is suspect
PULSE_SUSPECT = 0.35  # the pulse unit is suspect when the median |log(phrase span / (written length x unit))| is over this
RESOLUTION_HALF_NOTES = 10  # the smallest change of line the check can be relied on to find
