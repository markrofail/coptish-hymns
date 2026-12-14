"""The step_size node's settings, in one place."""

MID = 0.5  # the middle share of a note whose pitch counts
MIN_FRAMES = 5  # the fewest voiced frames in that middle
SPREAD_CENTS = 60.0  # the widest p90 to p10 spread of a held note
MOVES = (1, 2, 3, 4, 5, 6)  # whole numbers of steps an interval may span
MOVE_PRIOR = (0.5, 0.25, 0.1, 0.07, 0.04, 0.04)  # their prior weights (normalised in code)
RESUNG_SHARE = 0.3  # the prior share of "no move" between adjacent notes
SIG_CENTS = 15.0  # spread of an interval about a whole number of steps
STEP_MIN_CENTS = 40.0  # smallest candidate step
STEP_MAX_CENTS = 600.0  # largest candidate step
GRID = 500  # number of log-spaced candidate steps
MIN_INTERVALS = 8  # the fewest intervals that give a step
MOVE_MIN_CENTS = 25.0  # an interval this big or more counts as a move; too few moves give no step
