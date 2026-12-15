"""The step_size node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns with drift sung, then the pitch node, the onset
node with the true syllable times, the pulse node in verse mode, then this node. With these values 385/399 = 0.965
of true sections are within 10%. A majority-step oracle, which gives each pulse section the true step of the true
section it mostly covers, scores 0.962: a true section merged into a pulse section with another step is rarely
within 10%. With the true pulse sections 1.000; on the true pitch track, notes and pulse sections 1.000. The
plan's start values gave 0.927, 0.965 and 0.985. Each comment gives the whole-chain dev share with that one setting
moved and the rest as here. One section is 0.0025, so differences of a section or two are noise.
"""

MID = 0.5  # the middle share of a note whose pitch counts; 0.4 gives 0.962, 0.6 0.965
# the fewest voiced frames in that middle; the start value 5 gives 0.962 (true pulse sections 0.997), 6 and 8 0.965
MIN_FRAMES = 7
SPREAD_CENTS = 60.0  # the widest p90 to p10 spread of a held note; 40 and 100 give 0.962
MOVES = (1, 2, 3, 4, 5, 6)  # whole numbers of steps an interval may span
# their prior weights (normalised in code); (0.4, 0.25, 0.15, 0.1, 0.05, 0.05) and
# (0.6, 0.2, 0.08, 0.05, 0.04, 0.03) both give 0.960
MOVE_PRIOR = (0.5, 0.25, 0.1, 0.07, 0.04, 0.04)
# Start values of the pulse/step redesign (2026-12-15), to be settled on dev seeds with realism; the old
# values 0.3 and 15.0 were tuned on exact synthetic singing.
RESUNG_SHARE = 0.5  # the prior share of "no move" between adjacent notes
SIG_CENTS = 30.0  # spread of an interval about a whole number of steps
# likelihood floor of one interval, against 1 for a perfect fit, so one that fits no whole number of steps (a
# leap past MOVES, a note cut mid-glide) can't drag the step (ruling S4); 1e-300 (no floor) gives 0.927 with
# MIN_FRAMES 5, 0.01 gives 0.957, 0.02 and 0.05 0.962, 0.1 0.960
OUTLIER_FLOOR = 0.03
STEP_MIN_CENTS = 40.0  # smallest candidate step
STEP_MAX_CENTS = 600.0  # largest candidate step
GRID = 500  # number of log-spaced candidate steps
MIN_INTERVALS = 8  # the fewest intervals that give a step; 6 gives 0.965, 12 0.962
MOVE_MIN_CENTS = 25.0  # an interval this big or more counts as a move; too few moves give no step
# a section whose median move is more than this many fitted steps gets no step (ruling S6); on dev the
# largest ratio is 2.02, so it never fires
MAX_MOVE_STEPS = 3.0
# The comb is fitted only near a guess from how the held pitches cluster (start values, settled on dev seeds).
CLUSTER_BW_CENTS = 18.0  # Gaussian bandwidth of the density of held pitches, on a 1-cent grid
CLUSTER_MIN_DENSITY = 0.15  # a density peak counts when it is at least this share of the highest
CLUSTER_MERGE = 0.8  # two adjacent peaks merge when the valley between is above this share of the lower one
CLUSTER_WINDOW = 1.15  # the comb is fitted on steps within [guess / window, guess * window]
HIT_TOL = 0.25  # a move is a hit when within this many steps of a whole number of steps
HALF_MARGIN = 0.2  # the fit near half the windowed step replaces it only when its hit share is this much higher
