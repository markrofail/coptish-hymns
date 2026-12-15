import math

import pytest

from hymnstring.contracts import StepSize
from hymnstring.nodes.step_size.evaluate import hear, main, score, summary, test_settings as make_settings


def steps(*sections):
    return StepSize(sections=tuple(
        {"start_s": a, "end_s": b, "step_cents": s, "confidence": 1.0} for a, b, s in sections))


def test_settings_drift_follows_the_seed():
    assert [make_settings(seed)[1].drift_cents_per_min for seed in (0, 16, 32, 48, 64, 80)] == [0, 15, -15, 30, -30, 0]
    assert make_settings(5)[0].text and make_settings(5)[1] == make_settings(5)[1]


def test_score_ratios():
    assert score(steps((0, 5, 100), (5, 10, 200)), steps((0, 5, 100), (5, 10, 100))) == pytest.approx([1.0, 0.5])


def test_score_uses_the_time_weighted_median_across_a_boundary():
    truth = steps((0, 10, 100))
    assert score(truth, steps((0, 6, 100), (6, 10, 200))) == pytest.approx([1.0])
    assert score(truth, steps((0, 4, 100), (4, 10, 200))) == pytest.approx([2.0])


def test_score_counts_none_as_a_miss():
    got = StepSize(sections=({"start_s": 0, "end_s": 10, "step_cents": None, "confidence": 0.0},))

    ratio, = score(steps((0, 10, 100)), got)

    assert math.isnan(ratio) and not abs(ratio - 1) <= 0.1


def test_whole_chain_on_one_short_hymn(rmvpe_weights, tmp_path):
    assert len(hear(3, tmp_path)) == 1


def test_true_pulse_runs_the_chain_with_the_true_pulse_unit(rmvpe_weights, tmp_path):
    assert len(hear(3, tmp_path, true_pulse=True)) == 1


def test_held_out_check_with_true_inputs(tmp_path):
    ratios = [r for seed in range(1000, 1024) for r in hear(seed, tmp_path, true_inputs=True)]

    assert sum(abs(r - 1) <= 0.1 for r in ratios) / len(ratios) >= 0.95


def test_cli_prints_the_lines_and_the_exit_code_follows_pass_or_fail(capsys):
    code = main(["--first-seed", "0", "--count", "3", "--true-inputs"])

    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("seeds 0 to 2 (3 hymns, 6 sections)")
    assert lines[1].startswith("overall: within 10% in ")
    assert any(line.startswith("drift 0 (") for line in lines)
    assert lines[-3].startswith("time-weighted: step within 10% over ")
    assert lines[-2].startswith("sections found: ") and " against 6 true" in lines[-2]
    last = lines[-1]
    assert last.startswith("step within 10% in at least 95% of sections: ")
    assert last.endswith(("PASS", "FAIL"))
    assert code == (0 if last.endswith("PASS") else 1)


def test_cli_count_zero_exits_2_with_no_traceback(capsys):
    code = main(["--first-seed", "0", "--count", "0", "--true-inputs"])

    captured = capsys.readouterr()
    assert code == 2 and captured.out == ""
    assert "--count must be at least 1" in captured.err
    assert "Traceback" not in captured.err


def test_cli_true_inputs_and_true_pulse_are_mutually_exclusive(capsys):
    with pytest.raises(SystemExit) as stopped:
        main(["--first-seed", "0", "--count", "1", "--true-inputs", "--true-pulse"])

    assert stopped.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_summary_counts_none_and_factor_two():
    got = summary([1.0, 1.15, 2.0, 0.5, math.nan, 1.05, 2.1, math.nan])

    assert (got.w10, got.w20) == pytest.approx((2 / 8, 3 / 8))
    assert got.none == pytest.approx(2 / 8)
    assert got.factor_two == pytest.approx(3 / 8)  # 2.0, 0.5 and 2.1 (within 10% of twice or half)


def test_summary_of_nothing_is_zero():
    assert summary([]) == summary([]) and summary([]).w10 == 0.0


def test_cli_realism_flag(capsys):
    main(["--first-seed", "0", "--count", "1", "--true-inputs", "--realism"])

    out = capsys.readouterr().out
    assert "w10 " in out and "w20 " in out and "none " in out and "factor2 " in out
    assert "sections found: " in out


def test_realism_bars_pass_and_fail():
    from hymnstring.nodes.step_size.evaluate import Summary, realism_bars

    assert all(ok for _, ok in realism_bars(Summary(0.743, 0.893, 0.0, 0.017)))
    for stats in [Summary(0.64, 0.9, 0.0, 0.0), Summary(0.7, 0.84, 0.0, 0.0),
                  Summary(0.7, 0.9, 0.03, 0.0), Summary(0.7, 0.9, 0.0, 0.03)]:
        assert [ok for _, ok in realism_bars(stats)].count(False) == 1


def test_cli_realism_verdict_from_realism_bars(capsys, monkeypatch):
    from hymnstring.nodes.step_size import evaluate

    monkeypatch.setattr(evaluate, "summary", lambda ratios: evaluate.Summary(0.5, 0.9, 0.0, 0.0))
    args = ["--first-seed", "0", "--count", "1", "--true-inputs", "--realism"]
    code = main(args)
    out = capsys.readouterr().out
    assert code == 1
    assert "realism bar within 10% 0.500 >= 0.65: FAIL" in out
    assert "realism bars: FAIL" in out
    assert "wobble" not in out and "at least 95%" not in out
    monkeypatch.setattr(evaluate, "summary", lambda ratios: evaluate.Summary(0.7, 0.9, 0.0, 0.0))
    assert main(args) == 0
