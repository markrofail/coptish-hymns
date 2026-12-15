"""The step_size node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns with drift sung, plain (set A) and with
`realistic` (set B, as `evaluate --realism`), then the pitch node, the onset node with the true syllable times, the
pulse node in verse mode, then this node. With these values 399/399 = 1.000 of true sections are within 10% on A
(within 20% 1.000, no step 0, a factor of 2 off 0) and 315/399 = 0.789 on B (within 20% 0.910, no step 0, factor 2
0.018). That rests on cutting each pulse section again where the step changes (the last three settings): the pulse
merges adjacent verses of like pace while the synthesiser draws a new step for every tempo section, and with one
step per pulse section (MAX_STEP_CUTS 0) the chain scores A 0.882 and B 0.707. With the true pulse sections A 1.000
and B 0.840; on the true pitch track, notes and pulse sections A 1.000 and B 0.812 (without the cuts 0.837 and
0.815). Each comment gives the A and B chain shares with that one setting moved and the rest as here. One section
is 0.0025, so differences of a section or two are noise.
"""

MID = 0.5  # the middle share of a note whose pitch counts; 0.4 gives A 0.992 and B 0.742, 0.6 A 0.997 and B 0.774
# the fewest voiced frames in that middle; 5 gives A 0.992 and B 0.762, 6 A 0.995 and B 0.774, 8 A 0.997 and B 0.759
MIN_FRAMES = 7
# the widest p90 to p10 spread of a held note; 40 and 100 give A 0.997 and B 0.779 (not moved: the redesign tuned
# only its own settings)
SPREAD_CENTS = 60.0
MOVES = (1, 2, 3, 4, 5, 6)  # whole numbers of steps an interval may span
# their prior weights (normalised in code); (0.4, 0.25, 0.15, 0.1, 0.05, 0.05) gives A 0.997 and B 0.739,
# (0.6, 0.2, 0.08, 0.05, 0.04, 0.03) A 0.997 and B 0.784
MOVE_PRIOR = (0.5, 0.25, 0.1, 0.07, 0.04, 0.04)
# the prior share of "no move" between adjacent notes; 0.4 gives A 1.000 and B 0.777, 0.6 A 1.000 and B 0.789,
# 0.7 A 1.000 and B 0.779 (the old 0.3, tuned on exact synthetic singing, gave B 0.694 before the redesign)
RESUNG_SHARE = 0.5
# spread of an interval about a whole number of steps; 25 gives A 1.000 and B 0.772, 35 A 0.992 and B 0.779
SIG_CENTS = 30.0
# likelihood floor of one interval, against 1 for a perfect fit, so one that fits no whole number of steps (a
# leap past MOVES, a note cut mid-glide) can't drag the step (ruling S4); 1e-300 (no floor) gives A 0.987 and
# B 0.784, 0.01 A 1.000 and B 0.784, 0.05 A 1.000 and B 0.774, 0.1 A 0.995 and B 0.737
OUTLIER_FLOOR = 0.03
STEP_MIN_CENTS = 40.0  # smallest candidate step
STEP_MAX_CENTS = 600.0  # largest candidate step
GRID = 500  # number of log-spaced candidate steps
MIN_INTERVALS = 8  # the fewest intervals that give a step; 6 and 12 give the same shares
MOVE_MIN_CENTS = 25.0  # an interval this big or more counts as a move; too few moves give no step
# a section whose median move is more than this many fitted steps gets no step (ruling S6); without it the shares
# are the same (B factor 2 0.015)
MAX_MOVE_STEPS = 3.0
# The comb is fitted only near a guess from how the held pitches cluster.
# Gaussian bandwidth of the density of held pitches, on a 1-cent grid; 15 gives A 1.000 and B 0.764, 22 A 1.000
# and B 0.754
CLUSTER_BW_CENTS = 18.0
# a density peak counts when it is at least this share of the highest; 0.1 gives A 0.997 and B 0.784, 0.2 A 0.995
# and B 0.784
CLUSTER_MIN_DENSITY = 0.15
# two adjacent peaks merge when the valley between is above this share of the lower one; 0.7 and 0.9 give A 1.000
# and B 0.769 (0.9 with factor 2 at 0.023)
CLUSTER_MERGE = 0.8
# the comb is fitted on steps within [guess / window, guess * window]; 1.05 and 1.075 give A 1.000 and B 0.774,
# 1.125 A 1.000 and B 0.782 (factor 2 0.023), the Task 3 start value 1.15 A 1.000 and B 0.779 (factor 2 0.020),
# 1.2 A 1.000 and B 0.767
CLUSTER_WINDOW = 1.1
# a move is a hit when within this many steps of a whole number of steps; 0.2 gives A 1.000 and B 0.792 but a
# weaker confidence (AUC on B 0.76 against 0.79), 0.3 A 1.000 and B 0.789 (factor 2 0.023)
HIT_TOL = 0.25
# the fit near half the windowed step replaces it only when its hit share is this much higher; it is there for close
# levels (40 to 60 c), which dev lacks: 0.15 gives A 0.997 and B 0.779 (factor 2 0.030), 0.25 A 1.000 and B 0.792,
# 0.3 A 1.000 and B 0.794 (factor 2 0.008), no race A 0.995 and B 0.794 (not moved: this task tuned only the cuts)
HALF_MARGIN = 0.2
# Each pulse section is cut again where the step changes (`cuts.inner_cuts` on the step table): a cut is kept where
# fitting the intervals on each side apart, each at its best step on the whole grid, gains at least STEP_CUT_GAIN
# in log-likelihood per interval of the piece it cuts.
# cuts per pulse section; 0 (one step per pulse section) gives A 0.882 and B 0.707, 1 A 0.997 and B 0.784, 3 the
# same as 2
MAX_STEP_CUTS = 2
# the gain per interval a cut needs; 0.03 gives A 1.000 and B 0.792 with more sections (408 on B), 0.075 A 0.997
# and B 0.757, 0.1 A 0.987 and B 0.744, 0.2 A 0.962 and B 0.709. The Conclusion stays one step section down to
# 0.03; at 0.02 it is cut in two (156.2 and 135.6 c, 1.15 apart)
STEP_CUT_GAIN = 0.05
# the fewest intervals on either side of a cut; 20 gives A 1.000 and B 0.764 (437 sections on B), 30 A 1.000 and
# B 0.779, but costs the true inputs on B 0.013 (0.815 to 0.802, against 0.003 here)
MIN_CUT_INTERVALS = 40
