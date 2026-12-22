import pytest

from hymnstring.contracts import PulseUnit, SyllableTimes
from hymnstring.contracts.audio import PulseSection
from hymnstring.nodes.pulse_unit.evaluate import hear, main, score, summary, synthetic_text, test_hymn as make_hymn
from hymnstring.synth import true_values


def unit_of(*sections):
    return PulseUnit(source="note_durations", sections=tuple(
        PulseSection(start_s=a, end_s=b, half_note_s=u, confidence=1.0) for a, b, u in sections))


def test_three_section_text_validates_with_a_line_per_syllable_phrase():
    string, settings = make_hymn(2)  # seed % 3 == 2: 3 sections
    text = synthetic_text(string, settings)

    assert [line.verse_index for line in text.lines][0] == 0
    assert sorted(set(line.verse_index for line in text.lines)) == [0, 1, 2]
    assert text.fingerprint == "synthetic" and text.tradition == "greco_bohairic"
    assert len(text.syllables) == len(true_values(string, settings).syllable_times.syllables)
    assert len(text.lines) <= len(string.phrases)


def test_every_phrase_that_starts_a_syllable_is_a_line():
    from hymnstring.notation import FlatNote, Syllable, parse_hymn, walk_chains

    string, settings = make_hymn(2)
    starting = sum(
        any(isinstance(e, FlatNote) and isinstance(e.lyric, Syllable) for e in w.flat.events)
        for w in walk_chains(parse_hymn(string.text)))

    assert len(synthetic_text(string, settings).lines) == starting


def test_one_verse_puts_every_line_in_verse_0():
    string, settings = make_hymn(2)

    assert {line.verse_index for line in synthetic_text(string, settings, one_verse=True).lines} == {0}


def test_hymn_settings():
    string, settings = make_hymn(5)
    assert len(settings.sections) == 3 and len(string.phrases) == 18
    assert [s.first_phrase for s in settings.sections] == [0, 6, 12]
    assert all(0.15 <= s.half_note_s <= 0.5 for s in settings.sections)
    assert make_hymn(5)[1] == settings


def test_score_ratios():
    truth = unit_of((0, 5, 0.2), (5, 10, 0.4))
    got = unit_of((0, 5, 0.2), (5, 10, 0.2))

    assert score(truth, got) == pytest.approx([1.0, 0.5])


def test_score_uses_the_time_weighted_median_across_a_cut():
    truth = unit_of((0, 10, 0.2))
    # 6 s at 0.2, then 4 s at 0.4: the weighted median is 0.2
    assert score(truth, unit_of((0, 6, 0.2), (6, 10, 0.4))) == pytest.approx([1.0])
    # 4 s at 0.2, then 6 s at 0.4: the weighted median is 0.4
    assert score(truth, unit_of((0, 4, 0.2), (4, 10, 0.4))) == pytest.approx([2.0])


def test_whole_chain_on_one_short_hymn(rmvpe_weights, tmp_path):
    assert len(hear(3, tmp_path)) == 1


def test_held_out_check_with_true_notes(tmp_path):
    ratios = [r for seed in range(1000, 1024) for r in hear(seed, tmp_path, true_notes=True)]

    assert sum(abs(r - 1) <= 0.1 for r in ratios) / len(ratios) >= 0.95


def test_cli_prints_the_lines_and_the_exit_code_follows_pass_or_fail(capsys):
    code = main(["--first-seed", "0", "--count", "3", "--true-notes"])

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("seeds 0 to 2 (3 hymns, 6 sections)")
    assert lines[1].startswith("overall: within 10% in ")
    assert any(line.startswith("sections 3 (") for line in lines)
    assert lines[-3].startswith("time-weighted: unit within 10% over ")
    assert lines[-2].startswith("sections found: ") and " against 6 true" in lines[-2]
    last = lines[-1]
    assert last.startswith("unit within 10% in at least 95% of sections: ")
    assert last.endswith(("PASS", "FAIL"))
    assert code == (0 if last.endswith("PASS") else 1)


def test_cli_count_zero_exits_2_with_no_traceback(capsys):
    code = main(["--first-seed", "0", "--count", "0", "--true-notes"])

    captured = capsys.readouterr()
    assert code == 2
    assert captured.out == ""
    assert "--count must be at least 1" in captured.err
    assert "Traceback" not in captured.err


def test_summary_counts():
    got = summary([1.0, 1.15, 2.0, 0.5, 1.05])

    assert (got.w10, got.w20, got.octave) == pytest.approx((0.4, 0.6, 0.4))


def test_cli_realism_flag(capsys):
    main(["--first-seed", "0", "--count", "1", "--true-notes", "--realism"])

    out = capsys.readouterr().out
    assert "w10 " in out and "w20 " in out and "octave " in out
    assert "sections found: " in out and " true" in out


def test_realism_bars_pass_and_fail():
    from hymnstring.nodes.pulse_unit.evaluate import Summary, realism_bars

    good = realism_bars(Summary(0.81, 0.93, 0.015), 371, 401)
    assert len(good) == 4 and all(ok for _, ok in good)
    for stats, found in [(Summary(0.74, 0.93, 0.0), 10), (Summary(0.81, 0.87, 0.0), 10),
                         (Summary(0.81, 0.93, 0.03), 10), (Summary(0.81, 0.93, 0.0), 11)]:
        assert [ok for _, ok in realism_bars(stats, found, 10)].count(False) == 1


def test_cli_realism_verdict_from_realism_bars(capsys, monkeypatch):
    from hymnstring.nodes.pulse_unit import evaluate

    monkeypatch.setattr(evaluate, "summary", lambda ratios: evaluate.Summary(0.5, 0.93, 0.0))
    code = main(["--first-seed", "0", "--count", "1", "--true-notes", "--realism"])
    out = capsys.readouterr().out
    assert code == 1
    assert "realism bar within 10% 0.500 >= 0.75: FAIL" in out
    assert "realism bar within 20% 0.930 >= 0.88: PASS" in out
    assert "realism bars: FAIL" in out
    assert "wobble" not in out and "at least 95%" not in out
    monkeypatch.setattr(evaluate, "summary", lambda ratios: evaluate.Summary(0.8, 0.93, 0.0))
    assert main(["--first-seed", "0", "--count", "1", "--true-notes", "--realism"]) == 0


def test_a_hymn_with_an_extra_section_fails_even_when_another_hymn_merges_two():
    from hymnstring.nodes.pulse_unit.evaluate import extra_sections, hymn_passes

    one, split = unit_of((0, 10, 0.2)), unit_of((0, 6, 0.2), (6, 10, 0.2))
    two, merged = unit_of((0, 5, 0.2), (5, 10, 0.4)), unit_of((0, 10, 0.3))
    # summed over the two hymns, 3 sections are found for 3 true; per hymn, the first has one too many
    assert extra_sections(one, split) and not extra_sections(two, merged)
    assert not hymn_passes(one, split, score(one, split))  # the unit is right on both sides, but it has an extra cut
    assert hymn_passes(one, one, score(one, one))
    assert not hymn_passes(two, merged, score(two, merged))  # no extra section, but units off


def test_one_section_bars_pass_and_fail():
    from hymnstring.nodes.pulse_unit.evaluate import Summary, one_section_bars

    assert all(ok for _, ok in one_section_bars(Summary(0.96, 1.0, 0.02), extra=0, hymns=50))
    for stats, extra in [(Summary(0.94, 1.0, 0.0), 0), (Summary(0.96, 1.0, 0.03), 0), (Summary(1.0, 1.0, 0.0), 1)]:
        assert [ok for _, ok in one_section_bars(stats, extra, 50)].count(False) == 1


def test_cli_counts_hymns_with_more_sections_than_true(capsys):
    main(["--first-seed", "0", "--count", "3", "--true-notes"])

    lines = capsys.readouterr().out.splitlines()
    assert any(line.startswith("hymns with more sections than true: ") for line in lines)
    assert any(line.startswith("hymns with no extra section and every true section within 10%: ") for line in lines)


def test_cli_one_section_hymns(capsys):
    """The interpreter's hymns: four phrases, one tempo; the section bar is checked hymn by hymn."""
    code = main(["--hymns", "interpreter", "--first-seed", "4000", "--count", "2", "--true-notes"])

    out = capsys.readouterr().out
    assert out.startswith("seeds 4000 to 4001 (2 hymns, 2 sections)")
    assert "one-section bar no hymn with more sections than true: 0 of 2: PASS" in out
    assert out.rstrip().endswith(("one-section bars: PASS", "one-section bars: FAIL"))
    assert code == (0 if out.rstrip().endswith("PASS") else 1)
