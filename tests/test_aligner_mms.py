import numpy as np
import pytest

from hymnstring.models import MMS_FA, ModelError
from hymnstring.nodes.lyric_aligner import mms
from hymnstring.nodes.lyric_aligner.ctc import AlignError


class FakeSession:
    """Logits for each frame depend only on that frame's own 400 samples, and survive normalisation."""

    def run(self, names, feed):
        x = feed["input_values"][0]
        count = (len(x) - 400) // 320 + 1
        logits = np.zeros((1, count, 31), dtype=np.float32)
        for t in range(count):
            logits[0, t, int(np.argmax(x[320 * t : 320 * t + 400])) % 31] = 5.0
        return [logits]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(mms, "_session", lambda: FakeSession())


def test_frames():
    assert [mms.frames(n) for n in (0, 399, 400, 719, 720, 16000)] == [0, 0, 1, 1, 2, 49]


@pytest.mark.parametrize("count", [999, 900, 930])  # 20 s; an exact multiple of 150; a tail of 30 frames
def test_windows_match_one_pass(fake, count):
    samples = 320 * (count - 1) + 400
    x = np.random.default_rng(1).standard_normal(samples).astype(np.float32)
    assert mms.frames(samples) == count
    windowed = mms.emissions(x, window_s=3)
    assert windowed.shape == (count, 29) and windowed.dtype == np.float32
    assert np.array_equal(windowed, mms.emissions(x, window_s=1000))


def test_short_audio_raises(fake):
    x = np.random.default_rng(2).standard_normal(400).astype(np.float32)
    with pytest.raises(AlignError, match="too short to align"):
        mms.emissions(x[:399])
    assert mms.emissions(x).shape == (1, 29)


def test_real_model_shape(mms_weights):
    t = np.arange(32000) / 16000
    x = (0.3 * np.sin(2 * np.pi * 220 * t) * (1 + 0.2 * np.sin(2 * np.pi * 5 * t))).astype(np.float32)
    out = mms.emissions(x)
    assert out.shape == (mms.frames(32000), 29)
    lse = np.log(np.exp(out[:, :28].astype(np.float64)).sum(axis=1))
    assert np.abs(lse).max() < 1e-4
    assert (out[:, 28] == 0).all()


def test_damaged_weights(tmp_path, monkeypatch):
    path = tmp_path / MMS_FA.relative_path
    path.parent.mkdir(parents=True)
    with path.open("wb") as handle:
        handle.truncate(MMS_FA.size)  # sparse: all zeros, so not a valid graph
    monkeypatch.setenv("HYMNSTRING_MODELS", str(tmp_path))
    mms._session.cache_clear()
    try:
        with pytest.raises(ModelError, match="python -m hymnstring.models fetch mms_fa") as info:
            mms._session()
        assert str(path) in str(info.value)
    finally:
        mms._session.cache_clear()
