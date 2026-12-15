"""The step_size node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns with drift sung, plain (set A) and with
`realistic` (set B, as `evaluate --realism`), then the pitch node, the onset node with the true syllable times, the
pulse node in verse mode, then this node. With these values 367/399 = 0.920 of true sections are within 10% on A
(within 20% 0.945, no step 0.003, a factor of 2 off 0.023) and 292/399 = 0.732 on B (within 20% 0.875, no step 0,
factor 2 0.015). The chain is capped by the pulse node's sections: a majority-step oracle, which gives each pulse
section the true step of the true section it mostly covers, scores 0.937 on A and 0.892 on B, because the pulse
merges adjacent verses of like pace while the synthesiser draws a new step for every tempo section. With the true
pulse sections A 1.000 and B 0.837; on the true pitch track, notes and pulse sections A 1.000 and B 0.815. The Task 3
start values (CLUSTER_WINDOW 1.15) gave A 0.920 and B 0.722 with factor 2 at 0.030. Each comment gives the A and B
chain shares with that one setting moved and the rest as here. One section is 0.0025, so differences of a section or
two are noise.
"""

MID = 0.5  # the middle share of a note whose pitch counts; 0.4 gives A 0.917 and B 0.694, 0.6 A 0.917 and B 0.714
# the fewest voiced frames in that middle; 5 gives A 0.920 and B 0.699, 6 A 0.920 and B 0.704, 8 A 0.922 and B 0.714
MIN_FRAMES = 7
# the widest p90 to p10 spread of a held note; 40 gives A 0.912 and B 0.717, 100 A 0.912 and B 0.744 (not moved:
# the redesign tuned only its own settings)
SPREAD_CENTS = 60.0
MOVES = (1, 2, 3, 4, 5, 6)  # whole numbers of steps an interval may span
# their prior weights (normalised in code); (0.4, 0.25, 0.15, 0.1, 0.05, 0.05) gives A 0.917 and B 0.707,
# (0.6, 0.2, 0.08, 0.05, 0.04, 0.03) A 0.920 and B 0.722
MOVE_PRIOR = (0.5, 0.25, 0.1, 0.07, 0.04, 0.04)
# the prior share of "no move" between adjacent notes; 0.4 gives A 0.920 and B 0.729, 0.6 A 0.920 and B 0.737,
# 0.7 A 0.920 and B 0.732 (the old 0.3, tuned on exact synthetic singing, gave B 0.694 with CLUSTER_WINDOW 1.15)
RESUNG_SHARE = 0.5
# spread of an interval about a whole number of steps; 25 gives A 0.915 and B 0.719, 35 A 0.920 and B 0.727
SIG_CENTS = 30.0
# likelihood floor of one interval, against 1 for a perfect fit, so one that fits no whole number of steps (a
# leap past MOVES, a note cut mid-glide) can't drag the step (ruling S4); 1e-300 (no floor) gives A 0.900 and
# B 0.692, 0.01 A 0.920 and B 0.729, 0.05 A 0.920 and B 0.732, 0.1 A 0.920 and B 0.722
OUTLIER_FLOOR = 0.03
STEP_MIN_CENTS = 40.0  # smallest candidate step
STEP_MAX_CENTS = 600.0  # largest candidate step
GRID = 500  # number of log-spaced candidate steps
MIN_INTERVALS = 8  # the fewest intervals that give a step; 6 and 12 give the same shares
MOVE_MIN_CENTS = 25.0  # an interval this big or more counts as a move; too few moves give no step
# a section whose median move is more than this many fitted steps gets no step (ruling S6); on dev it turns one
# A section's factor-2 step into no step, and the shares are the same without it
MAX_MOVE_STEPS = 3.0
# The comb is fitted only near a guess from how the held pitches cluster.
# Gaussian bandwidth of the density of held pitches, on a 1-cent grid; 15 gives A 0.915 and B 0.699, 22 A 0.922
# and B 0.707
CLUSTER_BW_CENTS = 18.0
# a density peak counts when it is at least this share of the highest; 0.1 gives A 0.920 and B 0.727, 0.2 A 0.917
# and B 0.717
CLUSTER_MIN_DENSITY = 0.15
# two adjacent peaks merge when the valley between is above this share of the lower one; 0.7 gives A 0.917 and
# B 0.717, 0.9 A 0.915 and B 0.709
CLUSTER_MERGE = 0.8
# the comb is fitted on steps within [guess / window, guess * window]; 1.05 gives A 0.917 and B 0.737, 1.075
# A 0.915 and B 0.734, 1.125 A 0.917 and B 0.724, the start value 1.15 A 0.920 and B 0.722 with twice the
# factor-2 errors on B (0.030), 1.2 A 0.920 and B 0.709
CLUSTER_WINDOW = 1.1
# a move is a hit when within this many steps of a whole number of steps; 0.2 gives A 0.915 and B 0.732 but a
# weaker confidence (AUC on B 0.77 against 0.81), 0.3 A 0.920 and B 0.732
HIT_TOL = 0.25
# the fit near half the windowed step replaces it only when its hit share is this much higher; it is there for close
# levels (40 to 60 c), which dev lacks: 0.15 gives A 0.912 and B 0.722, 0.25 and 0.3 A 0.922 and B 0.734, no race
# A 0.922 and B 0.732
HALF_MARGIN = 0.2
# Each pulse section is cut again where the step changes: the pulse merges adjacent verses of like pace, and a
# merged pair may hide a step change. A cut is kept where fitting the intervals on each side apart gains at least
# STEP_CUT_GAIN in log-likelihood per interval of the piece it cuts, over the whole step grid.
MAX_STEP_CUTS = 1  # cuts per pulse section; 0 gives one step per pulse section
STEP_CUT_GAIN = 0.1  # log-likelihood gain per interval that a cut needs
MIN_CUT_INTERVALS = 30  # the fewest intervals on either side of a cut
