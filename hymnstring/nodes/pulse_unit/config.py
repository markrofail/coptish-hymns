"""The pulse_unit node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns sung, the pitch node, then the
onset node with the true syllable times. With these values, in verse mode on the onset node's notes,
389/399 = 0.975 of true sections are within 10% (0.982, 0.979, 0.958 and 0.979 at wobble 0, 5, 10
and 15%); with the whole hymn as one verse 0.977; on the true notes 1.000. The plan's start values
gave 0.950, 0.950 and 0.992. Each comment gives the verse-mode dev share with that one setting moved
(for PRIOR, several weights at once, as the comment says) and the rest as here. One section is 0.0025, so differences of a section or two are noise.
Those numbers were taken with the old absolute-gain cuts; the cut and confidence settings from SIG_CUT
down are the redesign's start values and are tuned on dev seeds after that.
"""

LENGTHS = (1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 2, 3, 4)  # note lengths, in half notes
# their prior weights (normalised in code); the start values (0.04, 0.04, 0.08, 0.04, 0.30, 0.30,
# 0.10, 0.10) give 0.970, fast weights halved again 0.975 (one verse 0.980), 3 and 4 at 0.10 0.970
PRIOR = (0.03, 0.03, 0.06, 0.03, 0.30, 0.30, 0.15, 0.15)
# spread of a duration about length x unit, in natural-log units; 0.06 gives 0.977 but more stray
# sections (467 against 399 true; one verse 0.972), 0.08 gives 0.970
SIG = 0.07
UNIT_MIN_S = 0.08  # shortest candidate half note
UNIT_MAX_S = 1.2  # longest candidate half note
GRID = 500  # number of log-spaced candidate units
MIN_DURATION_S = 0.03  # shorter durations are dropped
# fewest durations a section may have; 20 gives 0.972, 25 0.967, the start value 30 0.965
MIN_NOTES = 22
# a breath this many half notes long, by the whole text's unit, is a candidate cut; 4 (the start
# value) gives 0.972 with more stray sections, 8 gives 0.975
LONG_PAUSE_HALVES = 6.0
# Sections are cut with a wider spread than the unit is fitted with, and gains are per note, so that
# a long section needs no more evidence per note than a short one. Start values, settled in Task 4.
SIG_CUT = 0.10
# a candidate cut (verse start or long pause) is kept when the log-likelihood gain per note in the
# merged pair is at least this
CUT_GAIN_PER_NOTE = 0.10
# a cut anywhere else, a change of pace inside a section, needs this gain per note
INNER_GAIN_PER_NOTE = 0.30
MAX_INNER_CUTS = 1  # inner cuts per section
MIN_FOR_CONFIDENCE = 5  # fewer durations than this give a section confidence 0
# which signal gives a section's confidence: "split" (agreement of its two halves), "fit" (how well
# the comb explains its durations) or "min" of the two
CONFIDENCE_RULE = "fit"
FQ_LOW = -1.0  # fit quality at or below this gives confidence 0
FQ_HIGH = 0.0  # fit quality at or above this gives confidence 1
