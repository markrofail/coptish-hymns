"""Slice B's evaluation: bars, labels, statuses, per-seed scoring, resume and the command line. No real audio
nodes, no Claude."""

import dataclasses
import json
import re
import subprocess

import pytest

from hymnstring.harness import ContractError, Node
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.llm import config as llm_config
from hymnstring.nodes import step_size
from hymnstring.nodes.hazzat_interpreter.evaluate import CallCapReached
from hymnstring.nodes.note_onsets import config as onset_config
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter
from hymnstring.slice_b import evaluate as ev
from hymnstring.slice_b.evaluate import (
    HymnRow,
    PhraseRow,
    Summary,
    bars,
    evaluate,
    evaluate_seed,
    main,
    report_lines,
)

from tests.interpreter_helpers import FakeWriter
from tests.slice_b_helpers import short_hymn, stub_audio_nodes

REFERENCE = " (reference, not the gate)"
DEV_NOTE = " (dev figures, not the gate)"


def phrase(**kw) -> PhraseRow:
    base = dict(seed=7000, phrase_id="p1", tries=1, parsed=True, passed=True, matched=10, slots=10,
                true_by_type={"note": 10}, matched_by_type={"note": 10}, join_right=True)
    return PhraseRow(**{**base, **kw})


def hymn(rows, status="done", page_ok=True, seed=7000, message="") -> HymnRow:
    return HymnRow(seed=seed, status=status, message=message, phrases=tuple(rows), page_ok=page_ok,
                   start_median_s=None, start_within_250=None, pulse_ratios=(1.0, 1.0), step_ratios=(1.0, 1.0),
                   pulse_sections=2, report_failed=0)


def summary(hymns, times="synth", inputs="node", writer="claude", held_out=True) -> Summary:
    return Summary(times=times, inputs=inputs, writer=writer, held_out=held_out, hymns=tuple(hymns), calls=0)


def bar(summ, start):
    return next(b for b in bars(summ) if b[0].startswith(start))


def verdict_line(summ):
    return next(line for line in report_lines(summ) if line.startswith("verdict:"))


def short(monkeypatch):
    """Every seed's hymn is the short hymn, with the slow audio nodes stubbed. Returns the string and the stub
    call counts."""
    string, settings = short_hymn()
    monkeypatch.setattr(ev, "slice_b_hymn", lambda seed: (string, settings))
    return string, stub_audio_nodes(monkeypatch, string, settings)


def true_writer(string) -> FakeWriter:
    return FakeWriter({p.phrase_id: [p.notation] for p in string.phrases})


def test_bars_hold_and_fail():
    assert ev.TOKEN_BAR == 0.85
    hold = [phrase(matched=85, slots=100) for _ in range(10)]
    results = bars(summary([hymn(hold)]))
    assert [ok for _, ok in results] == [True, True, True]
    assert [label for label, _ in results] == [
        "every output parses: 10/10 phrases",
        "every syllable once, in order, under its string: 1/1 hymns",
        "tokens correct: 850/1000 = 0.850 (>= 85%)",
    ]
    fail = [*hold[:9], phrase(matched=84, slots=100)]
    assert bar(summary([hymn(fail)]), "tokens correct") == ("tokens correct: 849/1000 = 0.849 (>= 85%)", False)
    # 1699/2000 = 0.8495 must not print as 0.850 beside FAIL: the figure is cut, not rounded
    assert ev._truncated(1699, 2000) == 0.849
    assert ev._truncated(850, 1000) == 0.85 and ev._truncated(0, 0) == 0.0
    label, ok = bar(summary([hymn([phrase(matched=84, slots=100)] * 1 + [phrase(matched=85, slots=100)] * 19)]), "tokens correct")
    assert (label, ok) == ("tokens correct: 1699/2000 = 0.849 (>= 85%)", False)

    unparsed = summary([hymn([*hold[:9], phrase(matched=85, slots=100, parsed=False)])])
    assert bar(unparsed, "every output parses") == ("every output parses: 9/10 phrases", False)
    assert bar(unparsed, "tokens correct")[1]

    pages = summary([hymn(hold), hymn(hold, page_ok=False, seed=7001)])
    assert bar(pages, "every syllable") == ("every syllable once, in order, under its string: 1/2 hymns", False)
    assert bar(pages, "every output parses")[1] and bar(pages, "tokens correct")[1]
    assert verdict_line(pages) == "verdict: a bar fails"
    assert verdict_line(summary([hymn(hold)])) == "verdict: all bars hold"


def test_unfinished_hymns_are_not_judged():
    summ = summary([hymn([phrase()]), hymn([], status="limit", seed=7001, message="Claude usage limit reached")])
    results = bars(summ)
    assert len(results) == 3
    assert all(not ok and "not judged: 1 hymns unfinished" in label for label, ok in results)
    lines = report_lines(summ)
    assert verdict_line(summ).startswith("verdict: none: 1 hymns unfinished")
    assert not any(line.startswith(("PASS", "FAIL")) for line in lines)
    assert "seed 7001: limit: Claude usage limit reached" in lines
    for status in ("error", "not started", "capped", "unrecorded"):
        assert all(not ok and "not judged" in label for label, ok in bars(summary([hymn([], status=status)])))
    # a crash is judged, not unfinished
    crashed = summary([hymn([phrase()]), hymn([phrase(parsed=False, passed=False, matched=0)], status="crash",
                                              page_ok=False, seed=7001, message="OSError: disk")])
    assert not any("not judged" in label for label, _ in bars(crashed))


def test_reference_runs_are_labelled():
    rows = [hymn([phrase()])]
    for kw in (dict(writer="baseline"), dict(times="aligner"), dict(times="aligner-like"), dict(inputs="true"),
               dict(writer="baseline", held_out=False)):
        summ = summary(rows, **kw)
        assert all(label.endswith(REFERENCE) for label, _ in bars(summ)), kw
        assert verdict_line(summ).endswith(REFERENCE), kw
        unfinished = summary([*rows, hymn([], status="limit", seed=7001)], **kw)
        assert all(label.endswith(REFERENCE) for label, _ in bars(unfinished)), kw

    dev = summary(rows, held_out=False)
    assert not any("not the gate" in label for label, _ in bars(dev))
    assert verdict_line(dev) == "verdict: all bars hold" + DEV_NOTE
    failing_dev = summary([hymn([phrase(parsed=False)])], held_out=False)
    assert verdict_line(failing_dev) == "verdict: a bar fails" + DEV_NOTE

    gate = summary(rows)
    assert not any("not the gate" in line or "reference" in line for line in report_lines(gate))
    assert verdict_line(gate) == "verdict: all bars hold"


def test_report_header_names_the_onset_seed_sets():
    def header(seed, held_out):
        return report_lines(summary([hymn([phrase(seed=seed)], seed=seed)], held_out=held_out))[0]
    assert header(7000, False).endswith("seeds: dev")
    assert header(7500, True).endswith("seeds: held-out")
    assert header(8000, False).endswith("seeds: onset dev")
    assert header(8150, False).endswith("seeds: onset held-out")


def test_report_lines_name_the_figures():
    rows = [hymn([phrase(), phrase(tries=2, matched=9, join_right=False), phrase(tries=3, parsed=False,
                                                                                passed=False, join_right=None)]),
            hymn([phrase(matched=1)], seed=7001),
            hymn([phrase(parsed=False, passed=False, matched=0, tries=0, join_right=None)], status="crash",
                 page_ok=False, seed=7002, message="ContractError: step_size: boom")]
    text = "\n".join(report_lines(summary(rows)))
    assert "seed 7000: done, tokens 29/30, passed 2/3, tries [1, 2, 3], page ok" in text
    assert "seed 7002: CRASH: ContractError: step_size: boom" in text
    assert "tries: 1 try 2, 2 tries 1, 3 tries 0, fallback 1, crashed 1 (of 5)" in text
    assert "tokens by type (matched/true): note " in text
    assert "joins right: 2/3" in text
    assert "hymns under 85% tokens: 2 of 3 (seeds 7001, 7002)" in text
    for words in ("node pulse: within 10% in 4/4 true sections", "sections found per hymn: 1: 0, 2: 2, 3+: 0",
                  "node step: within 10% in 4/4 true sections", "final round trip failed: 0/4 phrases",
                  "live calls made: 0"):
        assert words in text
    assert "starts" not in text  # synthesiser times: no start error

    timed = dataclasses.replace(hymn([phrase()]), start_median_s=0.05, start_within_250=0.97)
    lines = report_lines(summary([timed], times="aligner-like", writer="baseline"))
    assert any(line.startswith("seed 7000: done") and "starts: median 50 ms, within 250 ms 0.970" in line
               for line in lines)


def test_evaluate_seed_scores_the_chain(monkeypatch, tmp_path):
    string, _ = short(monkeypatch)
    row = evaluate_seed(7000, "synth", "node", true_writer(string), "fake", 3, tmp_path)
    assert row.status == "done", row.message
    assert [p.phrase_id for p in row.phrases] == ["p1", "p2"]
    for p in row.phrases:
        assert (p.seed, p.tries, p.parsed, p.passed) == (7000, 1, True, True)
        assert p.matched == p.slots > 0
    assert row.page_ok is True
    assert row.report_failed == 0
    assert row.pulse_ratios == pytest.approx((1.0,)) and row.step_ratios == pytest.approx((1.0,))
    assert row.pulse_sections == 1
    assert row.start_median_s is None and row.start_within_250 is None
    assert (tmp_path / "7000" / "synth-node" / "fake" / "page.html").is_file()

    base = evaluate_seed(7000, "synth", "node", BaselineWriter(), "baseline", 1, tmp_path)
    assert base.status == "done", base.message
    assert all(p.tries == 1 for p in base.phrases)
    assert (tmp_path / "7000" / "synth-node" / "baseline" / "page.html").is_file()


def test_aligner_like_times_carry_the_start_error(monkeypatch, tmp_path):
    short(monkeypatch)
    row = evaluate_seed(7000, "aligner-like", "node", BaselineWriter(), "baseline", 1, tmp_path)
    assert row.status == "done", row.message
    assert row.start_median_s is not None and row.start_median_s >= 0
    assert 0 <= row.start_within_250 <= 1


class LimitRecorder:
    """A recorder whose every call hits the usage limit. It makes no live call, so `calls` stays 0."""

    calls = 0

    def __init__(self):
        self.asked = 0

    def ask_json(self, *args, **kwargs):
        self.asked += 1
        raise LLMError("Claude usage limit reached")


def test_writer_limit_leaves_the_hymn_unfinished_and_stops_new_hymns(monkeypatch, tmp_path):
    short(monkeypatch)
    stub = LimitRecorder()
    summ = evaluate([7000, 7001, 7002], "synth", "node", "claude", 1, tmp_path, stub)
    assert [h.status for h in summ.hymns] == ["limit", "not started", "not started"]
    assert stub.asked == 1  # no new hymn sent a call after the limit
    assert summ.hymns[0].phrases == ()
    assert summ.calls == 0
    assert all(not ok and "not judged: 3 hymns unfinished" in label for label, ok in bars(summ))
    lines = report_lines(summ)
    assert any(line.startswith("unfinished: 3 hymns") and "rerun the same command" in line for line in lines)
    assert verdict_line(summ).startswith("verdict: none: 3 hymns unfinished")


def test_a_failed_call_is_an_error_and_a_replay_miss_is_unrecorded(monkeypatch, tmp_path):
    short(monkeypatch)

    class Raising:
        def __init__(self, error):
            self.error = error

        def write(self, request):
            raise self.error

    long = "Claude Code exited with code 1: stderr '" + "x" * 900 + "'\nsecond line"
    row = evaluate_seed(7000, "synth", "node", Raising(LLMError(long)), "claude", 3, tmp_path)
    assert row.status == "error" and row.phrases == () and len(row.message) <= 200 and "\n" not in row.message
    assert evaluate_seed(7000, "synth", "node", Raising(ReplayMiss("no recording")), "claude", 3,
                         tmp_path).status == "unrecorded"
    assert evaluate_seed(7000, "synth", "node", Raising(CallCapReached("cap")), "claude", 3,
                         tmp_path).status == "capped"


def test_node_failure_is_a_crash_naming_the_node(monkeypatch, tmp_path):
    short(monkeypatch)
    old = step_size.NODE

    def boom(given):
        raise ContractError("step_size: boom")

    monkeypatch.setattr(step_size, "NODE", Node(old.name, old.input, old.output, boom))
    summ = evaluate([7000], "synth", "node", "baseline", 1, tmp_path, None)
    row = summ.hymns[0]
    assert row.status == "crash"
    assert row.message.startswith("ContractError: ") and "step_size" in row.message
    assert len(row.phrases) == 2
    assert all(p.matched == 0 and p.slots > 0 and not p.parsed and not p.passed for p in row.phrases)
    assert row.page_ok is False
    slots = sum(p.slots for p in row.phrases)
    results = bars(summ)
    assert not any("not judged" in label for label, _ in results)
    assert bar(summ, "tokens correct")[0].startswith(f"tokens correct: 0/{slots} = 0.000")
    assert bar(summ, "every output parses")[0].startswith("every output parses: 0/2 phrases")
    assert bar(summ, "every syllable")[0].startswith("every syllable once, in order, under its string: 0/1 hymns")
    assert not any(ok for _, ok in results)
    assert any(line.startswith("seed 7000: CRASH: ContractError: step_size: boom") for line in report_lines(summ))


def test_a_crash_does_not_stop_the_run(monkeypatch, tmp_path):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)

    def sometimes(seed):
        if seed == 7000:
            raise OSError("disk")
        return string, settings

    monkeypatch.setattr(ev, "slice_b_hymn", sometimes)
    summ = evaluate([7000, 7001], "synth", "node", "baseline", 1, tmp_path, None)
    assert [h.status for h in summ.hymns] == ["crash", "done"]
    assert summ.hymns[0].message == "OSError: disk" and summ.hymns[0].page_ok is False


def test_rerun_in_replay_makes_no_calls(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    string, _ = short(monkeypatch)
    true = {p.phrase_id: p.notation for p in string.phrases}
    made = []

    def fake(argv, input=None, **kw):
        made.append(1)
        phrase_id = re.search(r"Write phrase (p\d+)\.", input).group(1)
        out = {"structured_output": {"notation": true[phrase_id], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    def forbidden(*a, **kw):
        raise AssertionError("a call was made in replay")

    store, root = tmp_path / "store", tmp_path / "root"
    first = evaluate_seed(7000, "synth", "node", ClaudeWriter(Recorder(store, mode="record", run=fake)), "claude", 3,
                          root)
    again = evaluate_seed(7000, "synth", "node", ClaudeWriter(Recorder(store, mode="replay", run=forbidden)),
                          "claude", 3, root)
    assert first.status == "done", first.message
    assert len(made) == 2
    assert first == again
    assert all(p.passed and p.matched == p.slots for p in first.phrases)


@pytest.mark.parametrize("argv", [
    ["--first-seed", "6999"],
    ["--first-seed", "7090", "--count", "20"],
    ["--first-seed", "7100"],
    ["--first-seed", "7500"],
    ["--first-seed", "7000", "--held-out"],
    ["--first-seed", "7500", "--count", "10", "--held-out"],
    ["--first-seed", "7501", "--count", "20", "--held-out"],
    ["--first-seed", "7000", "--count", "0"],
    ["--first-seed", "8000", "--count", "5"],
    ["--first-seed", "8000", "--count", "5", "--interpreter", "claude", "--estimate"],
    ["--first-seed", "8090", "--count", "20", "--interpreter", "baseline"],
    ["--first-seed", "8100", "--interpreter", "baseline"],
    ["--first-seed", "8000", "--interpreter", "baseline", "--onset-held-out"],
    ["--first-seed", "8100", "--interpreter", "baseline", "--onset-held-out", "--held-out"],
    ["--first-seed", "8200", "--interpreter", "baseline"],
    ["--first-seed", "8195", "--count", "10", "--interpreter", "baseline", "--onset-held-out"],
])
def test_cli_refuses_seeds_outside_the_ranges(monkeypatch, capsys, argv):
    def never(*a, **kw):
        raise AssertionError("a refused run must not start")

    monkeypatch.setattr(ev, "evaluate", never)
    monkeypatch.setattr(ev, "prepare", never)
    assert main(argv) == 2
    assert capsys.readouterr().err.strip()


def test_cli_runs_the_baseline_on_the_onset_ranges(monkeypatch, capsys):
    seen = []

    def fake(seeds, *a, **kw):
        seen.append(list(seeds))
        return Summary(times="synth", inputs="node", writer="baseline", held_out=False, hymns=(), calls=0)

    monkeypatch.setattr(ev, "evaluate", fake)
    main(["--first-seed", "8000", "--count", "2", "--interpreter", "baseline"])
    main(["--first-seed", "8100", "--count", "2", "--interpreter", "baseline", "--onset-held-out"])
    assert seen == [[8000, 8001], [8100, 8101]]


ONSET_RUN = ["--first-seed", "8000", "--count", "1", "--interpreter", "baseline"]


def _never(*a, **kw):
    raise AssertionError("a refused run must not start")


def _empty(*a, **kw):
    return Summary(times="synth", inputs="node", writer="baseline", held_out=False, hymns=(), calls=0)


def test_onset_hint_radius_needs_an_out_root(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", onset_config.HINT_RADIUS_S)
    monkeypatch.setattr(ev, "evaluate", _never)
    monkeypatch.setattr(ev, "prepare", _never)
    assert main([*ONSET_RUN, "--onset-hint-radius", "0"]) == 2
    assert "--out-root" in capsys.readouterr().err
    # nor the default root named outright: it holds the rule's own runs
    monkeypatch.setattr(ev, "default_root", lambda: tmp_path / "default")
    assert main([*ONSET_RUN, "--onset-hint-radius", "0", "--out-root", str(tmp_path / "default")]) == 2
    assert "--out-root" in capsys.readouterr().err
    assert not (tmp_path / "default").exists()
    for bad in ("-0.1", "inf", "nan"):
        assert main([*ONSET_RUN, "--onset-hint-radius", bad, "--out-root", str(tmp_path / "other")]) == 2
        assert "at least 0" in capsys.readouterr().err
    assert not (tmp_path / "other").exists()


def test_onset_hint_radius_reaches_the_node_and_the_workers(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", onset_config.HINT_RADIUS_S)
    seen = []

    def fake(*a, hint_radius=None, **kw):
        seen.append((onset_config.HINT_RADIUS_S, hint_radius))
        return _empty()

    monkeypatch.setattr(ev, "evaluate", fake)
    main([*ONSET_RUN, "--onset-hint-radius", "0", "--out-root", str(tmp_path)])
    capsys.readouterr()
    assert seen == [(0.0, 0.0)]
    assert (tmp_path / "onset-hint.txt").read_text(encoding="utf-8").strip() == "0.0"

    heard = []
    monkeypatch.setattr(ev, "hear", lambda *a, **kw: heard.append(onset_config.HINT_RADIUS_S))
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", 0.25)
    ev._prepare_one(8000, "synth", "node", str(tmp_path), False, 0.0)
    assert heard == [0.0]
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", 0.25)
    ev.prepare([8000], "synth", "node", tmp_path, 1, hint_radius=0.0)
    assert heard == [0.0, 0.0]
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", 0.25)
    ev._prepare_one(8000, "synth", "node", str(tmp_path), False, None)  # None leaves the setting alone
    assert heard == [0.0, 0.0, 0.25]

    passed = []
    monkeypatch.setattr(ev, "prepare", lambda *a, **kw: passed.append(kw.get("hint_radius")))
    monkeypatch.setattr(ev, "evaluate_seed", lambda seed, *a, **kw: hymn([phrase()], seed=seed))
    evaluate([8000], "synth", "node", "baseline", 1, tmp_path, None, hint_radius=0.0)  # the real one
    assert passed == [0.0]


def test_an_out_root_made_with_another_hint_radius_is_refused(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(onset_config, "HINT_RADIUS_S", onset_config.HINT_RADIUS_S)
    (tmp_path / "onset-hint.txt").write_text("0.25\n", encoding="utf-8")
    monkeypatch.setattr(ev, "evaluate", _never)
    monkeypatch.setattr(ev, "prepare", _never)
    assert main([*ONSET_RUN, "--onset-hint-radius", "0", "--out-root", str(tmp_path)]) == 2
    assert "this out-root was made with --onset-hint-radius 0.25" in capsys.readouterr().err
    # without the flag, the run would reuse that root's stage files under the default setting
    assert main([*ONSET_RUN, "--out-root", str(tmp_path)]) == 2
    assert "this out-root was made with --onset-hint-radius 0.25" in capsys.readouterr().err
    assert (tmp_path / "onset-hint.txt").read_text(encoding="utf-8") == "0.25\n"
    monkeypatch.setattr(ev, "evaluate", _empty)  # the same radius again is a resume
    main([*ONSET_RUN, "--onset-hint-radius", "0.25", "--out-root", str(tmp_path)])
    assert onset_config.HINT_RADIUS_S == 0.25
    capsys.readouterr()


def test_cli_bad_arguments_exit_2(capsys):
    assert main([]) == 2
    assert main(["--first-seed", "7000", "--times", "nope"]) == 2


def test_dump_has_one_line_per_phrase(monkeypatch, tmp_path, capsys):
    string, _ = short(monkeypatch)
    dump = tmp_path / "dump.jsonl"
    code = main(["--first-seed", "7000", "--count", "3", "--interpreter", "baseline", "--workers", "3",
                 "--out-root", str(tmp_path / "root"), "--dump", str(dump)])
    printed = capsys.readouterr().out
    assert code == (0 if "verdict: all bars hold" in printed else 1), printed
    assert "(reference, not the gate)" in printed
    lines = [json.loads(line) for line in dump.read_text(encoding="utf-8").splitlines()]
    assert [(d["seed"], d["phrase_id"]) for d in lines] == [(s, p) for s in (7000, 7001, 7002) for p in ("p1", "p2")]
    assert {"seed", "phrase_id", "true", "final", "tries", "matched", "slots"} <= set(lines[0])
    assert lines[0]["true"] == string.phrases[0].notation
    assert len(lines[0]["tries"]) == 1 and lines[0]["tries"][0]["parsed"] is True
    assert (tmp_path / "root" / "7002" / "synth-node" / "baseline" / "page.html").is_file()


def test_cli_exit_code_follows_the_bars(monkeypatch, tmp_path, capsys):
    short(monkeypatch)
    rows = {True: summary([hymn([phrase()])], writer="baseline"),
            False: summary([hymn([phrase(parsed=False)])], writer="baseline")}
    for holds, summ in rows.items():
        monkeypatch.setattr(ev, "evaluate", lambda *a, summ=summ, **kw: summ)
        assert main(["--first-seed", "7000", "--interpreter", "baseline", "--out-root", str(tmp_path)]) == \
            (0 if holds else 1)
    capsys.readouterr()


def test_fresh_reruns_the_audio_stages(monkeypatch, tmp_path, capsys):
    _, calls = short(monkeypatch)
    argv = ["--first-seed", "7000", "--interpreter", "baseline", "--out-root", str(tmp_path)]
    main(argv)
    assert calls["pitch_contour"] == 1
    main(argv)
    assert calls["pitch_contour"] == 1  # the stage files are reused
    main([*argv, "--fresh"])
    assert calls["pitch_contour"] == 2
    capsys.readouterr()
