"""The interpreter's budget tools: the call cap, the estimate and the usage summary. No Claude call."""

import json
import os
import subprocess
from datetime import datetime, timezone

import pytest

from hymnstring.llm import LLMError
from hymnstring.llm import config as llm_config
from hymnstring.nodes.hazzat_interpreter import evaluate as ev
from hymnstring.nodes.hazzat_interpreter import hymns, usage
from hymnstring.nodes.hazzat_interpreter.evaluate import HymnRow, evaluate_seed, main
from hymnstring.nodes.hazzat_interpreter.loop import ClaudeWriter
from tests.interpreter_helpers import FakeWriter, true_heard

SCHEMA = {"type": "object"}


def ok_run(argv, input=None, **kw):
    out = {"structured_output": {"notation": "x", "reason": "r"}, "stop_reason": "end_turn", "usage": {},
           "total_cost_usd": 0.0}
    return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out), stderr="")


def test_capped_recorder_stops_before_the_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    runs = []

    def fake(argv, **kw):
        runs.append(argv)
        return ok_run(argv, **kw)

    rec = ev.CappedRecorder(tmp_path, 2, mode="record", run=fake)
    rec.ask_json("t", "sys", "one", SCHEMA)
    rec.ask_json("t", "sys", "two", SCHEMA)
    with pytest.raises(ev.CallCapReached):
        rec.ask_json("t", "sys", "three", SCHEMA)
    assert len(runs) == 2
    rec.ask_json("t", "sys", "one", SCHEMA)
    assert rec.calls == 2 and len(runs) == 2


def test_no_cap_counts_only(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    rec = ev.CappedRecorder(tmp_path, None, mode="record", run=ok_run)
    for u in "abc":
        rec.ask_json("t", "s", u, SCHEMA)
    assert rec.calls == 3


def test_record_mode_needs_a_cap(monkeypatch, capsys):
    monkeypatch.setenv("HYMNSTRING_LLM", "record")
    assert main(["--first-seed", "4000"]) == 2
    assert "--max-calls" in capsys.readouterr().err


def test_capped_hymn_is_not_judged(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))

    class Capped:
        def write(self, request):
            raise ev.CallCapReached("cap of 1 calls reached: no limit text")

    row = evaluate_seed(4000, "true", Capped(), 3, tmp_path)
    assert row.status == "capped"
    summ = ev.Summary("true", "claude", (row,), 1)
    assert all("not judged" in label and not ok for label, ok in ev.bars(summ))


def test_no_new_hymn_starts_after_the_cap(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    rec = ev.CappedRecorder(tmp_path, 1, mode="record", run=ok_run)
    summ = ev.evaluate([4000, 4001, 4002], "true", "claude", 1, tmp_path, rec, 1)
    statuses = [h.status for h in summ.hymns]
    assert statuses == ["capped", "capped", "capped"]  # the first hymn's second call is refused
    assert summ.calls == rec.calls == 1


def failing_run(stdout="", returncode=0, raises=None):
    def run(argv, input=None, **kw):
        if raises is not None:
            raise raises
        return subprocess.CompletedProcess(argv, returncode, stdout=stdout, stderr="boom")
    return run


@pytest.mark.parametrize("run, status, reason", [
    (failing_run(returncode=1), "error", "exited with code 1"),
    (failing_run(raises=subprocess.TimeoutExpired("claude", 900)), "error", "timed out"),
    (failing_run(stdout="not json"), "error", "not JSON"),
    (failing_run(stdout=json.dumps({"is_error": True, "result": "Invalid API key · Please run /login"}),
                 returncode=1), "error", "/login"),
    (failing_run(stdout=json.dumps({"is_error": True, "result": "Claude usage limit reached"}), returncode=1),
     "limit", "usage limit"),
])
def test_after_a_call_failure_or_a_limit_no_new_hymn_starts(monkeypatch, tmp_path, run, status, reason):
    """Each refused or failed call is counted once; the hymns after it are not started, so they send nothing."""
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    rec = ev.CappedRecorder(tmp_path, None, mode="record", run=run)
    summ = ev.evaluate([4000, 4001, 4002], "true", "claude", 1, tmp_path, rec, 1)
    assert [h.status for h in summ.hymns] == [status, "not started", "not started"]
    assert reason in summ.hymns[0].message
    assert summ.calls == rec.calls == 1
    assert all("not judged" in label and not ok for label, ok in ev.bars(summ))
    text = "\n".join(ev.report_lines(summ))
    assert "unfinished: 3 hymns (limit/error) — rerun the same command to resume; recorded calls replay" in text
    assert "verdict: none: 3 hymns unfinished" in text


def test_a_rerun_resumes_after_a_call_failure(monkeypatch, tmp_path):
    """The same command again replays every recorded answer free and asks only what failed or never started; the
    result equals a run that never failed."""
    from hymnstring.nodes.pulse_unit.evaluate import synthetic_text
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    seeds = [4000, 4001]
    true = {}  # the evidence's first line, which names the phrase and its text line -> the true notation
    for seed in seeds:
        string, settings = hymns.interpreter_hymn(seed)
        lines = synthetic_text(string, settings).lines
        for k, (line, phrase) in enumerate(zip(lines, string.phrases)):
            true[f"Phrase p{k + 1}, line {k + 1} of {len(lines)}: {line.text}"] = phrase.notation
    asked = []

    def answer(argv, input=None, **kw):
        asked.append(input.split("\n", 1)[0])
        out = {"structured_output": {"notation": true[asked[-1]], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    def fails_third(argv, input=None, **kw):
        if len(asked) == 2:
            asked.append("failed")
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="overloaded")
        return answer(argv, input, **kw)

    first = ev.evaluate(seeds, "true", "claude", 1, tmp_path,
                        ev.CappedRecorder(tmp_path / "store", None, mode="record", run=fails_third), 1)
    assert [h.status for h in first.hymns] == ["error", "not started"] and first.calls == 3
    asked.clear()
    again = ev.evaluate(seeds, "true", "claude", 1, tmp_path,
                        ev.CappedRecorder(tmp_path / "store", None, mode="record", run=answer), 1)
    assert [h.status for h in again.hymns] == ["done", "done"]
    assert again.calls == len(asked) == 2 * hymns.PHRASES - 2  # the two recorded answers replayed free
    clean = ev.evaluate(seeds, "true", "claude", 1, tmp_path,
                        ev.CappedRecorder(tmp_path / "clean", None, mode="record", run=answer), 1)
    assert again.hymns == clean.hymns


def test_estimate_makes_no_calls(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))

    def fail(self, request):
        raise AssertionError("a writer call in --estimate")

    monkeypatch.setattr(ev.ClaudeWriter, "write", fail)
    code = main(["--first-seed", "4000", "--count", "2", "--estimate", "--jobs", "1", "--cache-dir", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "projected calls" in out and "input tokens" in out
    assert "hymns: 2" in out and "phrases: 8" in out


def recording(store, name, usage_, cost=0.05, user="u" * 40, mtime=None):
    path = store / f"interpreter-{name}.json"
    path.write_text(json.dumps({"key": name, "request": {"user": user}, "response": {
        "text": "{}", "usage": usage_, "cost_estimate_usd": cost, "model": "m"}}), encoding="utf-8")
    if mtime is not None:
        os.utime(path, (mtime, mtime))
    return path


THINKING = {"input_tokens": 100, "cache_read_input_tokens": 2000, "output_tokens": 900,
            "output_tokens_details": {"thinking_tokens": 700}}


def test_usage_reads_thinking_tokens(tmp_path, capsys):
    recording(tmp_path, "a", THINKING)
    recording(tmp_path, "b", THINKING)
    (tmp_path / "other-x.json").write_text("{}")
    found = usage.read_usage(tmp_path)
    assert len(found) == 2
    assert found[0].input_tokens == 2100 and found[0].thinking_tokens == 700
    assert found[0].output_tokens == 900 and found[0].cost_usd == 0.05 and found[0].user_chars == 40
    text = "\n".join(usage.summary_lines(found))
    assert "700" in text and "2100" in text
    assert usage.main(["--store", str(tmp_path)]) == 0


def test_usage_flags_thinking_off(tmp_path, capsys):
    recording(tmp_path, "a", {"input_tokens": 5, "output_tokens": 9, "output_tokens_details": {"thinking_tokens": 0}})
    recording(tmp_path, "b", {"input_tokens": 5, "output_tokens": 9})
    assert usage.main(["--store", str(tmp_path)]) == 3
    assert "thinking is off" in capsys.readouterr().out


def test_usage_with_no_recordings(tmp_path):
    assert usage.main(["--store", str(tmp_path)]) == 2


def test_usage_since_filters_by_time(tmp_path):
    recording(tmp_path, "old", THINKING, mtime=1_000_000)
    recording(tmp_path, "new", THINKING, mtime=2_000_000)
    assert [u.name for u in usage.read_usage(tmp_path, since=1_500_000)] == ["interpreter-new"]
    since = datetime.fromtimestamp(1_500_000, timezone.utc).isoformat()
    assert usage.main(["--store", str(tmp_path), "--since", since]) == 0


def test_replay_with_a_cap_of_zero_runs_every_hymn(monkeypatch, tmp_path):
    import re
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    string, _ = hymns.interpreter_hymn(4000)
    true = {p.phrase_id: p.notation for p in string.phrases}

    def fake(argv, input=None, **kw):
        pid = re.search(r"Write phrase (p\d+)\.", input).group(1)
        out = {"structured_output": {"notation": true[pid], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    first = ev.evaluate([4000], "true", "claude", 1, tmp_path, ev.CappedRecorder(tmp_path, None, mode="record", run=fake), 1)
    assert [h.status for h in first.hymns] == ["done"]
    replay = ev.CappedRecorder(tmp_path, 0, mode="replay")
    again = ev.evaluate([4000], "true", "claude", 1, tmp_path, replay, 1)
    assert [h.status for h in again.hymns] == ["done"]
    assert again.calls == 0 and again.hymns == first.hymns


def test_a_live_call_at_cap_zero_is_refused_then_hymns_stop(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    rec = ev.CappedRecorder(tmp_path, 0, mode="record", run=ok_run)
    summ = ev.evaluate([4000, 4001], "true", "claude", 1, tmp_path, rec, 1)
    assert [h.status for h in summ.hymns] == ["capped", "capped"] and summ.calls == 0


def test_usage_mixed_thinking_is_reported(tmp_path, capsys):
    recording(tmp_path, "a", THINKING)
    recording(tmp_path, "b", {"input_tokens": 5, "output_tokens": 9})
    recording(tmp_path, "c", {"input_tokens": 5, "output_tokens": 9, "output_tokens_details": {"thinking_tokens": 0}})
    assert usage.main(["--store", str(tmp_path)]) == 0
    assert "thinking is off in 2 of 3 calls" in capsys.readouterr().out
