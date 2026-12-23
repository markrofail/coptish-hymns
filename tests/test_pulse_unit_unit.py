import numpy as np
import pytest

from hymnstring.contracts import NoteStarts
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.unit import confidence, durations, estimate, fit_quality, split_half, table


def _mult(u, mults):
    return np.array([m * u for m in mults])


def _exact(u=0.3):
    return _mult(u, [1] * 6 + [2] * 6 + [3] * 3 + [4] * 3 + [1 / 3] * 3)


def test_exact_multiples():
    f = estimate(_exact())
    assert f.half_note_s == pytest.approx(0.3, rel=0.02)
    assert f.confidence >= 0.9


def test_wobble():
    rng = np.random.default_rng(7)
    good = 0
    for _ in range(50):
        d = _exact() * rng.uniform(0.85, 1.15, size=len(_exact()))
        good += abs(estimate(d).half_note_s / 0.3 - 1) <= 0.10
    assert good >= 48


def test_octave_guard():
    d = _mult(0.25, [1] * 8 + [2] * 8 + [4] * 4 + [0.5] * 3)
    assert estimate(d).half_note_s != pytest.approx(0.125, rel=0.02)


def test_cannot_tell_half_from_full():
    f = estimate(np.full(12, 0.6))
    assert min(abs(f.half_note_s / 0.3 - 1), abs(f.half_note_s / 0.6 - 1)) <= 0.02
    assert f.confidence <= 0.6


def _ns(starts, breaths=()):
    return NoteStarts.model_validate(
        {
            "notes": [
                {"start_s": s, "syllable_index": i, "cause": "syllable_start", "confidence": 1.0}
                for i, s in enumerate(starts)
            ],
            "breaths": [{"start_s": a, "end_s": b} for a, b in breaths],
        }
    )


def test_durations_breath_cuts_note_and_adds_itself():
    s, d = durations(_ns([0.0, 2.0], [(0.8, 1.2)]), 3.0)
    assert np.allclose(s, [0.0, 0.8, 2.0])
    assert np.allclose(d, [0.8, 0.4, 1.0])


def test_durations_last_note_ends_at_text_end():
    s, d = durations(_ns([0.0, 0.5]), 1.7)
    assert np.allclose(d, [0.5, 1.2])


def test_durations_drops_short_notes():
    s, d = durations(_ns([0.0, 0.5, 0.52]), 1.5)
    assert np.allclose(s, [0.0, 0.52])
    assert np.allclose(d, [0.5, 0.98])


def test_empty_raises():
    with pytest.raises(ValueError, match="no note durations"):
        estimate(np.array([]))


def test_table_shape_and_finite_max():
    t = table(np.array([0.2, 0.5, 1.0, 5.0]))
    assert t.shape == (4, config.GRID)
    assert np.isfinite(t.max(axis=1)).all()


def test_split_half_agreement():
    assert split_half(_exact()) >= 0.95
    two = np.concatenate([_exact(0.2), _exact(0.3)])
    assert split_half(two) == pytest.approx(0.67, abs=0.05)
    assert split_half(_exact()[:8]) == 0.0


def test_fit_quality_signs():
    rng = np.random.default_rng(21)
    comb = _exact(0.3) * rng.uniform(0.97, 1.03, size=len(_exact()))
    assert fit_quality(comb, 0.3) > -0.1
    smooth = np.exp(rng.normal(np.log(0.4), 0.6, size=200))
    assert fit_quality(smooth, estimate(smooth).half_note_s) < -0.5


def test_confidence_rules(monkeypatch):
    rng = np.random.default_rng(22)
    good = _exact() * rng.uniform(0.97, 1.03, size=len(_exact()))
    bad = np.exp(rng.normal(np.log(0.4), 0.6, size=100))
    for rule in ("split", "fit", "min"):
        monkeypatch.setattr(config, "CONFIDENCE_RULE", rule)
        for d in (good, bad):
            assert 0.0 <= confidence(d, estimate(d)) <= 1.0
        assert confidence(good, estimate(good)) > confidence(bad, estimate(bad))
    f = estimate(good)
    monkeypatch.setattr(config, "CONFIDENCE_RULE", "split")
    split = confidence(good, f)
    assert split == split_half(good)
    monkeypatch.setattr(config, "CONFIDENCE_RULE", "fit")
    q = fit_quality(good, f.half_note_s)
    want = min(max((q - config.FQ_LOW) / (config.FQ_HIGH - config.FQ_LOW), 0.0), 1.0)
    assert confidence(good, f) == pytest.approx(want)
    monkeypatch.setattr(config, "CONFIDENCE_RULE", "min")
    assert confidence(good, f) == pytest.approx(min(split, want))
    assert confidence(good[:3], f) == 0.0


def test_table_reads_sig_at_call_time(monkeypatch):
    d = _exact()[:20]
    before = table(d)
    monkeypatch.setattr(config, "SIG", config.SIG * 2)
    assert not np.array_equal(table(d), before)
    assert np.array_equal(table(d, sig=config.SIG / 2), before)


def _case(name):
    from tests import pulse_unit_cases as cases

    return np.array(getattr(cases, name)) * cases.UNITS[name], cases.UNITS[name]


@pytest.mark.parametrize("name", ["LONG_REST", "MERGED_NOTE", "SHORT_SPLITS"])
def test_a_few_out_of_range_durations_do_not_flip_the_unit(name):
    d, unit = _case(name)

    assert estimate(d).half_note_s == pytest.approx(unit, rel=0.10)


def test_many_long_notes_still_rule_out_half_the_unit():
    d, unit = _case("MOSTLY_FAST")

    assert estimate(d).half_note_s == pytest.approx(unit, rel=0.10)


def test_a_duration_outside_the_comb_scores_at_least_the_floor_and_one_between_teeth_does_not():
    from hymnstring.nodes.pulse_unit.unit import units

    grid = units()
    j = int(np.argmin(abs(grid - 0.3)))
    u = grid[j]
    floor = np.log(config.TAIL_FLOOR)
    # far past the longest length, far below the shortest, and midway between lengths 1 and 2
    t = table(np.array([10 * u, u / 20, np.sqrt(2) * u]), sig=0.03)

    assert t[0, j] == pytest.approx(floor)
    assert t[1, j] == pytest.approx(floor)
    assert t[2, j] < floor - 10


def test_table_takes_a_prior(monkeypatch):
    d = _exact()[:20]
    flat = (1.0,) * len(config.LENGTHS)
    given = table(d, prior=flat)
    monkeypatch.setattr(config, "PRIOR", flat)

    assert np.array_equal(given, table(d))
