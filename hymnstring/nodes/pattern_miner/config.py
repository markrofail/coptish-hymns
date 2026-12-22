"""The pattern miner's settings, in one place. Task 7 tunes them within the bounds the plan gives."""

MID = 0.5  # the middle share of a note whose voiced frames give its fallback pitch
MIN_FRAMES = 2  # the fewest voiced frames in that middle for a fallback pitch
MOVE_MIN_CENTS = 40.0  # an adjacent interval at least this big is a move, for the yardstick
MIN_MOVES = 8  # the fewest moves a section needs for its own yardstick
SLACK_S = 0.5  # how far past the pitch track's end a note may start
