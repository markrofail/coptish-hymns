"""Note durations that broke the pulse unit, as multiples of the true half note, rounded to 0.01.

Each comes from an interpreter dev hymn (one tempo, four phrases): the durations `unit.durations` gives inside the
text, from the onset node's notes ("onset") or the synthesiser's true notes ("true"). Multiply by the unit to get
seconds. No audio: just the numbers.
"""

# 4011, onset: one 6.13 rest (two pauses in a row) pulled the whole hymn to twice its unit (x1.98)
LONG_REST = (0.41, 0.54, 4.08, 2.04, 1.05, 4.06, 3.90, 1.96, 2.03, 2.01, 2.05, 4.08, 2.11, 1.02, 2.04, 6.13, 1.10,
             1.97, 1.16, 1.77, 4.18, 3.84, 4.09, 1.05, 2.06, 1.94, 3.74, 1.91, 4.25, 0.41, 0.51, 2.11, 1.09, 3.98,
             1.87, 3.88, 2.21, 1.94, 3.94, 3.81, 0.48, 0.61, 2.10, 0.99, 0.96, 1.12, 0.95, 1.05, 0.92, 0.58, 0.48,
             0.49, 0.47, 4.18, 0.95, 1.94)

# 4023, onset: one 8.58 note (missed onsets merged notes) pulled the hymn to x1.90
MERGED_NOTE = (0.93, 0.52, 3.57, 1.73, 3.46, 1.04, 3.88, 1.09, 3.72, 1.31, 0.65, 0.63, 0.63, 0.93, 1.17, 2.03, 3.10,
               0.86, 1.20, 0.82, 1.20, 1.01, 1.88, 2.19, 3.88, 1.20, 1.91, 0.71, 0.70, 0.63, 0.92, 1.10, 0.92, 0.98,
               0.99, 3.22, 0.87, 0.71, 0.66, 0.59, 0.66, 0.71, 0.55, 8.58, 1.96)

# 4029, onset: five spurious short notes (0.10 to 0.16) pulled the hymn to x0.59
SHORT_SPLITS = (2.51, 0.62, 0.94, 0.10, 0.52, 0.10, 0.52, 1.16, 3.67, 0.36, 0.73, 0.95, 0.40, 0.60, 0.98, 0.94, 1.04,
                0.58, 0.58, 0.94, 4.60, 1.35, 3.05, 0.55, 0.48, 0.65, 0.32, 0.12, 2.77, 1.88, 2.70, 0.35, 0.62, 0.14,
                2.55, 1.89, 0.92, 1.15, 1.00, 0.16, 0.80, 1.12, 1.08, 1.14, 1.04, 3.87, 2.16, 3.24, 2.56)

# 4017, onset: three spurious short notes in the last 23 made an inner cut there, fitted at x0.54
SHORT_SPLITS_LATE = (1.84, 1.90, 4.06, 2.01, 4.36, 3.92, 3.81, 4.13, 2.84, 0.27, 0.23, 0.25, 0.22, 0.25, 0.23, 0.25,
                     0.25, 2.01, 1.87, 3.91, 0.27, 0.24, 0.25, 0.21, 0.87, 0.91, 1.12, 1.06, 1.85, 1.00, 1.88, 3.07,
                     3.78, 2.19, 1.08, 0.95, 4.17, 1.82, 2.10, 0.96, 1.03, 1.02, 0.93, 2.20, 1.67, 0.13, 1.90, 1.88,
                     0.11, 2.18, 2.03, 1.08, 0.97, 2.14, 1.02, 1.08, 1.95, 1.10, 1.10, 2.14, 0.98, 2.01, 0.15, 1.08,
                     1.84, 4.32)

# 4005, onset: spurious short notes in the first 46 made an inner cut, the first piece fitted at x0.56
SHORT_SPLITS_EARLY = (1.05, 0.96, 0.66, 0.67, 0.67, 2.01, 0.91, 2.10, 0.91, 2.10, 0.99, 0.50, 0.50, 0.56, 0.14, 0.20,
                      0.28, 0.82, 0.88, 1.11, 0.33, 0.34, 0.28, 2.95, 0.42, 0.34, 0.31, 3.02, 2.00, 1.24, 0.76, 0.57,
                      0.68, 0.65, 2.10, 2.92, 0.59, 0.49, 0.45, 0.55, 2.00, 2.18, 0.51, 0.11, 0.57, 1.63, 1.00, 3.03,
                      0.96, 3.03, 0.97, 0.67, 0.67, 0.58, 2.01, 0.76, 0.65, 0.57, 2.01, 0.76, 0.65, 0.57, 2.12, 1.98,
                      1.98, 0.99, 3.91, 5.10, 3.00, 2.00, 4.00)

# 4018, true: a run of 2/3 notes at the end made an inner cut there, fitted at x0.68 (also on the onset notes)
TRIPLET_RUN = (3.94, 4.21, 0.68, 0.60, 0.71, 0.97, 1.85, 2.01, 1.03, 2.18, 2.08, 1.01, 1.86, 2.04, 0.96, 0.30, 0.32,
               0.32, 3.75, 3.72, 0.35, 0.35, 0.31, 0.35, 0.36, 0.30, 4.20, 1.00, 2.13, 0.93, 2.14, 1.97, 0.94, 4.12,
               2.03, 3.86, 2.02, 1.99, 3.00, 3.11, 2.90, 2.99, 2.98, 0.72, 0.72, 0.63, 0.64, 0.63, 0.69, 0.69, 0.71,
               0.65, 1.05, 0.64, 0.70, 0.62, 0.91, 0.72, 0.60, 0.67, 2.06, 2.20)

# 4008, true: a run of 1/2 notes at the start made an inner cut there, fitted at x0.50
HALVES_RUN = (0.98, 0.51, 0.51, 0.51, 0.51, 0.96, 0.52, 0.52, 0.51, 0.51, 1.00, 0.50, 0.51, 0.49, 0.52, 0.98, 0.24,
              0.26, 0.26, 0.24, 2.04, 2.00, 1.95, 0.49, 0.52, 3.95, 0.49, 0.48, 4.17, 0.64, 0.65, 0.66, 4.07, 3.02,
              1.00, 1.03, 0.97, 1.04, 1.01, 2.02, 1.02, 3.92, 0.95, 2.94, 1.00, 1.00, 0.95, 0.96, 0.97, 0.99, 1.03,
              1.02, 0.50, 0.52, 0.49, 0.51, 3.00, 0.49, 0.48, 0.52, 0.51, 1.94, 2.88, 2.05, 3.14, 2.06, 2.97, 0.99,
              4.14, 1.03, 4.12, 0.98, 1.90, 1.01, 2.09, 0.99, 1.95)

# 4033, true: mostly 1/2 and 1/4 notes; only its 4s (8s at half the unit) rule out half the unit, so a floor on
# out-of-range durations must not be so high that it flips this hymn
MOSTLY_FAST = (0.25, 0.25, 0.25, 0.25, 0.25, 0.25, 0.25, 0.25, 1.00, 1.00, 1.00, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50,
               0.50, 0.50, 0.50, 0.50, 2.00, 4.00, 2.00, 1.00, 0.50, 0.50, 0.50, 0.50, 4.00, 2.00, 0.50, 0.50, 0.50,
               0.50, 0.50, 0.50, 0.50, 0.50, 2.00, 1.00, 1.00, 4.00, 4.00, 2.00, 2.00, 2.00, 4.00, 0.50, 0.50, 0.50,
               0.50, 0.50, 0.50, 0.50, 0.50, 2.00, 2.00, 0.33, 0.33, 0.33, 1.00, 3.00, 3.00, 2.00, 1.00, 2.00, 1.00,
               2.00, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 2.00)

UNITS = {"LONG_REST": 0.294, "MERGED_NOTE": 0.183, "SHORT_SPLITS": 0.498, "SHORT_SPLITS_LATE": 0.472,
         "SHORT_SPLITS_EARLY": 0.353, "TRIPLET_RUN": 0.227, "HALVES_RUN": 0.319, "MOSTLY_FAST": 0.284}

# The held-out check on interpreter hymns (5000-5099, run once) left an extra section in these three, all inner
# cuts; onset notes. Recorded after that run as known shapes, not tuned on.
# 5053: a run of 1/2 notes in the first 22 durations, cut off at x0.52 (also on the true notes); 54 durations
HELD_OUT_5053 = (1.06, 0.50, 0.57, 0.54, 0.53, 0.49, 0.39, 1.14, 1.88, 1.09, 1.06, 1.05, 0.93, 1.04, 0.49, 1.17,
                 0.46, 0.50, 0.48, 0.85, 0.67, 1.11, 1.04, 0.98, 0.88, 0.21, 2.13, 3.46, 0.62, 3.68, 1.02, 0.65,
                 1.16, 0.31, 0.32, 0.27, 2.12, 1.80, 1.93, 0.31, 0.33, 0.26, 2.09, 0.81, 2.68, 0.58, 3.65, 0.16,
                 1.07, 0.55, 0.42, 0.54, 0.44, 1.00)
# 5062: three spurious splits of 1/6 half note in a row (a 1/2 note cut in three) in the first 30, cut off at x0.68
HELD_OUT_5062 = (2.00, 0.50, 0.51, 0.49, 0.47, 1.26, 0.34, 0.34, 0.34, 0.17, 0.17, 0.17, 0.23, 3.01, 3.01, 0.31,
                 0.33, 0.32, 3.05, 0.30, 0.32, 0.32, 3.05, 0.30, 0.34, 0.33, 2.00, 0.66, 0.67, 0.65, 1.99, 1.05,
                 1.99, 2.97, 2.03, 2.01, 2.00, 2.02, 0.64, 0.68, 0.67, 2.00, 1.00, 2.00, 0.98, 1.02, 1.00, 1.00,
                 1.00, 1.02, 1.98, 0.50, 0.51, 0.49, 0.50, 3.00, 3.00, 2.00, 3.05, 5.98, 0.96, 1.01, 1.00, 4.00,
                 0.50, 0.51, 0.49, 0.49, 4.50, 0.51, 0.99, 4.03, 0.64, 0.66, 0.67, 2.00, 1.17, 1.81, 1.01)
# 5083: 44 durations cut 22 and 22, the first piece at x0.72 (fast notes and onset errors)
HELD_OUT_5083 = (2.24, 0.48, 0.52, 0.55, 0.46, 0.40, 0.48, 3.75, 0.50, 0.33, 0.45, 2.00, 0.68, 0.69, 0.65, 0.76,
                 0.76, 0.76, 0.69, 0.58, 0.72, 1.13, 0.21, 0.24, 0.23, 0.22, 0.45, 0.43, 0.46, 0.45, 1.14, 2.16,
                 0.63, 0.31, 1.93, 0.51, 0.54, 0.93, 0.79, 0.41, 1.75, 1.00, 0.68, 0.75)

UNITS.update({"HELD_OUT_5053": 0.307, "HELD_OUT_5062": 0.468, "HELD_OUT_5083": 0.291})

# Whole beats of lengths, weighted so that a verse has about the synthetic hymns' share of each length (1/4 8%,
# 1/3 3%, 1/2 15%, 2/3 8%, 1 28%, 2 22%, 3 7%, 4 9% of notes, on the interpreter's dev hymns 4000-4049).
BEATS = (((0.25,) * 4, 0.02), ((1 / 3,) * 3, 0.01), ((0.5,) * 2, 0.075), ((2 / 3,) * 3, 0.027), ((1.0,), 0.28),
         ((2.0,), 0.22), ((3.0,), 0.07), ((4.0,), 0.09))


def verse(rng, unit: float, n: int, wobble: float) -> list[float]:
    """n note durations at this unit, drawn as whole beats from BEATS, each stretched by up to +-wobble."""
    weights = [w for _, w in BEATS]
    total = sum(weights)
    lengths: list[float] = []
    while len(lengths) < n:
        lengths.extend(BEATS[rng.choice(len(BEATS), p=[w / total for w in weights])][0])
    return [x * unit * rng.uniform(1 - wobble, 1 + wobble) for x in lengths[:n]]

# The final code's held-out check on interpreter hymns (5100-5199, run once) left an extra section in these two;
# onset notes, both the same on the true notes. Known limits, not tuned on.
# 5115: a long rest (6.27 half notes, index HELD_OUT_5115_REST) makes a candidate cut, and the 30 notes after it,
# mostly fast, fit at x0.51; the cut gains 0.211 per note against CUT_GAIN_PER_NOTE 0.13 (candidate cuts are not
# held to INNER_MIN_NOTES)
HELD_OUT_5115 = (1.09, 3.28, 0.87, 0.51, 0.51, 1.06, 0.45, 0.42, 0.96, 0.48, 0.48, 3.66, 1.70, 2.32, 3.79, 2.15,
                 3.92, 1.86, 5.14, 1.96, 0.32, 0.39, 0.34, 1.04, 4.07, 1.78, 5.65, 0.91, 0.23, 0.50, 0.27, 1.03,
                 0.26, 0.35, 0.32, 2.15, 6.27, 2.14, 2.24, 0.92, 2.02, 1.00, 1.70, 1.09, 1.77, 0.39, 0.93, 0.45,
                 0.55, 0.42, 0.51, 0.29, 1.64, 0.51, 0.55, 0.39, 0.77, 1.74, 0.58, 0.55, 0.42, 0.87, 1.61, 2.10,
                 0.95, 1.96, 2.18)
HELD_OUT_5115_REST = 36
# 5152: a run of exactly 30 fast notes (1/2 and 1/4) at the start, cut off at x0.50 by an inner cut gaining 0.309
# per note (INNER_MIN_NOTES is 30)
HELD_OUT_5152 = (0.50, 0.46, 0.50, 0.50, 0.55, 0.45, 0.55, 0.44, 0.50, 0.50, 0.57, 0.50, 2.00, 0.98, 0.96, 2.06,
                 0.25, 0.25, 0.25, 0.25, 0.99, 0.26, 0.25, 0.25, 0.25, 0.91, 0.59, 0.51, 1.92, 1.10, 3.97, 0.50,
                 0.50, 0.50, 0.50, 0.49, 0.46, 2.05, 1.00, 4.02, 1.99, 1.99, 2.01, 0.52, 0.48, 0.50, 0.51, 0.50,
                 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.50, 0.25, 0.27, 0.27, 0.25, 1.99, 0.25, 0.25, 0.25, 0.28,
                 1.95, 0.25, 0.28, 0.25, 0.25, 1.92, 1.07, 1.00, 2.02, 2.98, 4.01, 1.92, 4.08, 1.92, 4.08, 1.99)

UNITS.update({"HELD_OUT_5115": 0.311, "HELD_OUT_5152": 0.282})

# The interpreter hymns 5200-5299 (one tempo, four phrases; run once as the onset fix's held-out, so spent) left an
# extra section at an octave in these three, all from inner cuts, onset notes. The durations at the indices in the
# matching *_RESTS are breaths. The faster piece's durations, scored with a flat length prior as
# `sections.merge_octaves` does, fit twice their unit better than their own by 0.146 per note in 5242 and 0.133 in
# 5276, and worse by 0.037 in 5232. Rounding to 0.01 moves those to 0.157, 0.065 and -0.038: in 5276 the faster
# piece's own best unit shifts by 6%, so its fixture has the least margin over OCTAVE_EVIDENCE (0.05).
# 5232: the last 33 durations, mostly 1/2 notes, cut off at x0.51 (one 0.17 split favours the faster unit)
SPLIT_5232 = (0.92, 2.10, 2.04, 0.60, 0.69, 0.69, 3.20, 4.21, 0.23, 0.25, 0.25, 0.24, 1.15, 0.97, 0.85, 2.06, 1.01,
              1.95, 1.98, 1.84, 2.05, 1.98, 1.95, 1.98, 1.88, 0.49, 0.49, 0.49, 0.52, 0.49, 0.52, 0.52, 0.45, 1.98,
              1.08, 1.88, 2.19, 3.79, 0.45, 0.52, 0.48, 0.53, 1.06, 1.75, 0.17, 0.56, 0.52, 0.51, 0.48, 1.10, 0.52,
              0.52, 0.52, 0.52, 0.97, 0.94, 2.19, 2.12, 0.49, 0.54, 0.47, 0.52, 1.01)
SPLIT_5232_RESTS = ()
# 5242: the first 47 durations, mostly 1/2 notes with a 3.47 (out of range at half the unit), cut off at x0.50; the
# true notes split the same way
SPLIT_5242 = (0.44, 0.53, 0.46, 0.53, 0.55, 0.46, 1.92, 1.12, 0.48, 0.49, 0.52, 0.48, 3.47, 2.12, 0.33, 0.32, 0.29,
              2.06, 2.10, 2.19, 1.05, 1.01, 1.01, 0.86, 0.53, 0.55, 2.06, 0.86, 0.19, 0.42, 0.49, 0.52, 0.52, 0.43,
              0.45, 0.55, 0.55, 0.57, 0.53, 0.46, 0.48, 0.46, 0.44, 0.55, 0.48, 0.55, 0.54, 3.09, 2.26, 3.35, 1.98,
              4.08, 3.24, 1.14, 0.95, 0.88, 0.58, 0.66, 0.65, 1.92, 0.51, 0.50, 0.97, 1.03, 1.19, 0.84, 2.77, 2.84,
              2.66, 0.49, 0.55, 2.18, 0.53, 0.46, 2.20, 1.73, 0.99, 3.51, 0.97, 2.28, 2.73, 2.36, 2.82, 0.90, 3.82)
SPLIT_5242_RESTS = (12, 19, 49, 51, 65)
# 5276: the last 37 durations, fast notes with 2/3s (4/3 at half the unit, off its comb), cut off at x0.49
SPLIT_5276 = (2.81, 2.72, 3.48, 1.07, 1.80, 0.84, 2.12, 1.05, 1.84, 2.01, 2.39, 1.70, 2.00, 2.26, 1.84, 2.33, 0.25,
              0.73, 0.59, 0.34, 0.61, 0.76, 0.69, 0.94, 0.16, 0.34, 0.61, 1.17, 1.84, 0.92, 0.65, 0.43, 0.47, 0.54,
              1.15, 0.34, 0.40, 2.22, 1.84, 2.05, 3.83, 3.79, 0.86, 0.13, 0.44, 0.33, 1.12, 0.36, 0.31, 0.38, 0.13,
              0.86, 0.21, 0.25, 0.61, 0.34, 0.34, 0.61, 0.57, 0.21, 0.94, 1.10, 0.94, 0.88, 0.34, 0.70, 0.43, 0.55,
              0.53, 0.45, 1.76, 0.46, 0.57, 0.54, 0.42, 2.16, 0.46, 0.52, 0.71, 0.31)
SPLIT_5276_RESTS = (16, 18, 20, 25, 28, 30, 44, 51, 53, 58)

UNITS.update({"SPLIT_5232": 0.288, "SPLIT_5242": 0.475, "SPLIT_5276": 0.477})
