"""The round-trip check's settings, in one place."""

TRACK_SLACK_S = 0.5  # how far short of the last syllable's end the pitch track may fall and still be accepted
DRIFT_CAP_CENTS_PER_S = 0.6  # the hymn-wide linear drift fitted to the track is clipped to this (36 c/min)
FOLD_CENTS = 900  # a residual beyond this is an octave jump of the tracker and is folded by whole octaves
SNAP_MIN_LOG = 0.15  # a phrase that fails at its own step (compare.draw_and_judge) may snap only to a neighbouring
# step section whose step differs by this much (log)
SNAP_MARGIN = 0.7  # ... and only when its median error there is below this share of the error at its own step
MERGE_LOG = 0.05  # adjacent step sections whose steps differ by less than this (log) share their offsets (one unit per
# chain); each is still drawn at its own step
REFIT_MIN_NOTES = 6  # a step section needs this many measured notes before its step is refitted

# The phrase rule. Steps and half notes only: nothing here is a semitone, an absolute pitch or a tempo.
# Dev figures (Task 5, seeds 0-299 | 300-599, plain hymns with the true step and pulse, the pitch node's track): every
# value below is the spike's, kept because each plain/true Done-when bar holds on both halves with it. "Correct at
# most" is the largest value any phrase of a correct string reached there; the catch shares are in the Task 5 report.
RUN_HALF_NOTES = 1.25  # a phrase fails when this long a stretch of its voiced frames is more than RUN_BAD_STEPS off;
# dev correct at most 0.98 | 0.90 (slides between distant levels, not tracker noise)
RUN_BAD_STEPS = 0.5  # how far off a frame is "off", in steps
RUN_TIME_TOL = 0.25  # a frame is also fine when the line is right within this many half notes of it, in time; a
# motif use is placed with the line moved as a whole by up to this much (compare.motif_pairs)
RUN_MAX_GAP_FRAMES = 2  # unvoiced frames bridged inside a run
MED_STEPS = 0.4  # a phrase fails when its median error is over this, in steps, a vibrato note counted at its centre;
# dev correct at most 0.24 | 0.18 (frame by frame, as before Task 5: 0.35 on 0-199, 0.47 on held-out 1862)
JOIN_STEPS = 0.3  # ... or when its median error jumps this much from the phrase before it in the same chain and unit;
# dev correct at most 0.09 | 0.11
MOTIF_STEPS = 0.35  # two uses of a motif in one merged step section must agree to this, in steps
# (cents over the pair's mean step). A merged section chains adjacent input sections within MERGE_LOG, so it can span
# steps further apart than that (dev seed 209: 229, 219, 209 cents). Dev 0-299 | 300-599, true inputs, the pitch node's
# track: correct strings reach 0.23 | 0.30 steps at most (Task 6, each use placed within RUN_TIME_TOL; 0.21 | 0.29
# frame by frame), both within one input section and across merged input sections, against this bar
MIN_FRAMES = 5  # a phrase needs this many compared frames for any of the statistics
DRIFT_SUSPECT = 0.15  # a step section whose refitted step differs from its estimate by this share is suspect; dev
# correct at most 0.03 | 0.03; with the step x1.25 at least 0.16 | 0.17, x0.8 at least 0.21 | 0.20 (largest section)
PULSE_SUSPECT = 0.35  # the pulse unit is suspect when the median |log(phrase span / (written length x unit))| is
# over this; dev correct at most 0.04 | 0.04; pulse x2 at least 0.67 | 0.66, x0.5 at least 0.66 | 0.67. The node's pulse
# is over it on 5 of 600 dev hymns, where it doubled the unit; halved, those pass, so the x0.5 bar misses them
RESOLUTION_HALF_NOTES = 10  # the smallest change of line the check can be relied on to find
