"""The round-trip check's settings, in one place."""

TRACK_SLACK_S = 0.5  # how far outside a phrase's syllable times its pitch frames may still count for it
DRIFT_CAP_CENTS_PER_S = 0.6  # the hymn-wide linear drift fitted to the track is clipped to this (36 c/min)
FOLD_CENTS = 900  # a residual beyond this is an octave jump of the tracker and is folded by whole octaves
SNAP_MIN_LOG = 0.15  # a phrase may snap only to a neighbouring step section whose step differs by this much (log)
SNAP_MARGIN = 0.7  # ... and only when its median error there is below this share of the error at its own step
MERGE_LOG = 0.05  # adjacent step sections whose steps differ by less than this (log) are one offset unit
REFIT_MIN_NOTES = 6  # a step section needs this many measured notes before its step is refitted
