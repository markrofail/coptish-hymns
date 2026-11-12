"""The pitch contour node scored on synthetic hymns."""

from hymnstring.contracts import SynthSettings
from hymnstring.synth import random_hymn, random_settings


def conditions(seed: int) -> SynthSettings:
    """The random hymn's settings, recorded as the node will hear it: true pitch every 10 ms, 44.1 kHz on
    every fifth seed (so loading resamples), noise of none, 20, 10 or 0 dB by `seed % 4`, and echo on
    every other run of four seeds (`(seed // 4) % 2`), so that each noise level is heard both dry and
    echoed."""
    phrases = len(random_hymn(seed).string.phrases)
    return random_settings(seed, phrases).model_copy(
        update={
            "hop_s": 0.01,
            "sample_rate_hz": 44100 if seed % 5 == 0 else 16000,
            "noise_snr_db": (None, 20.0, 10.0, 0.0)[seed % 4],
            "echo_rt60_s": 1.2 if (seed // 4) % 2 else None,
        }
    )
