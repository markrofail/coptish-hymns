import numpy as np
import pytest

from hymnstring.contracts import NoteStarts
from hymnstring.nodes.pulse_unit import config
from hymnstring.nodes.pulse_unit.unit import durations, estimate, table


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
