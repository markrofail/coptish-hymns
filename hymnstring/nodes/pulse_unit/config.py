"""The pulse_unit node's settings, in one place."""

LENGTHS = (1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 2, 3, 4)  # note lengths, in half notes
PRIOR = (0.04, 0.04, 0.08, 0.04, 0.30, 0.30, 0.10, 0.10)  # their prior weights (normalised in code)
SIG = 0.07  # spread of a duration about length x unit, in natural-log units
UNIT_MIN_S = 0.08  # shortest candidate half note
UNIT_MAX_S = 1.2  # longest candidate half note
GRID = 500  # number of log-spaced candidate units
MIN_DURATION_S = 0.03  # shorter durations are dropped
