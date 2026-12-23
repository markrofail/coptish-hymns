import pytest

from hymnstring.contracts import GroundTruth
from hymnstring.contracts.audio import NoteStarts
from hymnstring.contracts.base import TimeSpan
from hymnstring.nodes.note_onsets.evaluate import breaths_inside_text, main


def span(a, b):
    return TimeSpan(start_s=a, end_s=b)


def test_breaths_inside_text_drops_a_trailing_rest():
    spans = (span(0.5, 0.8), span(2.0, 2.5), span(0.0, 0.1))

    assert breaths_inside_text(spans, 0.2, 2.0) == [span(0.5, 0.8)]


@pytest.mark.parametrize("count", ["0", "-3"])
def test_synthetic_needs_at_least_one_hymn(count, capsys):
    assert main(["synthetic", "--count", count]) == 2
    assert "--count" in capsys.readouterr().err


def test_main_needs_a_subcommand():
    with pytest.raises(SystemExit) as stop:
        main([])
    assert stop.value.code == 2


def notes_at(*times):
    from hymnstring.contracts.audio import NoteStart

    return NoteStarts(
        notes=tuple(NoteStart(start_s=t, syllable_index=0, cause="pitch_change", confidence=1.0) for t in times), breaths=()
    )


def write_taps(path, window, taps):
    import json

    path.write_text(json.dumps({"piece": "p", "recording": "r.wav", "window_s": list(window), "taps": taps,
                                "saved_at": "2026-01-01"}), encoding="utf-8")
    return path


def test_score_taps_finds_a_constant_offset():
    from hymnstring.nodes.note_onsets.evaluate import NoteTaps, score_taps

    score = score_taps(notes_at(10.0, 12.0, 15.0, 21.0), NoteTaps((10.0, 20.0), (10.08, 12.08, 15.08, 18.0)))

    assert (score.taps, score.found, score.matched) == (4, 3, 0)
    assert score.offset_s == pytest.approx(-0.08)
    assert score.matched_shifted == 3
    assert score.f1 == 0
    assert score.f1_shifted == pytest.approx(6 / 7)


def test_score_taps_without_matches_has_no_offset():
    from hymnstring.nodes.note_onsets.evaluate import NoteTaps, score_taps

    score = score_taps(notes_at(1.0), NoteTaps((0.0, 5.0), (3.0,)))

    assert score.offset_s is None
    assert score.matched_shifted == 0


def test_read_note_taps_sorts_and_ignores_other_fields(tmp_path):
    from hymnstring.nodes.note_onsets.evaluate import read_note_taps

    taps = read_note_taps(write_taps(tmp_path / "t.json", (35, 65), [40.0, 36, 50.5]))

    assert taps.window_s == (35.0, 65.0)
    assert taps.taps == (36.0, 40.0, 50.5)


@pytest.mark.parametrize("window, taps", [
    ((0, 10), [11.0]), ((0, 10), [-1.0]), ((0, 10), ["a"]), ((0, 10), [True]), ((5, 5), []), ((6, 5), []),
    ((float("nan"), 10), []), ((0, float("inf")), []), ((0, 10), [float("nan")]),  # json reads NaN, Infinity
])
def test_read_note_taps_rejects_bad_documents(tmp_path, window, taps):
    from hymnstring.nodes.note_onsets.evaluate import read_note_taps

    with pytest.raises(ValueError):
        read_note_taps(write_taps(tmp_path / "t.json", window, taps))


def test_taps_command_on_a_sung_hymn(tmp_path, rmvpe_weights, capsys):
    import re

    from hymnstring.synth import write_wav
    from onset_helpers import sung

    samples, truth = sung("p1 ltr: a:4 4 ^ 4")
    audio = tmp_path / "hymn.wav"
    write_wav(audio, samples, 16000)
    times = tmp_path / "times.json"
    times.write_text(truth.syllable_times.model_dump_json(), encoding="utf-8")
    taps = write_taps(tmp_path / "taps.json", (0.0, len(samples) / 16000),
                      [n.start_s for n in truth.note_starts.notes])
    out = tmp_path / "starts.json"

    code = main(["taps", "--recording", str(audio), "--times", str(times), "--taps", str(taps),
                 "--out", str(out)])

    shown = capsys.readouterr().out
    assert code == 0
    assert out.exists()
    assert float(re.search(r"F1 ([0-9.]+)", shown).group(1)) >= 0.8


def test_taps_command_rejects_a_malformed_taps_file(tmp_path, capsys):
    bad = tmp_path / "taps.json"
    bad.write_text("{not json", encoding="utf-8")
    other = tmp_path / "x.json"
    other.write_text("{}", encoding="utf-8")

    code = main(["taps", "--recording", str(other), "--times", str(other), "--taps", str(bad)])

    assert code == 2
    assert "Traceback" not in capsys.readouterr().err


def _row(seed, inside, breaths):
    from hymnstring.nodes.note_onsets.evaluate import MatchScore, _Row

    return _Row(seed, MatchScore(*inside), MatchScore(*inside), MatchScore(*breaths), {})


def test_cli_hint_radius_sets_the_rule(monkeypatch, capsys):
    from hymnstring.nodes.note_onsets import config
    from hymnstring.nodes.note_onsets import evaluate as onsets_evaluate

    monkeypatch.setattr(config, "HINT_RADIUS_S", config.HINT_RADIUS_S)
    seen = []

    def collect(seeds):
        seen.append(config.HINT_RADIUS_S)
        return [_row(0, (10, 10, 10), (1, 1, 1))]

    monkeypatch.setattr(onsets_evaluate, "_collect", collect)
    main(["synthetic", "--first-seed", "0", "--count", "1", "--hint-radius", "0"])
    assert seen == [0.0]
    assert main(["synthetic", "--first-seed", "0", "--count", "1", "--hint-radius", "-0.1"]) == 2
    assert seen == [0.0]  # a negative radius is refused before anything runs
    capsys.readouterr()


def test_synthetic_prints_exact_counts(monkeypatch, capsys):
    from hymnstring.nodes.note_onsets import config
    from hymnstring.nodes.note_onsets import evaluate as onsets_evaluate

    monkeypatch.setattr(config, "HINT_RADIUS_S", config.HINT_RADIUS_S)
    rows = [_row(0, (10, 9, 8), (2, 2, 2)), _row(1, (10, 11, 9), (1, 0, 0))]
    monkeypatch.setattr(onsets_evaluate, "_collect", lambda seeds: rows)
    main(["synthetic", "--first-seed", "0", "--count", "2"])
    lines = capsys.readouterr().out.splitlines()
    k = next(i for i, line in enumerate(lines) if line.startswith("overall:"))
    assert lines[k + 1] == ("counts: inside syllables matched 17/20 true (20 found), F1 0.8500; "
                            "breaths inside the text matched 2/3 true (2 found)")
