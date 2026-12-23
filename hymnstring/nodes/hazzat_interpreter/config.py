"""The interpreter's settings. The baseline-only ones were tuned in Task 7 on dev seeds 4000-4049 (true / node inputs)."""

MAX_TRIES = 3
SAMPLE_HALF_NOTES = 0.25  # contour spacing
MID_SHARE = 0.6  # the middle share of a candidate whose voiced frames give its pitch
MIN_VOICED_FRAMES = 3
VIBRATO_OVERLAP = 0.5  # the share of a candidate a vibrato span must cover
GLIDE_LOOKAHEAD_S = 0.1
GLIDE_STEP_S = 0.001  # glide times are read off the track at this step, between its frames
SAME_STEPS = 0.5
LEAP_STEPS = 1.5
# baseline only. Token accuracy by value, true / node inputs. SUPERSEDED figures: measured on dev 4000-4049 before the
# evidence push (the glide fix e93c07e re-read glide times on a 1 ms grid, which moved them), at the old code:
# ABRUPT_MS 10: .8233/.7871; 15: .8288/.7926; 20: .8281/.7919; 25: .7749/.7382; 30: .7728/.7361; 40: .7483/.7128
# After the glide fix (e93c07e) the sweep was repeated on the pooled 150 dev hymns (4000-4049 and 5200-5299) and peaked
# at 15; the per-value figures are in the glide-subhop report (SDD notes, not in git), not copied here.
ABRUPT_MS = 15
# baseline only (SUPERSEDED, measured on 4000-4049 with ABRUPT_MS 25 before the evidence push; not re-measured): FAST_HALF_NOTES 0.6: .7456/.7151; 0.75: .7749/.7382; 0.9: .7739/.7396
FAST_HALF_NOTES = 0.75
# baseline only. Clipping the hymn's last note at its syllable: .8288/.7926 -> .8346/.7979
CLIP_LAST_NOTE = True
# baseline only, DEV-TUNED on seeds 4000-4049 (the sweep is not monotonic and 0.15 beat 0.25 on node inputs by
# about 3 slots, so treat it as a rough setting): split a fast run where the bead length changes by more than this (half notes).
# Measured on 4000-4049 before the evidence push (SUPERSEDED, not re-measured). None: .8346/.7979; 0.05: .7624/.7363; 0.1: .8251/.7903; 0.15: .8448/.8090; 0.25: .8448/.8055
SPLIT_BEAD_TOL = 0.15
