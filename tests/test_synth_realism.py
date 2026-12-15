import hashlib

import numpy as np
import pytest
from pydantic import ValidationError

from hymnstring.contracts import SynthSettings
from hymnstring.contracts.synth import SynthSection
from hymnstring.notation import parse_hymn
from hymnstring.synth import (
    CYMBALS,
    ECHO,
    INTONATION,
    LEVELS,
    NOISE,
    REALISM,
    TEMPO,
    TIMING,
    build_score,
    random_hymn,
    random_settings,
    realistic,
    synthesise,
)

# taken on the commit before the realism fields existed (ce25ba9): random_hymn(3) sung with its settings
AUDIO_SHA = "28bf5f15fa7e6f9e605742cf9894a8ff6131477cee73781001b8d631b1bdb4b8"
TRUTH_SHA = "06dd34dded5d5fe4b474515c8bd0c0402f6f210f409e62f7784394a44ed5fd86"


def settings(half_note_s=0.5, step_cents=200.0, **more):
    return SynthSettings(
        seed=1,
        sections=(SynthSection(first_phrase=0, half_note_s=half_note_s, step_cents=step_cents),),
        **more,
    )


def score_of(text, **more):
    return build_score(parse_hymn(text), settings(**more))


def test_defaults_are_byte_identical():
    hymn = random_hymn(3)
    sung = synthesise(hymn.string, random_settings(3, len(hymn.string.phrases)))
    assert hashlib.sha256(sung.samples.tobytes()).hexdigest() == AUDIO_SHA
    assert hashlib.sha256(sung.truth.model_dump_json().encode()).hexdigest() == TRUTH_SHA


def test_stream_constants_are_distinct():
    streams = [TIMING, NOISE, ECHO, CYMBALS, REALISM, LEVELS, INTONATION, TEMPO]
    assert len(set(streams)) == len(streams)


def test_intonation_scatter_spread():
    notes = score_of("p1 ltr: a:1" + " 1" * 199, intonation_sd_cents=20).notes
    assert len(notes) == 200
    assert 16 <= np.std([n.cents for n in notes]) <= 24


def test_uneven_levels_keep_mean_step():
    notes = score_of("p1 ltr: a:1" + " ^ 1" * 40, step_cents=100.0, level_unevenness=0.2).notes
    gaps = np.diff([n.cents for n in notes])
    assert len(gaps) == 40
    assert all(80 <= g <= 120 for g in gaps)
    assert abs(gaps.mean() - 100) <= 5


def test_timing_sd_log():
    notes = score_of("p1 ltr: a:1" + " 1" * 299, timing_sd_log=0.1).notes
    lengths = np.array([float(n.end - n.start) for n in notes])
    assert 0.08 <= np.std(np.log(lengths)) <= 0.12
    assert abs(np.median(lengths) - 0.5) <= 0.03 * 0.5


def test_tempo_drift_is_slow():
    notes = score_of("p1 ltr: a:1" + " 1" * 299, tempo_drift_sd_log=0.1).notes
    logs = np.log([float(n.end - n.start) for n in notes])
    assert np.corrcoef(logs[:-1], logs[1:])[0, 1] >= 0.8


def test_realistic_draws_in_range_and_is_seeded():
    base = settings(timing_wobble=0.1)
    assert realistic(base, 5) == realistic(base, 5)
    for seed in range(50):
        got = realistic(base, seed)
        assert 10 <= got.intonation_sd_cents <= 30
        assert got.level_unevenness == 0.2
        assert 0.05 <= got.timing_sd_log <= 0.20
        assert 0 <= got.tempo_drift_sd_log <= 0.10
        assert got.timing_wobble == 0
        assert got.sections == base.sections


@pytest.mark.parametrize(
    "field,bad",
    [
        ("intonation_sd_cents", -1),
        ("intonation_sd_cents", 201),
        ("level_unevenness", -0.1),
        ("level_unevenness", 0.51),
        ("timing_sd_log", -0.1),
        ("timing_sd_log", 1.1),
        ("tempo_drift_sd_log", -0.1),
        ("tempo_drift_sd_log", 1.1),
    ],
)
def test_fields_validate(field, bad):
    with pytest.raises(ValidationError):
        settings(**{field: bad})
