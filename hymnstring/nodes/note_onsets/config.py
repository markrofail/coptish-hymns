"""The note_onsets node's settings, in one place.

Tuned on dev seeds 0-199 only: RMVPE tracks, true syllable times, and the pitch evaluation's
conditions. With these values the dev F1 inside syllables was 0.930 (precision 0.958, recall 0.904);
the F1 over all notes was 0.953, and the breath F1 0.929 over every true rest. With that code, the
spike's start values gave 0.917, 0.944 and 0.884. Each comment gives the dev F1 inside syllables (or
the breath F1) with that one setting moved and the rest as then. Differences under about 0.003 are
within the noise of 200 hymns.

AFTER_BREATH_S and MIN_SPREAD_DB came later, from the final review (rulings R8 and R9), untuned. With
them the dev figures are 0.929, 0.952 and 0.923; counting only the true breaths inside the text (R4),
the breath F1 went from 0.979 to 0.972.

The onset fix of 2026-12-23 (made for the interpreter's token bar, then 90% and since set to 85% by the owner;
zero-call proxy on the interpreter's dev hymns 4000-4049) changed four rules: a slide's end is extrapolated
(ARRIVE), a breath starts where the voice stops (TAIL_DROP_DB) and the dip depth depends on vibrato (DIP_DB,
DIP_DB_VIBRATO); a fourth, passing notes too short to hold (PASSING_NOTES), is left off. With them, on dev
seeds 0-199: F1 inside syllables 0.936 (was 0.929; precision 0.964, recall 0.910), all notes 0.957, breaths
inside the text 0.978 (was 0.972); re-sung recall 0.885 (was 0.870). In the comments on the settings it added
or changed, a pair of figures is the F1 inside syllables on dev 0-199, then on 4000-4049, with that one
setting moved and the rest as now.

The second onset pass of 2026-12-23 (after the pitch node's short-vibrato pass and the pulse node's octave merge;
the zero-call proxy pooled over the interpreter's 4000-4049 and 5200-5299) added two rules: a dip of 3 to 4 dB
outside a vibrato span with a dip's shape is a re-sung note (SHAPE_MIN_DB, SHAPE_MEAN_DB, SHAPE_JITTER,
SHAPE_CONTEXT_S), and the quiet floor is at most MAX_SPREAD_DB below the singing. With them, on dev 0-199: F1
inside syllables 0.946 (was 0.940; precision 0.967, recall 0.926), all notes 0.964, breaths inside the text 0.978
(unchanged, 349 of 350); re-sung recall 0.913 (1674 of 1833, was 1622).

The soft syllable start of 2026-12-23 (the onset-robustness plan, D1-D3) added HINT_RADIUS_S and the CUE_ settings:
a syllable start with no onset cue of its own moves to the nearest onset the node already finds within
HINT_RADIUS_S, the moves chosen jointly. Figures from the planning spike on Slice B's dev hymns 8000-8049 (node
inputs, baseline writer, tokens): with aligner-like times 0.6890 -> 0.7712; with synthesiser times 0.8626, identical,
because exact starts sit on cues (cue-free: 0 of 953 starts on 4000-4049, 2 of 1813 on 5200-5299, 2 of 2103 on 0-199,
none on 8000-8049; 4% to 27% on the five real recordings with aligner times). They are tuned only on dev 8000-8099,
within the bounds given in their comments; the settings above, DIP_DB included, are left as they were.

Results of the soft syllable start (HINT_RADIUS_S 0.25 and the CUE_ settings above). Aligner-like tokens, node inputs,
baseline writer, matched/slots: dev 8000-8099 0.6843 -> 0.7686, +8.43 points; held-out 8100-8199 (run once) 0.6535 ->
0.7435, +8.99. The same gain on a fixed denominator (the rule-off slots, so matched tokens only): dev +3.8 points,
held-out +5.07 (949 more matched of 18727). The two differ because with the rule on the interpreter writes fewer extra
tokens, so the slots shrink. The bar (+5.0 points) is the official figure. Synthesiser times: dev 0.8573 -> 0.8576,
held-out 0.8335 -> 0.8334 (14432 -> 14431 of 17315). The node alone, synthetic seeds 0-199 and the fresh 8100-8199: F1
inside syllables 0.9461 and 0.9592, identical with the rule off. Real recordings (cached tracks, aligner times): notes
-0.6% to -5.4% in total, breaths unchanged, the Litany's pulse check newly fails (verse-4 median 1.993 -> 2.065; the
controller's ruling Q1, within 2.10 and -6%; the owner never answered it and may overrule it), the Midnight Doxology's
verse-3 median sits at 1.997 against 2.0. Counted over the notes detected inside syllables the drop is 0.7% to 26%
(Conclusion 140 -> 131, Midnight 119 -> 108, Litany 84 -> 74, Introduction 46 -> 34, May 274 -> 272): about one note
per moved start, the sliver note between a detected onset and a late aligner start. On the Doxologies' Conclusion the
pulse unit moves from 0.164 s to 0.178 s. The strict alternative R 0.10, CUE_DB 3.0, CUE_CENTS 30 newly fails no real
check and needs no exception, at +5.43 on dev against +8.43; the owner can weigh it.
"""

RATE_HZ = 16000
# the loudness window (Hann), centred on each pitch frame; 0.015 gives 0.929, 0.022 gives 0.926
WINDOW_S = 0.018
# the loudness band: the voice's harmonics, but little of the noise; to 2000 Hz 0.927, to 1200 Hz 0.930
BAND_HZ = (100.0, 1500.0)
# how far either side the local loud level is taken, as the 90th percentile; at 1.0 a long rest pulls
# the level down and splits its breath (breath F1 0.889); 1.5 and 3.0 give breath F1 0.926 and 0.928
LEVEL_S = 2.0
# the percentile of loudness over the text taken as the recording's quiet floor; 10 gives breath F1 0.931
FLOOR_PCT = 5
# a frame is quiet below floor + share x (level - floor); 0.6 and 0.7 give breath F1 0.929 and 0.931
QUIET_SHARE = 0.5
# a breath starts at the first of the unvoiced frames just before its quiet run that are at least this far
# below the local loud level. Under echo the voice's tail stays above the quiet threshold for up to 0.3 s after
# the voice stops; on 4000-4049's echoed breaths this rule moves the breath start from a median 59 ms late to 23 ms
# (90th percentile from 219 ms to 41 ms). An unvoiced sound as loud as the singing stays out. Other values, with
# the F1s unchanged on both seed sets: 0 gives the same breaths as 3; 6 walks back over less of some echo tails,
# so breaths start later (90th percentile 77 ms late on 4000-4049, against 41 ms at 3)
TAIL_DROP_DB = 3.0
# the least level - floor the quiet test uses, so in a long pause, whose local level is the noise
# itself, the threshold stays above the noise's own spread (ruling R9)
MIN_SPREAD_DB = 12.0
# the quiet floor is taken as at most this far below the local loud level, so a frame (1 - QUIET_SHARE) x 40 = 20 dB
# under the singing is always quiet. A recording with digital silence somewhere has its 5th percentile there, far
# below any room's noise, and a short rest's echo tail never got down to halfway (5244: a 0.47 s rest whose tail fell
# 8 to 33 dB was no breath). The five real recordings checked have level - floor of 16 to 39 dB, so none is touched.
# Second onset pass of 2026-12-23: breath recall on 5200-5299 315 -> 318 of 325; 0-199 and 4000-4049 unchanged; 35 and
# 50 give the same figures
MAX_SPREAD_DB = 40.0
# the shortest breath, under the shortest dev rest of 0.154 s; 0.10 gives breath F1 0.923
MIN_BREATH_S = 0.12
# a breath gives no note of its own when a syllable starts inside it or this soon after it (ruling R8)
AFTER_BREATH_S = 0.15
# a pitch moving slower than this counts as holding a note; 300 gives 0.927, 500 gives 0.928
SLOPE_CENTS_PER_S = 400.0
# the shortest held stretch; 0.02 gives 0.925, 0.04 gives 0.925
MIN_STEADY_S = 0.03
# the smallest change of level that is a new note, at most 60 so that real semitones stay findable;
# 50, 55 and 60 give 0.930, 0.931 and 0.932, within the noise, so it stays low
MIN_CHANGE_CENTS = 45.0
# a changed note starts where its slide ends, extrapolated linearly from where the pitch comes within
# 1 - ARRIVE and ARRIVE of the change from its new level (0.2 gives 0.927, 0.25 0.930, 0.35 0.929 as the
# share alone, before the fix). The share alone put a linear slide's note 0.3 of the slide early (median
# -10 ms, 10th percentile -31 ms on 4000-4049); extrapolated, median 0 ms, 10th percentile -7 ms
ARRIVE = 0.3
# the least depth of a re-sung note's dip outside a vibrato span, at least 4 (the plan's bound). Echo fills a
# dip to 3 to 5 dB, but away from a vibrato so shallow a dip is rarely anything else: on dev 0-199, 6 dips
# of 4 dB or more are false against 1352 true ones. 4.5 gives 0.931 and 0.948 (4.5 in a vibrato too, as
# before the fix, 0.930 and 0.946)
DIP_DB = 4.0
# the least depth of a dip inside a vibrato span, where a vibrato under echo ripples the loudness by 3 to 6 dB
# (on dev 0-199 at 4.5 dB: 49 false dips against 222 true). 4.5 gives 0.935 and 0.951, with 1.40 extra
# notes per hymn on 4000-4049 against 1.06; 5.5 gives 0.936 and 0.951
DIP_DB_VIBRATO = 5.0
# outside a vibrato span, a dip from SHAPE_MIN_DB up to DIP_DB deep is a re-sung note when it has a dip's shape:
# the mean of its lowest frame and that frame's two neighbours is at least SHAPE_MEAN_DB under the reference (the
# smaller of the median loudness 30 to 60 ms before and after it), and its lowest frame is at least SHAPE_JITTER times the
# loudness's jitter under the reference (the median change from frame to frame within SHAPE_CONTEXT_S either side,
# DIP_REACH_S around the dip left out). Echo fills a re-sung note's 30 ms dip to 3 to 4 dB, but the loudness around
# it stays steady; a false dip that shallow is one low frame, or sits in a loudness that wanders by a dB or more
# from frame to frame (noise at 0 dB SNR). DIP_DB stays the depth that needs no shape, and no dip under SHAPE_MIN_DB
# is a note. Second onset pass of 2026-12-23: the shape adds 56 notes on dev 0-199 (52 true) and 30 on the
# interpreter's 4000-4049 and 5200-5299 (27 true); F1 inside syllables 0.9402 -> 0.9461 on 0-199, 0.9563 -> 0.9589
# on 4000-4049. A pair of figures is those two F1s with that one setting moved: SHAPE_MIN_DB 2.5 gives 0.9466 and
# 0.9586, 3.5 gives 0.9439 and 0.9582 (3.0 keeps nearer DIP_DB for a few notes); SHAPE_MEAN_DB 1.0 gives 0.9463 and
# 0.9592, 2.0 gives 0.9442 and 0.9591; SHAPE_JITTER 3 gives 0.9461 and 0.9595, 5 gives 0.9455 and 0.9591;
# SHAPE_CONTEXT_S 0.10 gives 0.9458 and 0.9591, 0.20 gives 0.9457 and 0.9595
SHAPE_MIN_DB = 3.0
SHAPE_MEAN_DB = 1.5
SHAPE_JITTER = 4.0
SHAPE_CONTEXT_S = 0.15
# how far either side of a dip the loudness is compared; 0.02 gives 0.924, 0.04 gives 0.929. A dip
# rises within 30 ms, but the loudness ripple of a vibrato under echo rises more slowly
DIP_REACH_S = 0.03
# the least time between two kept notes, or between a note and a syllable start, at most 0.06;
# 0.04 gives 0.931, 0.06 gives 0.927 (after the fix, 0.04 gives 0.938 and 0.954, with more extra notes and
# no gain on the interpreter's proxy)
MIN_GAP_S = 0.05
# whether to look for passing notes, too short to hold, inside the move between two held stretches. Off:
# with it on, on dev 0-199 and 4000-4049 the F1 is 0.937 and 0.952 (extra notes per hymn 0.86 and 1.30,
# against 0.76 and 1.06), and the interpreter's zero-call proxy
# on 4000-4049 rises from 0.868 to 0.873, but on the Conclusion of the Doxologies it adds 5 notes in the
# text, on the wobbles of long glides, and the pulse unit's split-half falls from 0.902 to 0.771, under
# its bar of 0.8 (on the Midnight Doxology, 0.845 to 0.827, still over it)
PASSING_NOTES = False
# a passing note is where the pitch's speed falls to at most this share of its peak within PASS_REACH_S on
# either side, at least MIN_CHANGE_CENTS from the levels on both sides and between them: a note of a fast
# run that slides over half its length holds for a frame or two. With PASSING_NOTES on, 0.35 and 0.25 give
# the same figures within 0.001
PASS_SPEED_SHARE = 0.5
# how far either side of a passing note its speed is compared; with PASSING_NOTES on, 0.02 gives the
# same figures
PASS_REACH_S = 0.03
# how far the pitch track may differ in length from the voice, or the syllables run past the track
SLACK_S = 0.5
# how far a cue-free syllable start may move to a detected onset, in seconds; 0 turns the rule off and gives the
# node as it was before the rule. The strict alternative (R 0.10, CUE_DB 3.0, CUE_CENTS 30: no real check newly
# fails, +5.43 dev) is not the default: its margin over the +5.0 bar was thin. Spike, aligner-like tokens: 0.7712 at 0.25, 0.7554 at 0.15 (where the
# Introduction's real step check also newly fails). Bound 0.10 to 0.30
HINT_RADIUS_S = 0.25
# a start has a cue when, within this either side of it, a frame is unvoiced, the loudness dips by CUE_DB or the
# steady pitch moves by CUE_CENTS. With the unvoiced test alone (R 0.25) the spike gave aligner-like 0.8158 but
# synth 0.8490 and 3% to 14% fewer real notes, with three real pulse checks newly failing; with all three tests,
# synth unchanged and 0.6% to 5.4% fewer real notes. Bound 0.02 to 0.05
CUE_S = 0.03
# the loudness dip that is a cue: the lowest frame within CUE_S of the start at least this far under the median
# loudness within CUE_LEVEL_S of it. The spike's value; bound 1.5 to 3.0
CUE_DB = 2.0
# the move that is a cue: the steady pitch (vibrato taken out) at the cue window's last frame at least this far from
# its first. The spike's value; bound 15 to 40
CUE_CENTS = 25.0
# how far either side of a start the median loudness for CUE_DB is taken. The spike's value; fixed
CUE_LEVEL_S = 0.10
