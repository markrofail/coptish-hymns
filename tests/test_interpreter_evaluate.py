"""The interpreter's evaluation: bars, report, per-seed scoring, and the command line. No audio, no Claude."""

import dataclasses
import json
import re
import subprocess

import pytest

from hymnstring.contracts import StepSize

from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.llm import config as llm_config
from hymnstring.nodes.hazzat_interpreter import evaluate as ev
from hymnstring.nodes.hazzat_interpreter import hymns
from hymnstring.nodes.hazzat_interpreter.evaluate import (
    HymnRow,
    PhraseRow,
    Summary,
    bars,
    evaluate_seed,
    main,
    report_lines,
)
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter
from tests.interpreter_helpers import FakeWriter, true_heard

SEED = 4000


def phrase(**kw) -> PhraseRow:
    base = dict(seed=1, phrase_id="p1", tries=1, first_parsed=True, parsed=True, passed=True, true_passes=True,
                matched=10, slots=10, true_by_type={"note": 10}, matched_by_type={"note": 10}, join_written=True,
                join_right=True, motifs=(0, 0), repeats=(0, 0))
    return PhraseRow(**{**base, **kw})


def hymn(rows, status="done") -> HymnRow:
    return HymnRow(seed=1, status=status, message="", phrases=tuple(rows), pulse_ratio=1.0, step_ratio=1.0,
                    pulse_sections=1)


def summary(rows, status="done", inputs="node", writer="claude") -> Summary:
    return Summary(inputs=inputs, writer=writer, hymns=(hymn(rows, status),), calls=0)


def verdict(summ, start):
    return next(ok for label, ok in bars(summ) if label.startswith(start))


def test_bars_hold_and_fail():
    ok = [phrase() for _ in range(100)]
    assert all(passed for _, passed in bars(summary(ok)))
    assert not verdict(summary([*ok[:99], phrase(parsed=False)]), "every output parses")
    # tokens 850/1000 holds, 849/1000 fails (owner's decision, 2026-12-23: 85% now, 90% once real tapped notes exist)
    hold = [phrase(matched=85, slots=100) for _ in range(10)]
    fail = [*hold[:9], phrase(matched=84, slots=100)]
    assert verdict(summary(hold), "tokens correct")
    assert not verdict(summary(fail), "tokens correct")
    assert ev.TOKEN_BAR == 0.85
    label = next(label for label, _ in bars(summary(hold)) if label.startswith("tokens correct"))
    assert label == "tokens correct: 850/1000 = 0.850 (>= 85%)"
    # passes 95/100 over true_passes rows holds, 94/100 fails
    assert verdict(summary([*[phrase() for _ in range(95)], *[phrase(passed=False) for _ in range(5)]]),
                   "phrases passing")
    assert not verdict(summary([*[phrase() for _ in range(94)], *[phrase(passed=False) for _ in range(6)]]),
                       "phrases passing")


def test_rows_whose_true_string_fails_are_left_out_of_the_pass_bar():
    rows = [*[phrase() for _ in range(95)], *[phrase(passed=False) for _ in range(5)],
            *[phrase(passed=False, true_passes=False) for _ in range(10)]]
    label, ok = next(b for b in bars(summary(rows)) if b[0].startswith("phrases passing"))
    assert ok
    assert "95/100" in label and "over all phrases 95/110" in label


def test_bars_are_exact_for_any_bar_value(monkeypatch):
    """The bars compare on the bar's exact ratio (0.875 is 7/8), so a bar that isn't a whole percent is not rounded."""
    monkeypatch.setattr(ev, "TOKEN_BAR", 0.875)
    hold = [phrase(matched=875, slots=1000)]
    assert verdict(summary(hold), "tokens correct")
    assert not verdict(summary([phrase(matched=874, slots=1000)]), "tokens correct")
    label = next(label for label, _ in bars(summary(hold)) if label.startswith("tokens correct"))
    assert label.endswith("(>= 87.5%)")
    monkeypatch.setattr(ev, "PASS_BAR", 0.955)
    assert verdict(summary([*[phrase() for _ in range(191)], *[phrase(passed=False) for _ in range(9)]]),
                   "phrases passing")
    assert not verdict(summary([*[phrase() for _ in range(190)], *[phrase(passed=False) for _ in range(10)]]),
                       "phrases passing")
    label = next(label for label, _ in bars(summary([phrase()])) if label.startswith("phrases passing"))
    assert "(>= 95.5%)" in label


def test_the_pass_bar_is_pass_bar_and_its_boundary_is_exact(monkeypatch):
    assert ev.PASS_BAR == 0.95
    assert verdict(summary([*[phrase() for _ in range(19)], phrase(passed=False)]), "phrases passing")  # 19/20
    assert not verdict(summary([*[phrase() for _ in range(37)], *[phrase(passed=False) for _ in range(2)]]),
                       "phrases passing")  # 37/39 = 0.9487
    label = next(label for label, _ in bars(summary([phrase()])) if label.startswith("phrases passing"))
    assert "(>= 95%)" in label
    monkeypatch.setattr(ev, "PASS_BAR", 0.5)
    assert verdict(summary([*[phrase() for _ in range(50)], *[phrase(passed=False) for _ in range(50)]]),
                   "phrases passing")


def test_unfinished_hymns_are_not_judged():
    result = bars(summary([phrase()], status="limit"))
    assert len(result) == 3
    assert all(not ok and "not judged" in label for label, ok in result)
    for status in ("error", "not started"):
        assert all(not ok and "not judged" in label for label, ok in bars(summary([], status=status)))


UNFINISHED = "unfinished: {} hymns (limit/error) — rerun the same command to resume; recorded calls replay"


def test_an_unfinished_run_says_so_and_gives_no_verdict():
    done = hymn([phrase() for _ in range(4)])
    rows = (done,
            HymnRow(seed=2, status="error", message="Claude Code timed out after 900 s", phrases=(),
                    pulse_ratio=None, step_ratio=None),
            HymnRow(seed=3, status="not started", message="an earlier hymn stopped", phrases=(),
                    pulse_ratio=None, step_ratio=None))
    lines = report_lines(Summary("node", "claude", rows, 3))
    assert UNFINISHED.format(2) in lines
    assert "seed 2: error: Claude Code timed out after 900 s" in lines
    assert any(line.startswith("seed 3: not started") for line in lines)
    assert not any(line.startswith(("PASS", "FAIL")) for line in lines)
    verdicts = [line for line in lines if line.startswith("verdict:")]
    assert verdicts == ["verdict: none: 2 hymns unfinished"]
    finished = report_lines(Summary("node", "claude", (done,), 3))
    assert not any(line.startswith("unfinished:") for line in finished)
    assert any(line.startswith("verdict: all bars hold") for line in finished)


def test_a_claude_verdict_off_the_held_out_is_marked_as_dev_or_check():
    lines = report_lines(summary([phrase()]))
    assert lines[-1] == "verdict: all bars hold (dev/check figures, not the gate)"
    assert report_lines(summary([phrase(parsed=False)]))[-1] == "verdict: a bar fails (dev/check figures, not the gate)"
    assert report_lines(summary([phrase()]), held_out=True)[-1] == "verdict: all bars hold"


def test_crashed_phrases_are_counted_apart_from_fallbacks():
    good = hymn([phrase(), phrase(tries=2), phrase(tries=3, parsed=False, passed=False)])
    crashed = HymnRow(seed=2, status="crash", message="OSError: disk", pulse_ratio=None, step_ratio=None,
                      phrases=tuple(phrase(tries=0, parsed=False, passed=False, matched=0, first_parsed=False)
                                    for _ in range(4)))
    lines = report_lines(Summary("node", "claude", (good, crashed), 0))
    assert "tries: 1 try 1, 2 tries 1, 3 tries 0, fallback 1, crashed 4 (of 7)" in lines


def test_reference_runs_are_labelled():
    assert all("reference, not the gate" in label for label, _ in bars(summary([phrase()], writer="baseline")))
    assert all("reference, not the gate" in label for label, _ in bars(summary([phrase()], inputs="true")))
    assert not any("reference" in label for label, _ in bars(summary([phrase()])))


def test_report_lines_name_the_figures():
    text = "\n".join(report_lines(summary([phrase(), phrase(tries=3, passed=False)])))
    for words in ("every output parses", "first-try parse", "tokens correct", "pass within 3 tries", "phrases passing",
                  "join", "motif", "node pulse: one section within 10%", "calls"):
        assert words in text


def true_answers(seed):
    string, _ = hymns.interpreter_hymn(seed)
    return {p.phrase_id: [p.notation] for p in string.phrases}


def test_evaluate_seed_scores_against_the_true_string(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "true", FakeWriter(true_answers(SEED)), 3, tmp_path)
    assert row.status == "done", row.message
    assert len(row.phrases) == hymns.PHRASES
    for p in row.phrases:
        assert (p.tries, p.parsed, p.first_parsed, p.passed) == (1, True, True, True)
        assert p.matched == p.slots > 0
    assert row.pulse_ratio is None and row.step_ratio is None
    base = evaluate_seed(SEED, "true", BaselineWriter(), 1, tmp_path)
    assert base.status == "done", base.message
    assert all(p.tries == 1 for p in base.phrases)


def test_node_inputs_report_ratios(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "node", BaselineWriter(), 1, tmp_path)
    assert row.pulse_ratio == pytest.approx(1.0) and row.step_ratio == pytest.approx(1.0)


class Raising:
    def __init__(self, error):
        self.error = error

    def write(self, request):
        raise self.error


def test_writer_error_marks_the_hymn_unfinished(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "true", Raising(LLMError("Claude usage limit reached")), 3, tmp_path)
    assert row.status == "limit" and "usage limit" in row.message and row.phrases == ()


@pytest.mark.parametrize("message, reason", [
    ("Claude Code exited with code 1: stderr 'boom'; stdout ''", "exited with code 1"),
    ("Claude Code timed out after 900 s", "timed out"),
    ("the answer is not valid JSON (Expecting value: line 1 column 1 (char 0)); text was 'x'", "not valid JSON"),
    ("Claude Code's output is not JSON: 'oops'", "not JSON"),
    ("Claude Code reported an error: Invalid API key · Please run /login", "/login"),
    ("Claude Code reported an error: API Error: 529 overloaded", "529"),
    ("Claude Code gave no structured_output: None", "structured_output"),
])
def test_a_call_failure_is_unfinished_not_a_judged_crash(monkeypatch, tmp_path, message, reason):
    """A failed call measured nothing about the interpreter: the hymn is `error`, not judged, and resumable."""
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "true", Raising(LLMError(message)), 3, tmp_path)
    assert row.status == "error" and reason in row.message and row.phrases == ()
    assert all(not ok and "not judged" in label for label, ok in bars(Summary("true", "claude", (row,), 1)))


def test_a_call_failure_reason_is_kept_short(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    long = "Claude Code exited with code 1: stderr '" + "x" * 900 + "'\nsecond line"
    row = evaluate_seed(SEED, "true", Raising(LLMError(long)), 3, tmp_path)
    assert row.status == "error" and row.message.startswith("Claude Code exited with code 1")
    assert len(row.message) <= 200 and "\n" not in row.message


def test_replay_miss_marks_the_hymn_unrecorded(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    assert evaluate_seed(SEED, "true", Raising(ReplayMiss("no recording")), 3, tmp_path).status == "unrecorded"


def test_any_other_error_is_a_crash_that_names_it(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "true", Raising(RuntimeError("the baseline phrase p2 is invalid: x")), 3, tmp_path)
    assert row.status == "crash" and "baseline phrase p2" in row.message and "RuntimeError" in row.message
    # its phrases are kept as failures, scored over the true string's tokens
    assert len(row.phrases) == hymns.PHRASES
    assert all(not p.parsed and not p.passed and p.true_passes and p.matched == 0 and p.slots > 0
               for p in row.phrases)

    def broken(seed, cache):
        raise OSError("disk")

    monkeypatch.setattr(hymns, "heard", broken)
    assert evaluate_seed(SEED, "true", BaselineWriter(), 1, tmp_path).status == "crash"


def test_a_crash_lowers_the_bars_and_does_not_stop_the_run(monkeypatch, tmp_path):
    def sometimes(seed, cache):
        if seed == SEED:
            raise OSError("disk")
        return true_heard(seed)

    monkeypatch.setattr(hymns, "heard", sometimes)
    summ = ev.evaluate([SEED, SEED + 1], "true", "baseline", 1, tmp_path, None)
    assert [h.status for h in summ.hymns] == ["crash", "done"]
    result = bars(summ)
    assert not any("not judged" in label for label, _ in result)
    assert result[0][0].startswith(f"every output parses: {hymns.PHRASES}/{2 * hymns.PHRASES}")
    assert not result[0][1]
    assert any("CRASH" in line and "disk" in line for line in report_lines(summ))


def test_a_hymn_with_no_step_in_any_section_is_scored_not_crashed(monkeypatch, tmp_path):
    """Fresh hymn 5732 crashed here: its step node gave no step in any section, and the evidence raised. The evidence
    now takes a rough step from the hymn's own moves, so the hymn is interpreted and scored."""
    def stepless(seed, cache):
        found = true_heard(seed)
        sections = tuple(s.model_copy(update={"step_cents": None, "confidence": 0.0}) for s in found.step.sections)
        return dataclasses.replace(found, step=StepSize(sections=sections))

    monkeypatch.setattr(hymns, "heard", stepless)
    row = evaluate_seed(SEED, "node", BaselineWriter(), 1, tmp_path)
    assert row.status == "done", row.message
    assert len(row.phrases) == hymns.PHRASES and all(p.parsed for p in row.phrases)
    assert sum(p.matched for p in row.phrases) > 0
    assert row.step_ratio is None  # no step found, scored as a miss


def test_one_crashed_hymn_among_good_ones_is_counted_by_its_phrases():
    good = [phrase() for _ in range(96)]
    crashed = HymnRow(seed=2, status="crash", message="OSError: disk", pulse_ratio=None, step_ratio=None,
                      phrases=tuple(phrase(parsed=False, passed=False, matched=0, first_parsed=False)
                                    for _ in range(4)))
    summ = Summary("node", "claude", (hymn(good), crashed), 0)
    parses, tokens, passing = bars(summ)
    assert "96/100" in parses[0] and not parses[1]
    assert "960/1000" in tokens[0]  # the crashed hymn's 40 slots are in the denominator
    assert "96/100" in passing[0]


def test_dump_holds_every_try(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    lines = []
    evaluate_seed(SEED, "true", FakeWriter(true_answers(SEED)), 3, tmp_path, dump=lines)
    assert len(lines) == hymns.PHRASES
    assert {"seed", "phrase_id", "true", "tries", "matched", "slots"} <= set(lines[0])
    assert lines[0]["tries"][0]["parsed"] is True
    json.dumps(lines, ensure_ascii=False)


def test_rerun_in_replay_makes_no_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    string, _ = hymns.interpreter_hymn(SEED)
    true = {p.phrase_id: p.notation for p in string.phrases}

    def fake(argv, input=None, **kw):
        phrase_id = re.search(r"Write phrase (p\d+)\.", input).group(1)
        out = {"structured_output": {"notation": true[phrase_id], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    def forbidden(*a, **kw):
        raise AssertionError("a call was made in replay")

    first = evaluate_seed(SEED, "true", ClaudeWriter(Recorder(tmp_path, mode="record", run=fake)), 3, tmp_path)
    again = evaluate_seed(SEED, "true", ClaudeWriter(Recorder(tmp_path, mode="replay", run=forbidden)), 3, tmp_path)
    assert first.status == "done", first.message
    assert first == again
    assert all(p.passed for p in first.phrases)


@pytest.mark.parametrize("argv", [
    ["--first-seed", "3999"],
    ["--first-seed", "4040", "--count", "20"],
    ["--first-seed", "4100"],
    ["--first-seed", "4000", "--held-out"],
    ["--first-seed", "4000", "--count", "0"],
    ["--first-seed", "5199"],
    ["--first-seed", "5290", "--count", "20"],
    ["--first-seed", "5300"],
    ["--first-seed", "5200", "--held-out"],
    ["--first-seed", "4049", "--count", "2"],
    ["--first-seed", "4149", "--count", "2", "--held-out"],
    ["--first-seed", "5599"],
    ["--first-seed", "5599", "--count", "2"],
    ["--first-seed", "5690", "--count", "20"],
    ["--first-seed", "5700"],
    ["--first-seed", "5600", "--held-out"],
    ["--first-seed", "5600", "--count", "12", "--held-out"],
    [],
])
def test_cli_refuses_seeds_outside_the_ranges(argv):
    assert main(argv) == 2


def stub_evaluate(monkeypatch):
    """Replaces the run itself: records the seeds the guard let through, builds and scores nothing."""
    asked = []

    def fake(seeds, inputs, writer_name, workers, cache, recorder, jobs=1, dump=None):
        asked.append(list(seeds))
        return Summary(inputs, writer_name, (), 0)

    monkeypatch.setattr(ev, "evaluate", fake)
    return asked


@pytest.mark.parametrize("argv, seeds", [
    (["--first-seed", "5600", "--count", "12"], range(5600, 5612)),
    (["--first-seed", "5688", "--count", "12"], range(5688, 5700)),
    (["--first-seed", "4100", "--count", "50", "--held-out"], range(4100, 4150)),
])
def test_cli_accepts_the_check_range_and_the_held_out_with_its_flag(argv, seeds, monkeypatch, tmp_path):
    """The check range 5600-5699 is accepted like a dev range; nothing is run on it here."""
    asked = stub_evaluate(monkeypatch)
    code = main([*argv, "--interpreter", "baseline", "--cache-dir", str(tmp_path)])
    assert code != 2 and asked == [list(seeds)]


@pytest.mark.parametrize("argv, marked", [
    (["--first-seed", "5600", "--count", "12"], True),
    (["--first-seed", "4000", "--count", "2"], True),
    (["--first-seed", "4100", "--count", "50", "--held-out"], False),
])
def test_cli_marks_a_claude_verdict_unless_held_out(argv, marked, monkeypatch, tmp_path, capsys):
    stub_evaluate(monkeypatch)
    main([*argv, "--interpreter", "claude", "--store", str(tmp_path), "--cache-dir", str(tmp_path)])
    verdict_line = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("verdict:"))
    assert ("(dev/check figures, not the gate)" in verdict_line) == marked


def test_cli_runs_the_baseline_on_the_second_dev_range(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    code = main(["--first-seed", "5298", "--count", "2", "--interpreter", "baseline", "--inputs", "true",
                 "--cache-dir", str(tmp_path), "--workers", "2"])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert re.search(r"tokens correct: \d+/\d+", out)


def test_cli_runs_the_baseline(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    dump = tmp_path / "dump.jsonl"
    code = main(["--first-seed", "4000", "--count", "2", "--interpreter", "baseline", "--inputs", "true",
                 "--cache-dir", str(tmp_path), "--dump", str(dump), "--workers", "2"])
    out = capsys.readouterr().out
    assert code in (0, 1)
    assert "every output parses" in out
    tokens = re.search(r"tokens correct: \d+/\d+ = ([\d.]+)", out)
    assert float(tokens.group(1)) >= 0.80  # a loose floor: the baseline scores 169/169 on these seeds with the test's true inputs
    assert len(dump.read_text().splitlines()) == 2 * hymns.PHRASES


def two_section_heard(seed):
    """The true values, but the pulse split in two: each section's unit is the true one, so the time-weighted
    median is exactly right while the node found an extra section."""
    from hymnstring.contracts.audio import PulseSection, PulseUnit
    real = true_heard(seed)
    one = real.pulse.sections[0]
    mid = (one.start_s + one.end_s) / 2
    split = PulseUnit(source=real.pulse.source, sections=(
        PulseSection(start_s=one.start_s, end_s=mid, half_note_s=one.half_note_s, confidence=1.0),
        PulseSection(start_s=mid, end_s=one.end_s, half_note_s=one.half_note_s * 1.05, confidence=1.0)))
    return real.__class__(real.track, real.notes, split, real.step, real.patterns_node, real.patterns_true)


def test_a_split_pulse_is_not_right_even_when_its_median_is(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: two_section_heard(seed))
    row = evaluate_seed(SEED, "node", BaselineWriter(), 1, tmp_path)
    assert abs(row.pulse_ratio - 1) <= 0.10  # the old verdict would have called it right
    assert row.pulse_sections == 2
    text = "\n".join(report_lines(Summary("node", "baseline", (row,), 0)))
    assert "node pulse: one section within 10% 0/1 = 0.000; extra sections 1" in text


def test_one_right_section_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    row = evaluate_seed(SEED, "node", BaselineWriter(), 1, tmp_path)
    assert row.pulse_sections == 1
    text = "\n".join(report_lines(Summary("node", "baseline", (row,), 0)))
    assert "node pulse: one section within 10% 1/1 = 1.000; extra sections 0" in text
