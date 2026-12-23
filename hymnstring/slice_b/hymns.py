"""Slice B's hymns: eight phrases in two tempo-and-step sections, and syllable times made to err like the aligner.

Seeds 7000-7099 are the dev range, 7500-7519 the held-out range.
Seeds 8000-8099 and 8100-8199 are the onset milestone's dev and held-out ranges (zero Claude calls).
"""

import random
from math import copysign, log

from hymnstring.contracts import HymnString, SyllableTimes, SynthSettings
from hymnstring.contracts.audio import SyllableTime, TimeSpan
from hymnstring.contracts.synth import SynthSection
from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.nodes.pulse_unit.evaluate import WOBBLES
from hymnstring.nodes.step_size.evaluate import DRIFTS
from hymnstring.synth import random_hymn, random_settings

PHRASES = 8
SECTION_PHRASES = 4
DEV = range(7000, 7100)
HELD_OUT = range(7500, 7520)
ONSET_DEV = range(8000, 8100)  # the onset milestone's zero-call dev range
ONSET_HELD_OUT = range(8100, 8200)  # its held-out range (zero-call, run once)
ALIGNER_SCALE_S = 0.072  # Laplace scale of the aligner's start error (median |error| = scale * ln 2, about 50 ms)
MIN_SYLLABLE_S = 0.02


def slice_b_hymn(seed: int) -> tuple[HymnString, SynthSettings]:
    """The seed's eight-phrase hymn, and the settings it is sung with (two sections of four phrases)."""
    string = random_hymn(seed, phrases=PHRASES, syllable_per_phrase=True).string
    rng = random.Random(seed + 2_000_000)
    sections = tuple(
        SynthSection(first_phrase=SECTION_PHRASES * i, half_note_s=rng.uniform(0.15, 0.5),
                     step_cents=rng.uniform(80, 240))
        for i in range(2)
    )
    heard = conditions(seed)
    settings = random_settings(seed, PHRASES).model_copy(update={
        "sections": sections,
        "sample_rate_hz": heard.sample_rate_hz,
        "noise_snr_db": heard.noise_snr_db,
        "echo_rt60_s": heard.echo_rt60_s,
        "timing_wobble": WOBBLES[(seed // 8) % 4],
        "drift_cents_per_min": DRIFTS[(seed // 16) % 5],
    })
    return string, settings


def aligner_like(times: SyllableTimes, duration_s: float, seed: int) -> SyllableTimes:
    """The true syllable times with each start moved by a Laplace error, as the lyric aligner errs on real singing.

    Starts keep at least MIN_SYLLABLE_S apart and inside the recording; each syllable ends where the next starts."""
    rng = random.Random(seed + 3_000_000)
    true = times.syllables
    starts: list[float] = []
    for syllable in true:
        u = rng.random() - 0.5
        error = -ALIGNER_SCALE_S * copysign(1, u) * log(1 - 2 * abs(u))
        start = max(0.0, syllable.start_s + error)
        if starts:
            start = max(start, starts[-1] + MIN_SYLLABLE_S)
        starts.append(start)
    if starts:
        starts[-1] = min(starts[-1], duration_s - MIN_SYLLABLE_S)
        for i in range(len(starts) - 2, -1, -1):
            starts[i] = min(starts[i], starts[i + 1] - MIN_SYLLABLE_S)
    syllables = []
    for i, syllable in enumerate(true):
        if i + 1 < len(starts):
            end = starts[i + 1]
        else:
            end = min(duration_s, max(syllable.end_s, starts[i] + MIN_SYLLABLE_S))
        syllables.append(SyllableTime(start_s=starts[i], end_s=end, syllable_index=syllable.syllable_index,
                                      confidence=syllable.confidence))
    catch_all = []
    if syllables and syllables[0].start_s > 0:
        catch_all.append(TimeSpan(start_s=0.0, end_s=syllables[0].start_s))
    if syllables and syllables[-1].end_s < duration_s:
        catch_all.append(TimeSpan(start_s=syllables[-1].end_s, end_s=duration_s))
    return SyllableTimes(syllables=tuple(syllables), catch_all=tuple(catch_all))
