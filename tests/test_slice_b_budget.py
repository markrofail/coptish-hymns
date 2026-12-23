"""Slice B's budget tools: the call cap, the estimate, and the interpreter's estimate left as it was. No Claude call."""

from hymnstring.llm import config as llm_config
from hymnstring.nodes.hazzat_interpreter import evaluate as iev
from hymnstring.nodes.hazzat_interpreter import hymns
from hymnstring.nodes.hazzat_interpreter.evaluate import CappedRecorder
from hymnstring.nodes.hazzat_interpreter.loop import ClaudeWriter
from hymnstring.slice_b import evaluate as ev
from hymnstring.slice_b.evaluate import bars, evaluate, main
from tests.interpreter_helpers import true_heard
from tests.slice_b_helpers import short_hymn, stub_audio_nodes

# pinned from the base commit 2165891, before estimate_from_inputs was extracted
PINNED = [
    "hymns: 1 (seeds 4000..4000), inputs: node",
    "phrases: 4",
    "system prompt: 11143 chars",
    "first-try user message: mean 2949 chars, max 4484 chars",
    "estimated input tokens per call: 5697 (chars / 3 + 1000 overhead)",
    "projected calls at 1.0 per phrase: 4; input tokens 22,790; output tokens 16,000 (at 4000 per call)",
    "projected calls at 1.35 per phrase: 5; input tokens 30,766; output tokens 21,600 (at 4000 per call)",
    "projected calls at 3.0 per phrase: 12; input tokens 68,369; output tokens 48,000 (at 4000 per call)",
]


def short(monkeypatch):
    string, settings = short_hymn()
    monkeypatch.setattr(ev, "slice_b_hymn", lambda seed: (string, settings))
    return string, stub_audio_nodes(monkeypatch, string, settings)


def test_record_mode_needs_a_cap(monkeypatch, capsys):
    monkeypatch.setattr(ev, "recording", lambda: True)
    assert main(["--first-seed", "7000"]) == 2
    assert "--max-calls" in capsys.readouterr().err


def test_capped_hymn_is_not_judged_and_no_new_hymn_starts(monkeypatch, tmp_path):
    short(monkeypatch)
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    runs = []

    def fails(argv, **kw):
        runs.append(argv)
        raise AssertionError("a live call")

    rec = CappedRecorder(tmp_path / "store", 0, mode="record", run=fails)
    summ = evaluate([7000, 7001], "synth", "node", "claude", 1, tmp_path / "root", rec, 1)
    assert [h.status for h in summ.hymns] == ["capped", "capped"]
    assert runs == []
    assert all("not judged" in label and not ok for label, ok in bars(summ))


def test_estimate_makes_no_calls(monkeypatch, tmp_path, capsys):
    short(monkeypatch)

    def fail(self, request):
        raise AssertionError("a writer call in --estimate")

    monkeypatch.setattr(ClaudeWriter, "write", fail)
    code = main(["--first-seed", "7000", "--count", "2", "--estimate", "--out-root", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0
    assert "phrases: 4" in out and "projected calls" in out and "input tokens" in out
    assert "projected calls at 1.07 per phrase" in out
    assert "tokens correct" not in out  # no score


def test_estimate_flags(monkeypatch, tmp_path, capsys):
    short(monkeypatch)
    assert main(["--first-seed", "7000", "--estimate", "--calls-per-phrase", "2", "--output-per-call", "10",
                 "--chars-per-token", "4", "--out-root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "projected calls at 2 per phrase" in out and "(at 10 per call)" in out and "chars / 4 " in out


def test_interpreter_estimate_lines_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(hymns, "heard", lambda seed, cache: true_heard(seed))
    assert iev.estimate_lines([4000], "node", tmp_path, 1.35, 4000, 3.0) == PINNED
