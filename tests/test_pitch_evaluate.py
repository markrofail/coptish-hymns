import pytest

from hymnstring.nodes.pitch_contour.evaluate import conditions
from hymnstring.synth import random_hymn, random_settings


@pytest.mark.parametrize(
    "seed, rate, noise, echo",
    [
        (0, 44100, None, None),
        (4, 16000, None, 1.2),
        (1, 16000, 20.0, None),
        (5, 44100, 20.0, 1.2),
        (2, 16000, 10.0, None),
        (6, 16000, 10.0, 1.2),
        (3, 16000, 0.0, None),
        (7, 16000, 0.0, 1.2),
    ],
)
def test_conditions(seed, rate, noise, echo):
    settings = conditions(seed)
    assert settings.hop_s == 0.01
    assert settings.sample_rate_hz == rate
    assert settings.noise_snr_db == noise
    assert settings.echo_rt60_s == echo
    drawn = random_settings(seed, len(random_hymn(seed).string.phrases))
    same = {"hop_s", "sample_rate_hz", "noise_snr_db", "echo_rt60_s"}
    assert settings.model_dump(exclude=same) == drawn.model_dump(exclude=same)


def test_every_noise_level_is_heard_dry_and_echoed():
    cells = {(conditions(s).noise_snr_db, conditions(s).echo_rt60_s is not None) for s in range(8)}
    assert cells == {(noise, echo) for noise in (None, 20.0, 10.0, 0.0) for echo in (False, True)}
