import numpy as np
import pytest

from hymnstring.contracts import SyllableTimes
from hymnstring.contracts.text import Sounds, SyllableSound
from hymnstring.harness import ContractError, run_node
from hymnstring.nodes.lyric_aligner import NODE, config
from hymnstring.nodes.lyric_aligner.align import split, targets_for, times_from_path
from hymnstring.nodes.lyric_aligner.ctc import AlignError, cells_needed, force_align, frames_needed
from hymnstring.nodes.lyric_aligner.mms import STAR

from aligner_helpers import example_input, sounds_of


def test_frames_needed_counts_equal_neighbours():
    assert frames_needed([3, 4, 4, 2]) == 5
    assert frames_needed([3, 4, 5]) == 3


def test_targets_for():
    targets, owners = targets_for(sounds_of("en", "ni"))
    assert targets == [28, 3, 4, 4, 2, 28]
    assert owners == [-1, 0, 0, 1, 1, -1]


def test_targets_for_rejects_a_letter_the_model_lacks():
    # model_construct skips the contract's letter pattern, so targets_for itself must refuse the letter
    bad = Sounds.model_construct(
        tradition="greco_bohairic",
        syllables=(SyllableSound.model_construct(syllable_index=0, sounds=("x",), romanised="enZ",
                                                 silent=(), added=()),),
    )
    with pytest.raises(AlignError) as raised:
        targets_for(bad)
    assert type(raised.value) is AlignError
    assert str(raised.value) == "syllable 0: the model has no letter 'Z'"


def test_cells_needed():
    assert cells_needed(10, [3, 4]) == 50
    assert cells_needed(6, [1, 2]) == 30


def test_run_refuses_an_over_long_alignment_before_the_model(tmp_path, monkeypatch):
    from hymnstring.contracts import AlignerInput, Voice
    from hymnstring.nodes.lyric_aligner import align as align_module
    from hymnstring.synth import write_wav

    path = tmp_path / "quiet.wav"
    write_wav(path, np.zeros(16000 * 2, dtype=np.float32), 16000)
    voice = Voice(path=str(path), sample_rate_hz=16000, duration_s=2.0, backend="bypass", accompaniment_path=None)

    def never(samples):
        pytest.fail("mms.emissions was called before the size check")

    monkeypatch.setattr(config, "MAX_CELLS", 100)
    monkeypatch.setattr(align_module.mms, "emissions", never)
    with pytest.raises(ContractError, match="MAX_CELLS") as raised:
        align_module.run(AlignerInput(voice=voice, sounds=sounds_of("la", "ma")))
    assert "100" in str(raised.value) and "aligner cells" in str(raised.value)


def test_times_from_path():
    targets, owners = targets_for(sounds_of("en", "ni"))
    path = np.array([0, 0, 0, 1, -1, 2, 2, -1, 3, 4, 4, -1, -1, 5, 5, 5, 5, 5, 5, 5])
    lp = np.full((20, 29), np.log(0.01))
    for t, k in enumerate(path):
        if k >= 0:
            lp[t, targets[k]] = np.log(0.5)
    got = times_from_path(path, targets, owners, lp, 0.5)
    assert isinstance(got, SyllableTimes)
    first, second = got.syllables
    assert (first.start_s, first.end_s) == (1.5, 4.0)
    assert (second.start_s, second.end_s) == (4.0, 6.5)
    assert first.confidence == pytest.approx(0.5)
    assert [(s.start_s, s.end_s) for s in got.catch_all] == [(0.0, 1.5), (6.5, 10.0)]
    SyllableTimes.model_validate(got.model_dump())


def test_a_syllable_with_nothing_after_it_ends_with_the_audio():
    path = np.array([-1, 0, 1, 1, 1])
    lp = np.full((5, 29), np.log(0.1))
    got = times_from_path(path, [3, 4], [0, 0], lp, 1.0)
    assert (got.syllables[0].start_s, got.syllables[0].end_s) == (1.0, 5.0)
    assert got.catch_all == ()


def test_equal_letters_across_boundary():
    targets, owners = targets_for(sounds_of("en", "ni"))
    lp = np.full((12, 29), np.log(0.001))
    lp[:, 0] = np.log(0.2)
    for t, tok in zip(range(12), [STAR, STAR, 3, 3, 4, 4, 4, 4, 2, 2, STAR, STAR]):
        lp[t, tok] = np.log(0.9)
    path = force_align(lp, targets)
    got = times_from_path(path, targets, owners, lp, 1.0)
    first, second = got.syllables
    assert first.start_s < second.start_s
    assert first.end_s == second.start_s


def test_split():
    got = split(10.0, 4)
    assert [(s.start_s, s.end_s) for s in got.syllables] == [(0.0, 2.5), (2.5, 5.0), (5.0, 7.5), (7.5, 10.0)]
    assert {s.confidence for s in got.syllables} == {0.0}
    assert got.catch_all == ()


def test_run_split_backend(monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "split")
    payload = example_input()
    out = run_node(NODE, payload)
    assert len(out["syllables"]) == len(payload["sounds"]["syllables"])
    assert out["syllables"][-1]["end_s"] == pytest.approx(11.0)


def test_unknown_backend(monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "nope")
    payload = example_input()
    with pytest.raises(ContractError, match="nope"):
        run_node(NODE, payload)


def test_no_syllables(monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "split")
    payload = example_input()
    payload["sounds"]["syllables"] = []
    with pytest.raises(ContractError, match="^lyric_aligner: nothing to align$"):
        run_node(NODE, payload)
