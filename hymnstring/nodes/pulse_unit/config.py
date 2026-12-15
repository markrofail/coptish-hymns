"""The pulse_unit node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns sung, the pitch node, then the onset node with
the true syllable times; plain (set A) and sung with `realistic` (set B, as `evaluate --realism`). With these
values, in verse mode on the onset node's notes, 384/399 = 0.962 of true sections are within 10% on A (within 20%
0.972, octave errors 0.020, 384 sections found against 399 true); with the whole hymn as one verse 0.817; on the
true notes 0.992. On B 316/399 = 0.792 are within 10% (within 20% 0.925, octave 0.013, 365 found); on the true
notes 0.897. The step node's chain on these sections scores 0.920 on A and 0.722 on B. The Task 2 start values
(SIG_CUT 0.10, CUT_GAIN_PER_NOTE 0.10) gave A 0.965 and B 0.784 here, but merged more (352 sections on B) and so
left the step 0.880 and 0.699. The Conclusion of the Doxologies, sung to one tune, stays one section (unit 0.161 s
in all four verses) with these values. Each comment gives the A and B dev shares with that one setting moved (for
PRIOR, several weights at once) and the rest as here. One section is 0.0025, so differences of a section or two
are noise.
"""

LENGTHS = (1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 2, 3, 4)  # note lengths, in half notes
# their prior weights (normalised in code); the old start values (0.04, 0.04, 0.08, 0.04, 0.30, 0.30, 0.10,
# 0.10) give A 0.965 and B 0.787, fast weights halved again A 0.960 and B 0.792, 3 and 4 at 0.10 A 0.965 and B 0.787
PRIOR = (0.03, 0.03, 0.06, 0.03, 0.30, 0.30, 0.15, 0.15)
# spread of a duration about length x unit, in natural-log units; 0.06 gives A 0.962 and B 0.782, 0.08 gives
# A 0.962 and B 0.802 (not moved: the redesign tuned only the settings below)
SIG = 0.07
UNIT_MIN_S = 0.08  # shortest candidate half note
UNIT_MAX_S = 1.2  # longest candidate half note
GRID = 500  # number of log-spaced candidate units
MIN_DURATION_S = 0.03  # shorter durations are dropped
# fewest durations a section may have; 18 and 20 give A 0.965 and B 0.792 and 0.789, 25 A 0.962 and B 0.792,
# 30 A 0.962 and B 0.797
MIN_NOTES = 22
# a breath this many half notes long, by the whole text's unit, is a candidate cut; 4 gives A 0.962 and B 0.782,
# 8 A 0.962 and B 0.789
LONG_PAUSE_HALVES = 6.0
# Sections are cut with a wider spread than the unit is fitted with, and gains are per note, so that a long
# section needs no more evidence per note than a short one. Fewer merges keep more true cuts, which the step
# node needs (its sections are these), but the Conclusion must stay one section. SIG_CUT 0.10 gives A 0.970 and
# B 0.794 (step 0.937 and 0.737), but the Conclusion splits into 5 sections, units 0.145 to 0.296 s; 0.12 gives
# A 0.960 and B 0.787 (step 0.882 and 0.709)
SIG_CUT = 0.11
# a candidate cut (verse start or long pause) is kept when the log-likelihood gain per note in the merged pair is
# at least this; 0.04 gives A 0.965 and B 0.794 (step 0.935 and 0.737), but the Conclusion splits into 3 sections
# (max/min 1.40); 0.06 gives A 0.962 and B 0.789 (step 0.887 and 0.714); 0.075 A 0.957 and B 0.792
CUT_GAIN_PER_NOTE = 0.05
# a cut anywhere else, a change of pace inside a section, needs this gain per note; 0.25 gives A 0.967 and
# B 0.792 with more sections (382 on B), 0.4 A 0.965 and B 0.794, no inner cuts A 0.957 (octave 0.025) and B 0.797
INNER_GAIN_PER_NOTE = 0.30
MAX_INNER_CUTS = 1  # inner cuts per section; 2 gives A 0.962 and B 0.792
MIN_FOR_CONFIDENCE = 5  # fewer durations than this give a section confidence 0
# which signal gives a section's confidence: "split" (agreement of its two halves), "fit" (how well the comb
# explains its durations) or "min" of the two. Chosen by AUC on B for telling sections within 10% from the rest:
# split 0.711, fit 0.734, min 0.732 to 0.737 by FQ_LOW and FQ_HIGH, a tie that goes to the simpler rule (on A,
# split 0.816 and fit 0.855)
CONFIDENCE_RULE = "fit"
# fit quality at or below FQ_LOW gives confidence 0, at or above FQ_HIGH 1; FQ_LOW -1.5 to -3 with FQ_HIGH 0 to
# 0.75 all give AUC 0.733 to 0.734 on B, the most from these; the start values -1.0 and 0.0 give 0.733 but pin
# a third of B's sections at 0
FQ_LOW = -1.5
FQ_HIGH = 0.5
