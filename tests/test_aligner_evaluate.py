import json

import pytest
from aligner_helpers import ROOT

from hymnstring.contracts import HymnText, SyllableTimes
from hymnstring.contracts.audio import SyllableTime
from hymnstring.nodes.lyric_aligner import align, config
from hymnstring.nodes.lyric_aligner.evaluate import StartScore, main, passes, read_taps, score_starts
from hymnstring.synth import random_hymn, random_settings, synthesise, write_wav
from hymnstring.text import prepare


def times_at(*starts):
    return SyllableTimes(
        syllables=tuple(
            SyllableTime(syllable_index=i, start_s=s, end_s=s + 0.1, confidence=1.0)
            for i, s in enumerate(starts)
        ),
        catch_all=(),
    )


def test_score_starts_exact_figures():
    # errors +0.02, -0.04, +0.30 and a skipped tap
    got = times_at(1.02, 2.0, 3.30, 4.0)
    score = score_starts(got, [1.0, 2.04, 3.0, None])
    assert score.count == 3
    assert score.median_error_s == pytest.approx(0.04)
    assert score.signed_median_s == pytest.approx(0.02)
    assert score.within_250 == pytest.approx(2 / 3)


def test_score_starts_within_250_is_inclusive():
    score = score_starts(times_at(1.25, 2.0), [1.0, 2.0])
    assert score.within_250 == 1.0


def test_score_starts_rejects_bad_lengths_and_no_taps():
    with pytest.raises(ValueError, match="2 syllables but 1 taps"):
        score_starts(times_at(1.0, 2.0), [1.0])
    with pytest.raises(ValueError, match="no tap"):
        score_starts(times_at(1.0), [None])


@pytest.mark.parametrize(
    "median, within, expected",
    [(0.100, 0.90, True), (0.1001, 0.90, False), (0.100, 0.8999, False), (0.05, 1.0, True)],
)
def test_passes_boundaries(median, within, expected):
    assert passes(StartScore(10, median, 0.0, 0.2, within)) is expected


def prepared(count_line=0):
    data = json.loads((ROOT / "fixtures" / "text_prep" / "hand_counts.json").read_text(encoding="utf-8"))
    return HymnText(text=data["lines"][count_line]["line"], tradition="greco_bohairic")


def write_taps(path, text, taps, **over):
    doc = {"piece": "x", "fingerprint": text.fingerprint, "recording": "sung.wav", "syllables": len(text.syllables),
           "taps": taps, "not_sung": [], "edits": 0, "saved_at": "now", **over}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_read_taps_maps_not_sung_and_nulls(tmp_path):
    text = prepare(prepared())
    n = len(text.syllables)
    taps = [float(i) for i in range(n)]
    taps[3] = None
    got = read_taps(write_taps(tmp_path / "t.json", text, taps, not_sung=[5]), text)
    assert got[3] is None and got[5] is None and got[0] == 0.0 and len(got) == n


def test_read_taps_rejects_mismatches_and_malformed(tmp_path):
    text = prepare(prepared())
    n = len(text.syllables)
    good = [0.0] * n
    with pytest.raises(ValueError, match="fingerprint"):
        read_taps(write_taps(tmp_path / "a.json", text, good, fingerprint="other"), text)
    with pytest.raises(ValueError, match="taps"):
        read_taps(write_taps(tmp_path / "b.json", text, good[:-1], syllables=n - 1), text)
    with pytest.raises(ValueError, match="syllables"):
        read_taps(write_taps(tmp_path / "c.json", text, good, syllables=n + 1), text)
    with pytest.raises(ValueError, match="list"):
        read_taps(write_taps(tmp_path / "d.json", text, "nope"), text)
    with pytest.raises(ValueError, match="number"):
        read_taps(write_taps(tmp_path / "e.json", text, ["a", *good[1:]]), text)
    (tmp_path / "f.json").write_text(json.dumps({"piece": "x"}), encoding="utf-8")
    with pytest.raises(ValueError, match="fingerprint"):
        read_taps(tmp_path / "f.json", text)


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(ROOT / "fixtures" / "llm"))
    monkeypatch.setattr(config, "BACKEND", "split")
    hymn = prepared()
    text_path = tmp_path / "text.json"
    text_path.write_text(hymn.model_dump_json(), encoding="utf-8")
    seed = 3
    settings = random_settings(seed, len(random_hymn(seed).string.phrases)).model_copy(
        update={"sample_rate_hz": 16000, "noise_snr_db": None, "echo_rt60_s": None}
    )
    samples = synthesise(random_hymn(seed).string, settings).samples[: 6 * 16000]
    wav = tmp_path / "sung.wav"
    write_wav(wav, samples, 16000)
    text = prepare(hymn)
    times = align.split(len(samples) / 16000, len(text.syllables))
    return tmp_path, text_path, wav, text, [s.start_s for s in times.syllables]


def argv(tmp_path, text_path, wav, taps_path, *extra):
    return ["--text", str(text_path), "--recording", str(wav), "--taps", str(taps_path), *extra]


def test_cli_pass_names_both_backends(setup, capsys):
    tmp_path, text_path, wav, text, starts = setup
    taps = write_taps(tmp_path / "taps.json", text, starts)
    out = tmp_path / "times.json"
    assert main(argv(tmp_path, text_path, wav, taps, "--out", str(out))) == 0
    report = capsys.readouterr().out
    assert "split" in report and "split baseline" in report and "word-initial" in report and "PASS" in report
    assert len(SyllableTimes.model_validate_json(out.read_text()).syllables) == len(starts)


def test_cli_shifted_taps_fail(setup, capsys):
    tmp_path, text_path, wav, text, starts = setup
    taps = write_taps(tmp_path / "taps.json", text, [s + 1.0 for s in starts])
    assert main(argv(tmp_path, text_path, wav, taps)) == 1
    assert "FAIL" in capsys.readouterr().out


def test_cli_bad_input_exits_2_without_traceback(setup, capsys, monkeypatch):
    tmp_path, text_path, wav, text, starts = setup
    taps = write_taps(tmp_path / "taps.json", text, starts)
    assert main(argv(tmp_path, text_path, wav, tmp_path / "missing.json")) == 2
    bad = write_taps(tmp_path / "bad.json", text, starts, fingerprint="other")
    assert main(argv(tmp_path, text_path, wav, bad)) == 2
    (tmp_path / "junk.json").write_text("{", encoding="utf-8")
    assert main(argv(tmp_path, tmp_path / "junk.json", wav, taps)) == 2
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(tmp_path / "empty"))
    assert main(argv(tmp_path, text_path, wav, taps)) == 2
    err = capsys.readouterr().err
    assert "Traceback" not in err and err.count("\n") == 4


def test_cli_warns_when_the_taps_are_for_another_recording(setup, capsys):
    tmp_path, text_path, wav, text, starts = setup
    taps = write_taps(tmp_path / "taps.json", text, starts, recording="other.mp3")
    assert main(argv(tmp_path, text_path, wav, taps)) == 0
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "other.mp3" in err and wav.name in err
    same = write_taps(tmp_path / "same.json", text, starts, recording=wav.name)
    assert main(argv(tmp_path, text_path, wav, same)) == 0
    assert capsys.readouterr().err == ""
