"""The pulse_unit node's settings, in one place.

Tuned on dev seeds 0-199 only (399 true sections): the test hymns sung, the pitch node, then the onset node with
the true syllable times; plain (set A) and sung with `realistic` (set B, as `evaluate --realism`). With these
values, in verse mode on the onset node's notes, 387/399 = 0.970 of true sections are within 10% on A (within 20%
0.982, octave errors 0.010, 382 sections found against 399 true); with the whole hymn as one verse 0.865; on the
true notes 0.990. On B 314/399 = 0.787 are within 10% (within 20% 0.927, octave 0.008, 364 found); on the true
notes 0.890. The step node, which cuts these sections again where the step changes, scores 1.000 on A and 0.789
on B on them. Task 4's values (SIG_CUT 0.11, CUT_GAIN_PER_NOTE 0.05) gave A 0.962 and B 0.792 here, with no margin
on the Conclusion. The Conclusion of the Doxologies, sung to one tune, stays one section (unit 0.161 s in all four
verses) with these values, and still at CUT_GAIN_PER_NOTE 0.11. Each comment gives the A and B dev shares with that
one setting moved (for PRIOR, several weights at once) and the rest as here. One section is 0.0025, so differences
of a section or two are noise.

Those figures, and the ones in the comments above TAIL_FLOOR, are from before the pulse fix (2026-12-22). With
TAIL_FLOOR and INNER_MIN_NOTES as below: A 387/399 = 0.970 within 10% (within 20% 0.980, octave 0.008, 365
sections found; hymns with more sections than true 10 of 200, was 19), one verse 0.880, true notes 0.992; B
315/399 = 0.789 (within 20% 0.925, octave 0.013, 344 found; hymns with extra sections 11 of 200, was 27), true
notes 0.890. The step node then scores 0.995 on A (seed 121 misses twice) and 0.787 on B. The Conclusion stays
one section (0.160 s), split-half 0.887 (was 0.801).
"""

LENGTHS = (1 / 4, 1 / 3, 1 / 2, 2 / 3, 1, 2, 3, 4)  # note lengths, in half notes
# their prior weights (normalised in code); the old start values (0.04, 0.04, 0.08, 0.04, 0.30, 0.30, 0.10,
# 0.10) give A 0.962 and B 0.759, fast weights halved again A 0.962 and B 0.782, 3 and 4 at 0.10 A 0.965 and B 0.772
PRIOR = (0.03, 0.03, 0.06, 0.03, 0.30, 0.30, 0.15, 0.15)
# spread of a duration about length x unit, in natural-log units; 0.06 gives A 0.970 and B 0.774, 0.08 gives
# A 0.970 and B 0.789 (not moved: the redesign tuned only the settings below)
SIG = 0.07
UNIT_MIN_S = 0.08  # shortest candidate half note
UNIT_MAX_S = 1.2  # longest candidate half note
GRID = 500  # number of log-spaced candidate units
MIN_DURATION_S = 0.03  # shorter durations are dropped
# fewest durations a section may have; 18 and 20 give A 0.970 and B 0.782, 25 A 0.967 and B 0.789, 30 A 0.967
# and B 0.779
MIN_NOTES = 22
# a breath this many half notes long, by the whole text's unit, is a candidate cut; 4 gives A 0.972 and B 0.777,
# 8 A 0.970 and B 0.784
LONG_PAUSE_HALVES = 6.0
# Sections are cut with a wider spread than the unit is fitted with, and gains are per note, so that a long
# section needs no more evidence per note than a short one. SIG_CUT and CUT_GAIN_PER_NOTE were searched together,
# among pairs that keep the Conclusion one section even with CUT_GAIN_PER_NOTE 0.02 lower. The Conclusion is one
# section from CUT_GAIN_PER_NOTE 0.20 at SIG_CUT 0.075, 0.17 at 0.08, 0.13 at 0.085, 0.11 at 0.09, 0.09 at 0.095,
# 0.07 at 0.10 and 0.05 at 0.11. With that margin, SIG_CUT 0.085 and CUT_GAIN_PER_NOTE 0.15 give A 0.972 and
# B 0.767 (and 0.075 or 0.08 the same A with B 0.759 to 0.764), 0.095 and 0.11 A 0.967 and B 0.782, 0.10 and 0.09
# A 0.962 and B 0.792, 0.11 and 0.07 A 0.960 and B 0.794; A is flat within a section from 0.075 to 0.09, and B
# is best here
SIG_CUT = 0.09
# a candidate cut (verse start or long pause) is kept when the log-likelihood gain per note in the merged pair is
# at least this; 0.10 splits the Conclusion into 5 sections (max/min 2.05); 0.14 gives A 0.970 and B 0.779, 0.15
# A 0.970 and B 0.772, 0.17 A 0.965 and B 0.764
CUT_GAIN_PER_NOTE = 0.13
# a cut anywhere else, a change of pace inside a section, needs this gain per note; 0.25 gives A 0.970 and
# B 0.774 with more sections (385 on B), 0.4 A 0.965 and B 0.774, 0.5 A 0.965 and B 0.787, no inner cuts A 0.957
# (octave 0.023) and B 0.784
INNER_GAIN_PER_NOTE = 0.30
MAX_INNER_CUTS = 1  # inner cuts per section; 2 gives A 0.970 and B 0.787, the same
# The pulse fix (2026-12-22) added the two settings below, chosen on the interpreter's dev hymns (seeds 4000-4049:
# four phrases, one tempo) and checked on A, B, the Conclusion and inner changes of pace in the node tests.
# The least likelihood, in the table's units, of a duration outside the comb's range at a candidate unit (shorter
# than the shortest length or longer than the longest); between lengths there is no floor. One merged note, long
# rest or spurious split then costs at most about 14 nats more than a note on the comb, so it can't flip a hymn's
# unit or make a section; many of them still rule a unit out. On the interpreter's dev hymns every value from
# 1e-7 to 1e-6 gives 50/50 one section within 10%; 5e-8 lets five spurious splits make an extra section (4029),
# 1.5e-8 and below lets one merged note double a hymn (4023), and from 1e-5 the Conclusion's split-half falls to
# 0.805 (0.734 at 3e-5); 1e-4 halves a hymn of mostly fast notes (4033). With the inner-cut guard of the first
# round (below), 1e-6 gave A 0.972 and B 0.787 (octave 0.015), 1e-7 A 0.970 and B 0.782 (octave 0.013). The floor
# costs one weak inner change of x2 in the node tests (its cut's gain falls from above 0.30 per note to 0.24)
TAIL_FLOOR = 3e-7
# fewest notes on either side of an inner cut (cuts at verse starts and long pauses need only MIN_NOTES, and are
# not held to this). A partial mitigation: on one-tempo hymns, a run of fast notes or a few spurious splits over
# twenty-odd notes can look like a change of pace, because the length prior finds fast notes unlikely; this stops
# such cuts when either side would have fewer notes, at the price of missing a true inner change of pace with
# fewer than 30 notes on a side. It replaced a first-round guard that kept an inner cut only if it also gained
# INNER_FLAT_GAIN_PER_NOTE = 0.05 per note with a flat length prior. That guard can't separate the two cases: on
# the held-out interpreter hymns (5000-5099) its spurious cuts gained 0.087 to 0.116 per note (a 22-note piece lets
# the flat prior fit timing noise), and true changes of x2 on dev (A, one verse) gain as little as 0.079. It also
# missed 2 more of the 40 x2 changes in the node tests (40 notes a side), and the held-out check left 3 of 100
# hymns with an extra section. On the interpreter's dev hymns, 28 to 34 give 50/50 on the onset and true notes (26
# leaves one extra section on the true notes); 30 gives A 0.970 (octave 0.008, hymns with extra sections 10 of
# 200) and B 0.789 (within 20% 0.925, octave 0.013, 11 of 200); 34 gives A 0.972 and B 0.794 but leaves no inner
# cut in a verse under 68 notes; at 32, x1/2 changes with 32 notes a side split in only 11 of 20
INNER_MIN_NOTES = 30
MIN_FOR_CONFIDENCE = 5  # fewer durations than this give a section confidence 0
# which signal gives a section's confidence: "split" (agreement of its two halves), "fit" (how well the comb
# explains its durations) or "min" of the two. Chosen by AUC on B for telling sections within 10% from the rest,
# at Task 4's cut settings: split 0.711, fit 0.734, min 0.732 to 0.737 by FQ_LOW and FQ_HIGH, a tie that goes to
# the simpler rule. With these cut settings fit gives 0.718 on B and 0.840 on A, split 0.678 and 0.774
CONFIDENCE_RULE = "fit"
# fit quality at or below FQ_LOW gives confidence 0, at or above FQ_HIGH 1; at Task 4's cut settings FQ_LOW -1.5
# to -3 with FQ_HIGH 0 to 0.75 all gave AUC 0.733 to 0.734 on B, the most from these; the start values -1.0 and
# 0.0 gave 0.733 but pinned a third of B's sections at 0
FQ_LOW = -1.5
FQ_HIGH = 0.5
# The octave merge (2026-12-23) drops an inner cut whose two pieces fit units about 2:1 apart when the faster piece's
# own durations, without the length prior, fit twice its unit better than its own (`sections.merge_octaves`). Cuts at
# verse starts and long pauses are never merged: on dev a true change of pace at a verse start can show that evidence
# too (B, true notes, seed 2: +0.241 per note). Measured with the onset node at the note-onset fix (a0efc84), which
# alone moved A to 392/399 = 0.982 within 10% (octave 0.010, 367 sections found) and B to 323/399 = 0.810 (within 20%
# 0.942, octave 0.013, 349 found, hymns with extra sections 13). The merge leaves A as it is, and B too except one
# hymn's extra section (348 found, 12 hymns); on the interpreter's hymns 4000-4049 still 50/50 one section within
# 10%, and on 5200-5299 99/100 (was 97: 5242 and 5276 merged, 5232 kept); the x2 and x1.5 inner changes in the node
# tests miss as before (seeds 4 and 10 of x2).

# pieces are an octave apart when one unit is within this share of twice the other (the gap analysis's 12%); 0.08
# and 0.16 give the same figures
OCTAVE_TOLERANCE = 0.12
# the least mean log-likelihood gain per note, with a flat length prior, of the faster piece near twice its unit over
# near its own (each the best within half of OCTAVE_TOLERANCE), for its cut to go; float("inf") turns the merge off.
# On A, B and the interpreter's hymns every value from 0 to 0.1 gives the figures above. 0 also merges a true x0.5
# change in the node tests whose faster verse fits both units (seed 4, +0.0006 per note), so x2 and x0.5 miss 3 of
# 40; 0.02 to 0.05 miss no more x2 or x0.5 inner changes than no merge in the node tests' generator at 40 notes a
# side and wobble 0.10 (seeds 0-299; on the tests' seeds 0-19 the largest true-change evidence is that 0.0006); at 30
# notes a side and wobble 0.15 true changes reach 0.034, and 0.03 misses 2 more of seeds 0-99 there (0.05 none);
# from 0.065 the 5276 fixture keeps its split (its hymn has 0.133), and from 0.08 the 5152 fixture (0.071)
OCTAVE_EVIDENCE = 0.05
