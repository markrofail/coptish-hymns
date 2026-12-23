import json
import os
import re
import subprocess
import sys

import pytest

from hymnstring.contracts import HymnString, InterpreterInput, SynthSettings
from hymnstring.llm import Recorder
from hymnstring.llm import config as llm_config
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter
from hymnstring.slice_b import chain
from hymnstring.slice_b.chain import main, run_chain
from hymnstring.slice_b.score import score_hymn, start_error
from hymnstring.synth import true_values

from tests.interpreter_helpers import FakeWriter
from tests.slice_b_helpers import hymn_of, short_hymn, stub_audio_nodes


def true_writer(string: HymnString) -> FakeWriter:
    return FakeWriter({p.phrase_id: [p.notation] for p in string.phrases})


def run_true(monkeypatch, tmp_path):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    return string, settings, run_chain(string, settings, tmp_path, writer=true_writer(string), max_tries=3,
                                       label="fake")


def test_true_answers_score_in_full_and_the_page_passes(monkeypatch, tmp_path):
    _, _, result = run_true(monkeypatch, tmp_path)
    assert result.score.matched == result.score.slots > 0
    assert result.syllables.ok, result.syllables.problems
    assert all(p.passed for p in result.report.phrases)
    assert '<audio id="player"' in result.page.read_text(encoding="utf-8")
    assert result.folder.name == "fake"


def test_baseline_writer_finishes_with_one_try_per_phrase(monkeypatch, tmp_path):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    result = run_chain(string, settings, tmp_path, writer=BaselineWriter(), max_tries=1, label="baseline")
    assert [len(p.tries) for p in result.interpretation.phrases] == [1, 1]
    assert result.syllables.ok


def test_interpreter_stage_files_validate(monkeypatch, tmp_path):
    _, _, result = run_true(monkeypatch, tmp_path)
    InterpreterInput.model_validate_json((result.folder / "hazzat_interpreter.in.json").read_text("utf-8"))
    HymnString.model_validate_json((result.folder / "hazzat_interpreter.out.json").read_text("utf-8"))
    for name in ("interpretation.json", "syllable_check.json", "score.json", "round_trip_check.out.json",
                 "render.out.json"):
        assert (result.folder / name).is_file(), name
    info = json.loads((result.folder / "interpretation.json").read_text("utf-8"))
    assert {"phrase_id", "notation", "parsed", "passed", "kept", "tries"} <= set(info["phrases"][0])


def test_node_cli_replays_the_chain_interpreter_input(monkeypatch, tmp_path):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    true = {p.phrase_id: p.notation for p in string.phrases}

    def fake(argv, input=None, **kw):
        phrase_id = re.search(r"Write phrase (p\d+)\.", input).group(1)
        out = {"structured_output": {"notation": true[phrase_id], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    store = tmp_path / "store"
    writer = ClaudeWriter(Recorder(store, mode="record", run=fake))
    result = run_chain(string, settings, tmp_path / "root", writer=writer, max_tries=3, label="claude")
    env = {**{k: v for k, v in os.environ.items() if k != "HYMNSTRING_LLM"}, "HYMNSTRING_LLM_STORE": str(store)}
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.hazzat_interpreter", "--in",
         str(result.folder / "hazzat_interpreter.in.json")],
        capture_output=True, text=True, encoding="utf-8", env=env)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == json.loads((result.folder / "hazzat_interpreter.out.json").read_text("utf-8"))


def test_score_hymn_counts():
    string, _ = short_hymn()
    same = score_hymn(string, string)
    assert same.matched == same.slots > 0
    assert same.joins[0] is None
    changed = hymn_of(f"p1 ltr: {string.phrases[0].notation}", "p2 ltr: <-ϩ>ⲁ:1 ⲉ:1")
    assert score_hymn(changed, string).matched < same.slots
    with pytest.raises(ValueError):
        score_hymn(HymnString(format_version=1, phrases=string.phrases[:1]), string)


def test_start_error_of_the_truth_is_zero():
    string, settings = short_hymn()
    truth = true_values(string, settings)
    assert start_error(truth.syllable_times, truth.syllable_times).median_error_s == 0.0


def write_inputs(tmp_path, string, settings):
    s, c = tmp_path / "s.json", tmp_path / "x.json"
    s.write_text(string.model_dump_json(), encoding="utf-8")
    c.write_text(settings.model_dump_json(), encoding="utf-8")
    return s, c


def test_cli_runs_the_chain(monkeypatch, tmp_path, capsys):
    string, settings = short_hymn()
    stub_audio_nodes(monkeypatch, string, settings)
    s, c = write_inputs(tmp_path, string, settings)
    code = main(["--string", str(s), "--settings", str(c), "--out", str(tmp_path / "out"),
                 "--interpreter", "baseline"])
    printed = capsys.readouterr().out
    assert code == 0, printed
    assert "page.html" in printed
    assert re.search(r"\d+/\d+ = ", printed)


def test_cli_record_without_a_cap_exits_2(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(chain, "recording", lambda: True)
    string, settings = short_hymn()
    s, c = write_inputs(tmp_path, string, settings)
    code = main(["--string", str(s), "--settings", str(c), "--out", str(tmp_path / "out"),
                 "--interpreter", "claude"])
    assert code == 2
    assert "--max-calls" in capsys.readouterr().err


def test_cli_bad_string_file_exits_2(tmp_path, capsys):
    string, settings = short_hymn()
    _, c = write_inputs(tmp_path, string, settings)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    code = main(["--string", str(bad), "--settings", str(c), "--out", str(tmp_path / "out")])
    assert code == 2
    assert "Traceback" not in capsys.readouterr().err


def test_run_chain_on_real_audio_nodes(rmvpe_weights, tmp_path):
    string, settings = short_hymn()
    result = run_chain(string, settings, tmp_path, writer=BaselineWriter(), max_tries=1, label="baseline")
    assert result.syllables.ok
    assert result.score.slots > 0
