import json
import re
import subprocess

import pytest

from hymnstring.contracts import HymnText
from hymnstring.harness import ContractError, Node
from hymnstring.llm import LLMError, ReplayMiss
from hymnstring.llm import config as llm_config
from hymnstring.nodes import step_size
from hymnstring.nodes.hazzat_interpreter.evaluate import CallCapReached, CappedRecorder
from hymnstring.nodes.hazzat_interpreter.loop import ClaudeWriter
from hymnstring.pronounce.agent import _request, words_of
from hymnstring.slice_c import command
from hymnstring.slice_c.stages import StageFailed

from tests.slice_c_helpers import Case, cli, make_case, read_json, recorded_store, stage_files

RUN_KEYS = {"started", "finished", "interpreter", "status", "message", "live_calls", "max_calls", "recording"}
RESUME = "rerun the same command to resume: recorded answers replay free and stage files are reused"


@pytest.fixture
def case(monkeypatch, tmp_path) -> Case:
    return make_case(monkeypatch, tmp_path)


def distinct_requests(case: Case) -> int:
    return len({_request(word) for word in words_of(case.prepared)})


def runs(out) -> list[dict]:
    path = out / "runs.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.is_file() else []


def never(*args, **kwargs):
    raise AssertionError("this must not be called")


def fake_claude(case: Case, asked: list[str], fail=lambda phrase_id: None):
    """A `claude -p` stand-in that answers the true notation of the phrase named in "Write phrase pN.", after
    `fail(phrase_id)` has had the chance to raise."""
    true = {p.phrase_id: p.notation for p in case.string.phrases}

    def fake(argv, input=None, **kw):
        phrase_id = re.search(r"Write phrase (p\d+)\.", input).group(1)
        asked.append(phrase_id)
        fail(phrase_id)
        out = {"structured_output": {"notation": true[phrase_id], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    return fake


def record_with(monkeypatch, run, caps: list | None = None) -> None:
    """The interpreter's recorder records through `run`, in the store the command gives it; each cap is kept."""
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")

    def make(store, cap):
        if caps is not None:
            caps.append(cap)
        return CappedRecorder(store, cap, mode="record", run=run)

    monkeypatch.setattr(command, "make_recorder", make)


def test_record_mode_needs_a_cap(case, monkeypatch, capsys):
    monkeypatch.setattr(command, "recording", lambda: True)
    monkeypatch.setattr(command, "make_recorder", never)
    code = command.main(cli(case))
    err = capsys.readouterr().err
    assert code == 2, err
    assert "--max-calls" in err and "Traceback" not in err
    assert all(n == 0 for n in case.calls.values())
    assert not (case.out / "pronunciation.in.json").exists()
    assert runs(case.out) == []

    empty = case.out.parent / "empty-store"
    code = command.main(cli(case, "--store", str(empty), "--interpreter", "baseline"))
    err = capsys.readouterr().err
    assert code == 2, err
    assert "--max-calls" in err
    assert all(n == 0 for n in case.calls.values())

    # the baseline with every pronunciation recorded can make no call, so it needs no cap
    code = command.main(cli(case, "--interpreter", "baseline"))
    assert code == 0, capsys.readouterr()
    assert [r["recording"] for r in runs(case.out)] == [True]


def test_pronunciation_calls_are_counted_from_the_store(case, tmp_path):
    distinct = distinct_requests(case)
    assert distinct > 0
    empty = tmp_path / "empty-store"
    assert command.pronunciation_calls_needed(case.prepared, empty) == distinct
    store = recorded_store(tmp_path / "again", case.prepared)
    assert command.pronunciation_calls_needed(case.prepared, store) == 0
    sorted(store.glob("pronunciation-*.json"))[0].unlink()
    assert command.pronunciation_calls_needed(case.prepared, store) == 1
    # the node refuses a text that isn't Greco-Bohairic before any call (text prep refuses one first, in the chain)
    old = case.prepared.model_copy(update={"tradition": "old_bohairic"})
    assert command.pronunciation_calls_needed(old, empty) == 0


def test_pronunciation_needing_more_calls_than_the_cap_is_refused_before_any_call(case, monkeypatch, capsys):
    empty = case.out.parent / "empty-store"
    monkeypatch.setattr(command, "recording", lambda: True)
    monkeypatch.setattr(command, "make_recorder", never)
    code = command.main(cli(case, "--store", str(empty), "--max-calls", "1"))
    err = capsys.readouterr().err
    needed = distinct_requests(case)
    assert code == 2, err
    assert f"{needed} live calls" in err and "--max-calls 1" in err
    assert not (case.out / "pronunciation.in.json").exists()
    assert not (case.out / "pronunciation.out.json").exists()
    assert not empty.exists() or not any(empty.iterdir())
    assert all(n == 0 for n in case.calls.values())
    assert runs(case.out) == []


def test_unrecorded_pronunciation_is_unfinished_in_replay(case, monkeypatch, capsys):
    empty = case.out.parent / "empty-store"
    monkeypatch.setattr(command, "make_recorder", never)
    code = command.main(cli(case, "--store", str(empty)))
    printed = capsys.readouterr().out
    needed = distinct_requests(case)
    assert code == 3, printed
    assert f"unfinished: unrecorded: pronunciation: {needed} words have no recording" in printed
    assert "HYMNSTRING_LLM=record" in printed and "--max-calls" in printed
    assert RESUME not in printed
    assert ("to record the missing answers, run the same command with HYMNSTRING_LLM=record and --max-calls N "
            "(see --estimate); this folder's runs have made 0 live calls") in printed
    summary = read_json(case.out / "claude" / "summary.json")
    assert summary["status"] == "unrecorded" and summary["live_calls"] == 0 and "page" not in summary
    assert not (case.out / "pronunciation.in.json").exists()
    assert all(n == 0 for n in case.calls.values())
    [run] = runs(case.out)
    assert set(run) == RUN_KEYS
    assert run["status"] == "unrecorded" and run["recording"] is False and run["max_calls"] is None
    assert run["interpreter"] == "claude" and run["live_calls"] == 0


def test_usage_limit_leaves_the_run_unfinished_and_a_rerun_resumes(case, monkeypatch, capsys):
    monkeypatch.setattr(command, "recording", lambda: True)
    asked, caps = [], []

    def limit(phrase_id):
        if phrase_id == "p2":
            raise LLMError("Claude usage limit reached")

    record_with(monkeypatch, fake_claude(case, asked, limit), caps)
    code = command.main(cli(case, "--max-calls", "6"))
    printed = capsys.readouterr().out
    assert code == 3, printed
    assert asked == ["p1", "p2"] and caps == [6]
    assert "unfinished: limit: " in printed and "usage limit" in printed
    assert f"{RESUME}; this folder's runs have made 2 live calls, so pass --max-calls with what is left" in printed
    assert "page:" not in printed
    assert not (case.out / "claude" / "page.html").exists()
    summary = read_json(case.out / "claude" / "summary.json")
    assert summary["status"] == "limit" and summary["live_calls"] == 2 and summary["folder_calls"] == 2
    assert "page" not in summary
    [first] = runs(case.out)
    assert set(first) == RUN_KEYS
    assert first["status"] == "limit" and first["live_calls"] == 2 and first["max_calls"] == 6
    assert first["recording"] is True and first["interpreter"] == "claude" and "usage limit" in first["message"]
    assert first["started"] <= first["finished"]

    asked.clear()
    record_with(monkeypatch, fake_claude(case, asked), caps)
    code = command.main(cli(case, "--max-calls", "4"))
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert asked == ["p2"] and caps == [6, 4]
    first_again, second = runs(case.out)
    assert first_again == first
    assert second["status"] == "done" and second["live_calls"] == 1 and second["max_calls"] == 4
    assert command.folder_live_calls(case.out) == first["live_calls"] + second["live_calls"] == 3
    assert "live calls: this run 1; all runs of this folder 3" in printed
    assert (case.out / "claude" / "page.html").is_file()
    assert case.calls == {"pitch_contour": 1, "lyric_aligner": 1, "note_onsets": 1, "pulse_unit": 1, "step_size": 1}
    summary = read_json(case.out / "claude" / "summary.json")
    assert summary["status"] == "done" and summary["live_calls"] == 1 and summary["folder_calls"] == 3


def test_capped_run_is_unfinished(case, monkeypatch, capsys):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    monkeypatch.setattr(command, "make_recorder", lambda store, cap: CappedRecorder(store, 0, mode="record", run=never))
    code = command.main(cli(case))
    printed = capsys.readouterr().out
    assert code == 3, printed
    assert "unfinished: capped: " in printed
    assert read_json(case.out / "claude" / "summary.json")["status"] == "capped"
    [run] = runs(case.out)
    assert run["status"] == "capped" and run["live_calls"] == 0


def test_a_failed_call_is_an_error_and_a_node_crash_names_the_node(case, monkeypatch, capsys):
    asked = []

    def broken(phrase_id):
        raise LLMError("Claude Code exited with code 1")

    record_with(monkeypatch, fake_claude(case, asked, broken))
    code = command.main(cli(case))
    printed = capsys.readouterr().out
    assert code == 3, printed
    assert "unfinished: error: Claude Code exited with code 1" in printed
    assert read_json(case.out / "claude" / "summary.json")["status"] == "error"
    assert [r["status"] for r in runs(case.out)] == ["error"]

    old = step_size.NODE

    def boom(given):
        raise ValueError("boom")

    monkeypatch.setattr(step_size, "NODE", Node(old.name, old.input, old.output, boom))
    out = case.out.parent / "out-crash"
    code = command.main(cli(case, "--out", str(out), "--interpreter", "baseline"))
    captured = capsys.readouterr()
    assert code == 2, captured
    assert "step_size" in captured.err and "boom" in captured.err and "Traceback" not in captured.err
    assert read_json(out / "baseline" / "summary.json")["status"] == "crash"
    [run] = runs(out)
    assert run["status"] == "crash" and "step_size" in run["message"]


def test_status_of_reads_the_cause_of_a_contract_error():
    def wrapped(cause: BaseException) -> ContractError:
        try:
            try:
                raise cause
            except LLMError as error:
                raise ContractError(f"pronunciation: Claude's exceptions failed: {error}") from error
        except ContractError as error:
            return error

    assert command.status_of(CallCapReached("the cap of 3 live calls is reached"))[0] == "capped"
    assert command.status_of(ReplayMiss("no recording x.json"))[0] == "unrecorded"
    assert command.status_of(LLMError("Claude usage LIMIT reached")) == ("limit", "Claude usage LIMIT reached")
    assert command.status_of(LLMError("Claude Code timed out after 900 s"))[0] == "error"
    assert command.status_of(wrapped(ReplayMiss("no recording")))[0] == "unrecorded"
    assert command.status_of(wrapped(CallCapReached("cap")))[0] == "capped"
    status, message = command.status_of(wrapped(LLMError("usage limit reached")))
    assert status == "limit" and message.startswith("pronunciation: ")
    assert command.status_of(wrapped(LLMError("exited with code 1")))[0] == "error"
    assert command.status_of(ContractError("pronunciation: tradition 'old_bohairic' isn't supported")) == (
        "crash", "pronunciation: tradition 'old_bohairic' isn't supported")
    assert command.status_of(StageFailed("step_size", ValueError("boom"))) == (
        "crash", "step_size failed: ValueError: boom")
    status, message = command.status_of(KeyError("x"))
    assert status == "crash" and "KeyError" in message
    assert set(command.UNFINISHED) == {"unrecorded", "limit", "error", "capped"}


def test_estimate_makes_no_calls(case, monkeypatch, capsys):
    monkeypatch.setattr(command, "recording", lambda: True)  # an estimate needs no cap
    monkeypatch.setattr(ClaudeWriter, "write", never)
    monkeypatch.setattr(command, "make_recorder", never)
    code = command.main(cli(case, "--estimate"))
    printed = capsys.readouterr().out
    assert code == 0, printed
    distinct = distinct_requests(case)
    assert f"pronunciation: 0 live calls needed ({distinct} distinct words, {distinct} recorded)" in printed
    assert "phrases: 2" in printed and "projected calls" in printed
    assert "most one run can spend: 6 calls" in printed
    assert runs(case.out) == [] and not (case.out / "claude").exists()


def test_estimate_without_recorded_pronunciation_counts_words(case, capsys):
    empty = case.out.parent / "empty-store"
    code = command.main(cli(case, "--store", str(empty), "--estimate"))
    printed = capsys.readouterr().out
    needed = distinct_requests(case)
    assert code == 0, printed
    assert f"pronunciation: {needed} live calls needed ({needed} distinct words, 0 recorded)" in printed
    assert "interpreter: 2 phrases (the text's lines); prompt sizes need pronunciation recorded first" in printed
    assert f"most one run can spend: {needed + 6} calls" in printed
    assert all(n == 0 for n in case.calls.values())
    assert stage_files(case.out) == [] and runs(case.out) == []


def test_rerun_in_replay_makes_no_calls(case, monkeypatch, capsys):
    real = command.make_recorder
    monkeypatch.setattr(command, "recording", lambda: True)
    asked = []
    record_with(monkeypatch, fake_claude(case, asked))
    code = command.main(cli(case, "--max-calls", "6"))
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert sorted(asked) == ["p1", "p2"]
    assert "live calls: this run 2; all runs of this folder 2" in printed
    recorded = read_json(case.out / "claude" / "summary.json")
    page = (case.out / "claude" / "page.html").read_bytes()

    monkeypatch.setattr(command, "recording", lambda: False)
    monkeypatch.setattr(command, "make_recorder", real)
    code = command.main(cli(case))
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert "live calls: this run 0; all runs of this folder 2" in printed
    replayed = read_json(case.out / "claude" / "summary.json")
    assert (recorded["live_calls"], recorded["folder_calls"]) == (2, 2)
    assert (replayed["live_calls"], replayed["folder_calls"]) == (0, 2)
    for summary in (recorded, replayed):
        del summary["live_calls"], summary["folder_calls"]
    assert replayed == recorded
    assert (case.out / "claude" / "page.html").read_bytes() == page
    assert [(r["live_calls"], r["recording"]) for r in runs(case.out)] == [(2, True), (0, False)]


def test_a_bad_runs_log_is_reported_before_any_stage(case, capsys):
    case.out.mkdir(parents=True)
    (case.out / "runs.jsonl").write_text('{"live_calls": 2}\n{"live_ca\n', encoding="utf-8")
    code = command.main(cli(case, "--interpreter", "baseline"))
    err = capsys.readouterr().err
    assert code == 2, err
    assert "runs.jsonl" in err and "line 2" in err
    assert stage_files(case.out) == []


def test_a_bad_library_after_the_guards_is_a_logged_crash(case, capsys):
    library = case.out.parent / "library"
    (library / "broken").mkdir(parents=True)
    (library / "broken" / "entry.json").write_text("{not json", encoding="utf-8")
    code = command.main(cli(case, "--interpreter", "baseline", "--library", str(library)))
    err = capsys.readouterr().err
    assert code == 2, err
    assert "crash: library: " in err and "Traceback" not in err
    [run] = runs(case.out)
    assert run["status"] == "crash" and run["message"].startswith("library: ")
    assert read_json(case.out / "baseline" / "summary.json")["status"] == "crash"


def test_an_interrupted_run_logs_its_live_calls(case, monkeypatch):
    asked = []

    def interrupt(phrase_id):
        if phrase_id == "p2":
            raise KeyboardInterrupt

    record_with(monkeypatch, fake_claude(case, asked, interrupt))
    with pytest.raises(KeyboardInterrupt):
        command.main(cli(case))
    assert asked == ["p1", "p2"]
    [run] = runs(case.out)
    assert run["status"] == "crash" and "interrupted" in run["message"] and run["live_calls"] == 2
    assert command.folder_live_calls(case.out) == 2


def test_a_text_prep_refusal_is_bad_input_not_a_crash(case, monkeypatch, capsys):
    for text in ("English title\n" + case.hymn.text, case.hymn.text.replace("ⲁ", "1", 1)):
        path = case.out.parent / "bad.txt"
        path.write_text(text, encoding="utf-8")
        code = command.main(cli(case, "--text", str(path), "--interpreter", "baseline"))
        captured = capsys.readouterr()
        assert code == 2, captured
        assert captured.err.startswith("the text: ") and "crash" not in captured.err
        assert "Traceback" not in captured.err
        assert runs(case.out) == [] and not (case.out / "baseline" / "summary.json").exists()
    old = case.out.parent / "old.json"
    old.write_text(HymnText(text=case.hymn.text, tradition="old_bohairic").model_dump_json(), encoding="utf-8")
    code = command.main(cli(case, "--text", str(old), "--interpreter", "baseline"))
    err = capsys.readouterr().err
    assert code == 2 and err.startswith("the text: ") and "old_bohairic" in err and runs(case.out) == []


def test_default_out_refuses_a_folder_holding_another_recording(case, monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    other = tmp_path / "Hymn.wav"
    other.write_bytes(case.wav.read_bytes())
    mine = tmp_path / "other" / "HYMN.wav"
    mine.parent.mkdir()
    from tests.slice_c_helpers import tiny_wav
    tiny_wav(mine, case.seconds, hz=330.0)
    base = ["--text", str(case.text_path), "--store", str(case.store), "--interpreter", "baseline"]
    assert command.main(["--audio", str(other), *base]) == 0
    capsys.readouterr()
    folder = command.default_out(other)
    assert command.main(["--audio", str(other), *base]) == 0  # the same recording again is fine
    runs_before = runs(folder)
    capsys.readouterr()
    code = command.main(["--audio", str(mine), *base])
    err = capsys.readouterr().err
    assert code == 2 and "pass --out" in err and str(other.resolve()) in err and "Traceback" not in err
    assert runs(folder) == runs_before
    assert command.main(["--audio", str(mine), *base, "--estimate"]) == 2  # the estimate is refused too
    capsys.readouterr()
    assert command.main(["--audio", str(mine), *base, "--out", str(tmp_path / "mine")]) == 0  # --out is trusted
