import json

import pytest

from hymnstring.harness import Node
from hymnstring.nodes import step_size
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter
from hymnstring.slice_c import command
from hymnstring.slice_c.chain import hear, judge
from hymnstring.slice_c.progress import STAGES, ProgressWriter, file_progress

from tests.slice_c_helpers import Case, cli, make_case


@pytest.fixture
def case(monkeypatch, tmp_path) -> Case:
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    return make_case(monkeypatch, tmp_path)


def run(case: Case, events: list) -> None:
    heard = hear(case.wav, case.hymn, case.out, store=case.store, progress=events.append)
    judge(heard, ProgressWriter(BaselineWriter(), events.append), 1, case.out / "baseline", events.append)


def test_events_follow_the_stage_order(case):
    events: list[dict] = []
    run(case, events)
    marks = [e for e in events if e["event"] != "write"]
    assert [e["stage"] for e in marks if e["event"] == "start"] == list(STAGES)
    assert [e["stage"] for e in marks if e["event"] == "done"] == list(STAGES)
    assert [e["event"] for e in marks] == ["start", "done"] * len(STAGES)
    start = events.index({"event": "start", "stage": "hazzat_interpreter"})
    done = next(i for i, e in enumerate(events) if e["event"] == "done" and e["stage"] == "hazzat_interpreter")
    writes = events[start + 1:done]
    assert writes and all(e["event"] == "write" for e in writes)
    ids = {p.phrase_id for p in case.string.phrases}
    assert all(e["stage"] == "hazzat_interpreter" and e["phrase"] in ids and e["try"] >= 1 for e in writes)
    assert len(writes) == len(ids)
    assert all(e["event"] != "write" for e in events[:start] + events[done:])


def test_second_run_marks_reused_stages(case):
    run(case, [])
    events: list[dict] = []
    run(case, events)
    reused = {e["stage"]: e["reused"] for e in events if e["event"] == "done"}
    assert list(reused) == list(STAGES)
    assert all(reused[s] is True for s in STAGES[:9])
    assert all(reused[s] is False for s in STAGES[9:])


def test_failed_stage_has_no_done(case, monkeypatch):
    old = step_size.NODE

    def boom(given):
        raise ValueError("boom")

    monkeypatch.setattr(step_size, "NODE", Node(old.name, old.input, old.output, boom))
    events: list[dict] = []
    with pytest.raises(Exception, match="boom"):
        hear(case.wav, case.hymn, case.out, store=case.store, progress=events.append)
    assert events[-1] == {"event": "start", "stage": "step_size"}
    assert not any(e["event"] == "done" and e["stage"] == "step_size" for e in events)


def test_cli_progress_file(case, tmp_path):
    path = tmp_path / "p" / "progress.jsonl"
    assert command.main(cli(case, "--interpreter", "baseline", "--progress", str(path))) == 0
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert events and all(isinstance(e["t"], float) for e in events)
    assert [e["stage"] for e in events if e["event"] == "done"] == list(STAGES)


def test_file_progress_keeps_unicode_and_appends(tmp_path):
    emit = file_progress(tmp_path / "a" / "b.jsonl")
    emit({"event": "start", "stage": "ⲁ"})
    emit({"event": "done", "stage": "ⲁ", "reused": False})
    text = (tmp_path / "a" / "b.jsonl").read_text(encoding="utf-8")
    assert "ⲁ" in text and len(text.splitlines()) == 2


def test_no_progress_changes_nothing(case, tmp_path, capsys):
    def stdout_for(out, *more) -> str:
        assert command.main(cli(case, "--out", str(out), "--interpreter", "baseline", *more)) == 0
        return capsys.readouterr().out.replace(str(out.resolve()), "<OUT>").replace(str(out), "<OUT>")

    plain = stdout_for(tmp_path / "plain")
    path = tmp_path / "with" / "progress.jsonl"
    assert stdout_for(tmp_path / "with-out", "--progress", str(path)) == plain
    assert path.is_file()
    assert not list((tmp_path / "plain").rglob("progress*"))
