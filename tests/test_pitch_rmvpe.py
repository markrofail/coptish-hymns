import numpy as np
import pytest

from hymnstring.nodes.pitch_contour import config, rmvpe
from hymnstring.synth import random_hymn, random_settings, synthesise

CENTS_100 = 1997.3794084376191 + 2000


def peaked(*bins, value=1.0, frames=1):
    sal = np.zeros((frames, 360))
    for b in bins:
        sal[:, b] = value
    return sal


# -- decode, with no model


def test_decode_a_single_peak():
    f0, conf = rmvpe.decode(peaked(100))
    assert f0[0] == pytest.approx(10 * 2 ** (CENTS_100 / 1200), rel=1e-6)
    assert conf[0] == 1.0
    assert f0.dtype == conf.dtype == np.float64


def test_decode_two_equal_bins_gives_the_midpoint():
    f0, _ = rmvpe.decode(peaked(100, 101))
    assert 1200 * np.log2(f0[0] / 10) == pytest.approx(CENTS_100 + 10, abs=1e-6)


def test_decode_weak_frame_is_nan_with_its_confidence():
    f0, conf = rmvpe.decode(peaked(100, value=0.2))
    assert np.isnan(f0[0]) and conf[0] == pytest.approx(0.2)


def test_decode_at_the_edges():
    f0, conf = rmvpe.decode(np.vstack([peaked(0), peaked(359)]))
    assert np.isfinite(f0).all() and (conf == 1.0).all()


def test_decode_clips_confidence():
    _, conf = rmvpe.decode(np.vstack([peaked(5, value=3.0), peaked(5, value=-1.0)]))
    assert conf.tolist() == [1.0, 0.0]


def test_windows_fold_a_short_tail():
    assert rmvpe._windows(6000, 6000) == [(0, 6000)]
    assert rmvpe._windows(6030, 6000) == [(0, 6030)]
    assert rmvpe._windows(6100, 6000) == [(0, 6000), (6000, 6100)]
    assert rmvpe._windows(10, 6000) == [(0, 10)]


# -- with the model


def test_a_sine_is_tracked(rmvpe_weights):
    t = np.arange(32000) / 16000
    f0, conf = rmvpe.track((0.3 * np.sin(2 * np.pi * 220 * t)).astype(np.float32))
    middle = slice(50, 150)
    assert np.isfinite(f0[middle]).all()
    assert np.abs(1200 * np.log2(f0[middle] / 220)).max() < 10


@pytest.mark.parametrize("n", [0, 1, 159, 160, 32000, 32001])
def test_frame_count(rmvpe_weights, n):
    sal = rmvpe.salience(np.zeros(n, dtype=np.float32))
    assert sal.shape == (n // 160 + 1, 360)


def long_singing(seconds):
    parts, total, seed = [], 0.0, 0
    while total < seconds:
        hymn = random_hymn(seed)
        sung = synthesise(hymn.string, random_settings(seed, len(hymn.string.phrases)))
        parts.append(sung.samples.astype(np.float32))
        total += len(parts[-1]) / 16000
        seed += 1
    return np.concatenate(parts)


def test_windows_agree_with_one_whole_pass(rmvpe_weights, capsys):
    samples = long_singing(150)
    assert len(samples) / 16000 > config.WINDOW_S * 2  # at least two seams
    windowed = rmvpe.decode(rmvpe.salience(samples))
    whole = rmvpe.decode(rmvpe.salience(samples, window_s=len(samples) / 16000 + 1))
    voiced = np.isfinite(windowed[0]), np.isfinite(whole[0])
    voicing = (voiced[0] == voiced[1]).mean()
    both = voiced[0] & voiced[1]
    cents = np.abs(1200 * np.log2(windowed[0][both] / whole[0][both]))
    within = (cents <= 1).mean()
    with capsys.disabled():
        print(f"\nseam: {len(samples) / 16000:.0f} s, voicing agrees {voicing:.5f}, within 1 cent {within:.5f}")
    assert voicing >= 0.995
    assert within >= 0.99


def test_a_short_tail_is_folded_in(rmvpe_weights, monkeypatch):
    seen = []
    real = rmvpe._session()

    class Spy:
        def run(self, names, feed):
            seen.append(feed["audio"].shape[1])
            return real.run(names, feed)

    monkeypatch.setattr(rmvpe, "_session", lambda: Spy())
    n = 2 * 16000 + 4800  # 2.3 s: with 1 s windows the 0.3 s tail joins the second window
    sal = rmvpe.salience(np.zeros(n, dtype=np.float32), window_s=1)
    assert sal.shape == (n // 160 + 1, 360)
    assert len(seen) == 2 and min(seen) >= 1


def test_track_equals_decode_of_salience_across_windows(rmvpe_weights):
    samples = long_singing(6)
    got = rmvpe.track(samples, window_s=1)
    want = rmvpe.decode(rmvpe.salience(samples, window_s=1))
    for a, b in zip(got, want):
        np.testing.assert_array_equal(a, b)
    assert len(got[0]) == len(samples) // 160 + 1
