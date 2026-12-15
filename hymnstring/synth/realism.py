"""Settings that make a synthetic hymn sound sung rather than computed."""

import numpy as np

from hymnstring.contracts import SynthSettings
from hymnstring.synth.score import REALISM


def realistic(settings: SynthSettings, seed: int) -> SynthSettings:
    """The settings with pitch scatter, uneven levels, log-normal timing and tempo drift drawn from the
    seed. Log-normal timing replaces `timing_wobble`, so that is set to 0. The true half note and step
    stay the section settings: they are the medians that the singing scatters around."""
    rng = np.random.default_rng([seed, REALISM])
    return settings.model_copy(
        update=dict(
            intonation_sd_cents=float(rng.uniform(10, 30)),
            level_unevenness=0.2,
            timing_sd_log=float(rng.uniform(0.05, 0.20)),
            tempo_drift_sd_log=float(rng.uniform(0.0, 0.10)),
            timing_wobble=0.0,
        )
    )
