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
# the least level - floor the quiet test uses, so in a long pause, whose local level is the noise
# itself, the threshold stays above the noise's own spread (ruling R9)
MIN_SPREAD_DB = 12.0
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
# a changed note starts once the pitch is within this share of the change from its new level;
# 0.2 gives 0.927, 0.25 gives 0.930, 0.35 gives 0.929
ARRIVE = 0.3
# the least depth of a re-sung note's dip, at least 4; 4.0 and 4.25 give 0.931, within the noise, and
# 5.0 gives 0.920: echo fills a dip to about 5 dB
DIP_DB = 4.5
# how far either side of a dip the loudness is compared; 0.02 gives 0.924, 0.04 gives 0.929. A dip
# rises within 30 ms, but the loudness ripple of a vibrato under echo rises more slowly
DIP_REACH_S = 0.03
# the least time between two kept notes, or between a note and a syllable start, at most 0.06;
# 0.04 gives 0.931, 0.06 gives 0.927
MIN_GAP_S = 0.05
# how far the pitch track may differ in length from the voice, or the syllables run past the track
SLACK_S = 0.5
