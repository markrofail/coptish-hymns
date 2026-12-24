import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from hymnstring.contracts import HymnString, HymnText, InterpreterInput, Recording, RoundTripReport
from hymnstring.contracts.judgement import PhraseCheck
from hymnstring.llm import Recorder
from hymnstring.llm import config as llm_config
from hymnstring.nodes.hazzat_interpreter.loop import ClaudeWriter
from hymnstring.review.page import build_page
from hymnstring.slice_c import chain, command, stages
from hymnstring.slice_c.chain import InputError, flagged_phrases, hear, judge, read_text
from hymnstring.synth import true_values
from hymnstring.text import prepare

from tests.interpreter_helpers import FakeWriter
from tests.slice_b_helpers import hymn_of
from tests.slice_c_helpers import (
    SETTINGS,
    Case,
    cli,
    fixture_text,
    make_case,
    phrase_notation,
    read_json,
    stage_files,
    tiny_wav,
)

STAGES = ("text_prep", "pronunciation", "separation", "pitch_contour", "lyric_aligner", "note_onsets", "pulse_unit",
          "step_size", "pattern_miner")


@pytest.fixture
def case(monkeypatch, tmp_path) -> Case:
    return make_case(monkeypatch, tmp_path)


def spy_runs(monkeypatch) -> list[str]:
    """The names of the nodes that run_stage actually runs, from now on."""
    ran: list[str] = []
    real = stages.run_node

    def run(node, payload):
        ran.append(node.name)
        return real(node, payload)

    monkeypatch.setattr(stages, "run_node", run)
    return ran


def true_writer(string: HymnString) -> FakeWriter:
    return FakeWriter({p.phrase_id: [p.notation] for p in string.phrases})


def test_read_text_reads_plain_text_and_json(tmp_path):
    plain = tmp_path / "hymn.txt"
    plain.write_bytes("\ufeffⲀⲗⲗⲏⲗⲟⲩⲓⲁ\r\nⲛ̀ⲑⲟⲕ ⲡⲉ Ⲡⲁⲛⲧⲟⲕⲣⲁⲧⲱⲣ\r\n".encode("utf-8"))
    got = read_text(plain, "greco_bohairic")
    assert got == HymnText(text="Ⲁⲗⲗⲏⲗⲟⲩⲓⲁ\nⲛ̀ⲑⲟⲕ ⲡⲉ Ⲡⲁⲛⲧⲟⲕⲣⲁⲧⲱⲣ", tradition="greco_bohairic")
    assert "\ufeff" not in got.text and "\r" not in got.text
    assert read_text(plain, "old_bohairic").tradition == "old_bohairic"
    assert prepare(got).fingerprint == prepare(fixture_text()).fingerprint

    given = tmp_path / "hymn.json"
    given.write_text(fixture_text().model_dump_json(), encoding="utf-8")
    assert read_text(given, "old_bohairic") == fixture_text()

    for name, body in (("empty.txt", b""), ("blank.txt", b"\xef\xbb\xbf\r\n  \r\n")):
        empty = tmp_path / name
        empty.write_bytes(body)
        with pytest.raises(InputError) as caught:
            read_text(empty, "greco_bohairic")
        assert str(empty) in str(caught.value)

    for name, body in (("other.json", '{"words": "ⲁ"}'), ("broken.json", "{not json")):
        bad = tmp_path / name
        bad.write_text(body, encoding="utf-8")
        with pytest.raises(InputError) as caught:
            read_text(bad, "greco_bohairic")
        assert str(bad) in str(caught.value)

    with pytest.raises(InputError):
        read_text(tmp_path / "missing.txt", "greco_bohairic")


def test_default_out_is_a_slug_of_the_audio_stem(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path))
    out = chain.default_out(Path("/somewhere/Ibrahim Ayad - Conclusion (Annual) 2.MP3"))
    assert out == tmp_path / "slice-c" / "ibrahim-ayad-conclusion-annual-2"
    assert chain.default_out(Path("ibrahim-ayad-doxologies-conclusion-annual.mp3")).name == \
        "ibrahim-ayad-doxologies-conclusion-annual"


def test_hear_writes_every_stage_file(case):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    for name in STAGES:
        node = importlib.import_module(f"hymnstring.nodes.{name}").NODE
        node.input.model_validate_json((case.out / f"{name}.in.json").read_text(encoding="utf-8"))
        node.output.model_validate_json((case.out / f"{name}.out.json").read_text(encoding="utf-8"))
        assert (case.out / f"{name}.code.txt").read_text(encoding="utf-8").strip() == stages.code_fingerprint(name)
    assert HymnText.model_validate(read_json(case.out / "hymn_text.json")) == case.hymn
    assert (case.out / "audio.sha256").read_text(encoding="utf-8").strip() == stages.audio_digest(case.wav)
    assert read_json(case.out / "library.json") is None
    assert read_json(case.out / "separation.in.json") == {
        "recording": {"path": str(case.wav.resolve())}, "backend": "bypass"}
    assert heard.text == case.prepared and heard.sounds == case.sounds
    assert heard.voice.path == str(case.wav.resolve())
    assert heard.library is None and heard.folder == case.out and heard.audio == case.wav
    assert case.calls == {"pitch_contour": 1, "lyric_aligner": 1, "note_onsets": 1, "pulse_unit": 1, "step_size": 1}
    data = chain.interpreter_input(heard)
    assert data.last_try is None and data.last_report is None and data.text == case.prepared


def test_rerun_reuses_every_stage(case, monkeypatch):
    hear(case.wav, case.hymn, case.out, store=case.store)
    before = {name: (case.out / name).read_bytes() for name in stage_files(case.out)}
    assert len(before) == 3 * len(STAGES)
    ran = spy_runs(monkeypatch)
    hear(case.wav, case.hymn, case.out, store=case.store)
    assert ran == []
    assert case.calls == {"pitch_contour": 1, "lyric_aligner": 1, "note_onsets": 1, "pulse_unit": 1, "step_size": 1}
    assert {name: (case.out / name).read_bytes() for name in stage_files(case.out)} == before

    hear(case.wav, case.hymn, case.out, store=case.store, fresh=True)
    assert ran == list(STAGES)


def test_a_changed_node_reruns_it_and_everything_downstream(case, monkeypatch):
    hear(case.wav, case.hymn, case.out, store=case.store)
    before = dict(case.calls)
    real = stages.code_fingerprint
    monkeypatch.setattr(stages, "code_fingerprint", lambda name: "changed" if name == "note_onsets" else real(name))
    ran = spy_runs(monkeypatch)
    hear(case.wav, case.hymn, case.out, store=case.store)
    assert {k: case.calls[k] - before[k] for k in before} == {
        "pitch_contour": 0, "lyric_aligner": 0, "note_onsets": 1, "pulse_unit": 1, "step_size": 1}
    assert ran == ["note_onsets", "pulse_unit", "step_size", "pattern_miner"]
    assert (case.out / "note_onsets.code.txt").read_text(encoding="utf-8").strip() == "changed"


def test_a_changed_recording_at_the_same_path_reruns_the_audio_stages(case, monkeypatch):
    hear(case.wav, case.hymn, case.out, store=case.store)
    old_digest = stages.audio_digest(case.wav)
    tiny_wav(case.wav, case.seconds, hz=330.0)
    assert stages.audio_digest(case.wav) != old_digest
    ran = spy_runs(monkeypatch)
    hear(case.wav, case.hymn, case.out, store=case.store)
    assert case.calls["pitch_contour"] == 2
    assert ran == list(STAGES[2:])
    assert (case.out / "audio.sha256").read_text(encoding="utf-8").strip() == stages.audio_digest(case.wav)
    ran.clear()
    hear(case.wav, case.hymn, case.out, store=case.store)
    assert ran == []


def test_audio_outside_the_text_is_reported(monkeypatch, tmp_path, capsys):
    def spans(string, seconds):
        last_end = true_values(string, SETTINGS).syllable_times.syllables[-1].end_s
        return ((0.0, 0.5), (last_end, seconds))

    case = make_case(monkeypatch, tmp_path, catch_all=spans)
    last_end = true_values(case.string, SETTINGS).syllable_times.syllables[-1].end_s
    code = command.main(cli(case, "--interpreter", "baseline"))
    printed = capsys.readouterr().out
    assert code in (0, 1), printed
    found = read_json(case.out / "baseline" / "summary.json")["catch_all"]
    assert found == [[0.0, 0.5], [pytest.approx(last_end), pytest.approx(case.seconds)]]
    assert "audio not in the text: 0.0-0.5 s" in printed
    assert f"{last_end:.1f}-{case.seconds:.1f} s" in printed


def test_true_answers_pass_and_nothing_is_flagged(case):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    judged = judge(heard, true_writer(case.string), 3, case.out / "fake")
    assert [p.phrase_id for p in judged.phrases] == ["p1", "p2"]
    assert all(p.passed and not p.flagged and p.parsed and p.tries == 1 for p in judged.phrases)
    assert judged.syllables.ok, judged.syllables.problems
    assert chain.every_phrase_passes_or_is_flagged(judged)
    html = judged.page.read_text(encoding="utf-8")
    assert '<audio id="player"' in html
    assert flagged_phrases(html) == {}
    assert judged.string == case.string
    for name in ("hazzat_interpreter.in.json", "hazzat_interpreter.out.json", "interpretation.json",
                 "round_trip_check.in.json", "round_trip_check.out.json", "render.in.json", "render.out.json",
                 "syllable_check.json", "page.html"):
        assert (judged.folder / name).is_file(), name
    assert read_json(judged.folder / "render.in.json")["recording"] == {"path": str(case.wav.resolve())}


def test_a_failed_phrase_is_flagged_on_the_page(case):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    wrong = phrase_notation(case.prepared, case.sounds, 1, up="v3", down="^3")
    writer = FakeWriter({"p1": [case.string.phrases[0].notation], "p2": [wrong] * 3})
    judged = judge(heard, writer, 3, case.out / "fake")
    p2 = next(c for c in judged.report.phrases if c.phrase_id == "p2")
    assert not p2.passed and p2.errors
    flagged = flagged_phrases(judged.page.read_text(encoding="utf-8"))
    assert flagged == {"p2": p2.errors}
    status = {p.phrase_id: p for p in judged.phrases}
    assert status["p2"].passed is False and status["p2"].flagged is True
    assert status["p2"].parsed is True and status["p2"].tries == 3
    assert status["p2"].errors == p2.errors
    assert status["p1"].passed and not status["p1"].flagged
    assert chain.every_phrase_passes_or_is_flagged(judged)
    assert status["p2"].to_json() == {"phrase_id": "p2", "passed": False, "flagged": True, "parsed": True, "tries": 3,
                                      "errors": list(p2.errors), "caveats": list(p2.caveats),
                                      "reused": None}


def test_flagged_phrases_reads_the_page():
    string = hymn_of("p1 ltr: ⲁ:2 ^ ⲉ:2")
    truth = true_values(string, SETTINGS)
    report = RoundTripReport(steps=(), phrases=(
        PhraseCheck(phrase_id="p1", passed=False, pitch_error_cents=None, errors=("planted",)),))
    html = build_page(string, report=report, recording=Recording(path="/nowhere/hymn.wav"),
                      syllable_times=truth.syllable_times)
    assert flagged_phrases(html) == {"p1": ("planted",)}
    passing = RoundTripReport(steps=(), phrases=(
        PhraseCheck(phrase_id="p1", passed=True, pitch_error_cents=None, errors=()),))
    assert flagged_phrases(build_page(string, report=passing, recording=Recording(path="/nowhere/hymn.wav"),
                                      syllable_times=truth.syllable_times)) == {}


def test_interpreter_stage_files_validate_and_replay(case, monkeypatch):
    monkeypatch.setattr(llm_config, "BACKEND", "claude_code")
    true = {p.phrase_id: p.notation for p in case.string.phrases}

    def fake(argv, input=None, **kw):
        phrase_id = re.search(r"Write phrase (p\d+)\.", input).group(1)
        out = {"structured_output": {"notation": true[phrase_id], "reason": "r"}, "stop_reason": "end_turn",
               "usage": {}, "total_cost_usd": 0.0}
        return subprocess.CompletedProcess(argv, 0, stdout=json.dumps(out, ensure_ascii=False), stderr="")

    store = case.store.parent / "interpreter-store"
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    judged = judge(heard, ClaudeWriter(Recorder(store, mode="record", run=fake)), 3, case.out / "claude")
    given = judged.folder / "hazzat_interpreter.in.json"
    InterpreterInput.model_validate_json(given.read_text(encoding="utf-8"))
    HymnString.model_validate_json((judged.folder / "hazzat_interpreter.out.json").read_text(encoding="utf-8"))
    env = {**{k: v for k, v in os.environ.items() if k != "HYMNSTRING_LLM"}, "HYMNSTRING_LLM_STORE": str(store)}
    done = subprocess.run([sys.executable, "-m", "hymnstring.nodes.hazzat_interpreter", "--in", str(given)],
                          capture_output=True, text=True, encoding="utf-8", env=env)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == read_json(judged.folder / "hazzat_interpreter.out.json")


def test_cli_runs_the_chain_with_the_baseline(case, capsys):
    code = command.main(cli(case, "--interpreter", "baseline"))
    printed = capsys.readouterr().out
    assert code == 0, printed
    lines = printed.splitlines()
    prefixes = ("status: done", "phrases: 2; passed the round trip: ",
                "reused from the library (same recording): 0 phrases", "every phrase passes the round-trip check "
                "or is flagged: yes", "syllable check: ok, 12 syllables", "audio not in the text: none",
                "live calls: this run 0; all runs of this folder 0", "page: ", "to fix phrases and save them: ")
    assert len(lines) == len(prefixes), printed
    for line, prefix in zip(lines, prefixes):
        assert line.startswith(prefix), (line, prefix)
    page = Path(lines[7][len("page: "):])
    assert page.is_absolute() and page == (case.out / "baseline" / "page.html").resolve()
    serve = lines[8][len("to fix phrases and save them: "):]
    assert "-m hymnstring.review --in " in serve and "render.in.json" in serve
    assert "--text " in serve and "text_prep.out.json" in serve and "--library " in serve
    assert f"--recording {stages.audio_digest(case.wav)}" in serve

    summary = read_json(case.out / "baseline" / "summary.json")
    assert summary["status"] == "done" and summary["live_calls"] == 0 and summary["folder_calls"] == 0
    assert summary["string_status"] == chain.STRING_STATUS
    assert set(summary) == {"status", "message", "string_status", "phrases", "every_phrase_passes_or_is_flagged",
                            "syllable_check", "catch_all", "pulse_sections", "step_sections", "patterns",
                            "live_calls", "folder_calls", "page", "serve"}
    assert summary["every_phrase_passes_or_is_flagged"] is True
    assert summary["syllable_check"]["ok"] is True
    assert summary["catch_all"] == []
    assert all(len(row) == 4 for row in summary["pulse_sections"] + summary["step_sections"])
    assert summary["step_sections"][0][2] == pytest.approx(150.0)
    assert summary["pulse_sections"][0][2] == pytest.approx(0.3)
    assert isinstance(summary["patterns"], int)
    assert summary["page"] == str(page) and summary["serve"] == serve
    assert [p["phrase_id"] for p in summary["phrases"]] == ["p1", "p2"]


def test_summary_of_an_unfinished_run_has_only_the_counts():
    assert chain.summary(None, None, status="unrecorded", message="m", live_calls=1, folder_calls=3,
                         serve=None) == {"status": "unrecorded", "message": "m", "string_status": chain.STRING_STATUS,
                                         "live_calls": 1, "folder_calls": 3}


def test_cli_bad_inputs_exit_2_before_any_stage(case, capsys):
    plain = case.out.parent / "hymn.txt"
    plain.write_text(case.hymn.text, encoding="utf-8")
    renamed = case.out.parent / "text.wav"
    renamed.write_text(case.hymn.text, encoding="utf-8")
    empty = case.out.parent / "empty.txt"
    empty.write_text("", encoding="utf-8")
    missing = case.out.parent / "missing.wav"
    for audio, text, named in ((missing, plain, str(missing)), (renamed, plain, str(renamed)),
                               (case.wav, empty, str(empty))):
        out = case.out.parent / f"out-{Path(named).stem}"
        code = command.main(["--audio", str(audio), "--text", str(text), "--out", str(out), "--store",
                             str(case.store), "--interpreter", "baseline"])
        err = capsys.readouterr().err
        assert code == 2, err
        assert named in err
        assert "Traceback" not in err
        assert stage_files(out) == [] and not (out / "hymn_text.json").exists()
    assert case.calls == {"pitch_contour": 0, "lyric_aligner": 0, "note_onsets": 0, "pulse_unit": 0, "step_size": 0}

    old = case.out.parent / "old.json"
    old.write_text(HymnText(text=case.hymn.text, tradition="old_bohairic").model_dump_json(), encoding="utf-8")
    code = command.main(["--audio", str(case.wav), "--text", str(old), "--out", str(case.out), "--store",
                         str(case.store), "--interpreter", "baseline"])
    err = capsys.readouterr().err
    assert code == 2, err
    assert "old_bohairic" in err and "Traceback" not in err
    assert case.calls["pitch_contour"] == 0


def test_cli_claude_without_recordings_is_unfinished_with_no_call(case, capsys):
    code = command.main(cli(case))
    printed = capsys.readouterr().out
    assert code == 3, printed
    assert "unfinished: unrecorded: " in printed and "Traceback" not in printed
    assert (case.out / "claude" / "hazzat_interpreter.in.json").is_file()
    assert not (case.out / "claude" / "page.html").exists()
    assert read_json(case.out / "claude" / "summary.json")["status"] == "unrecorded"


def test_default_out_gives_an_empty_or_non_ascii_slug_a_digest_suffix(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "work"))
    names = ["ختام.wav", "ⲧⲉⲛⲟⲩⲱϣ.wav", "Ünïcode Hymn.wav"]
    outs = []
    for number, name in enumerate(names):
        audio = tiny_wav(tmp_path / name, 0.5, hz=200.0 + 50 * number)
        out = chain.default_out(audio)
        assert out.parent == tmp_path / "work" / "slice-c"
        assert out.name.endswith("-" + stages.audio_digest(audio)[:8]), out.name
        assert out.name.startswith("recording-") or out.name.startswith("n-code-hymn-")
        outs.append(out)
    assert len(set(outs)) == 3
    assert chain.default_out(tmp_path / "ختام.wav") == outs[0]  # the same file, the same folder
    # an ASCII name is unchanged
    assert chain.default_out(tmp_path / "Plain Name.wav").name == "plain-name"


def test_check_default_out_names_another_recording(case, tmp_path):
    hear(case.wav, case.hymn, case.out, store=case.store)
    chain.check_default_out(case.out, case.wav)
    other = tiny_wav(tmp_path / "x" / "hymn.wav", case.seconds, hz=300.0)
    with pytest.raises(InputError, match="pass --out"):
        chain.check_default_out(case.out, other)
    copy = tmp_path / "y" / "copy.wav"
    copy.parent.mkdir()
    copy.write_bytes(case.wav.read_bytes())
    chain.check_default_out(case.out, copy)  # the same content moved is the same recording
    chain.check_default_out(tmp_path / "nothing-here", other)


def test_pronunciation_runs_again_when_the_guard_says_the_store_lacks_recordings(case, monkeypatch, tmp_path):
    hear(case.wav, case.hymn, case.out, store=case.store)
    ran = spy_runs(monkeypatch)
    hear(case.wav, case.hymn, case.out, store=tmp_path / "empty", after_text=lambda text: False)
    assert ran == []
    with pytest.raises(Exception):  # an empty store in replay: pronunciation runs, finds no recording
        hear(case.wav, case.hymn, case.out, store=tmp_path / "empty", after_text=lambda text: True)
    assert ran == ["pronunciation"]


def test_audio_digest_is_written_only_after_the_last_audio_stage(case, monkeypatch):
    hear(case.wav, case.hymn, case.out, store=case.store)
    tiny_wav(case.wav, case.seconds, hz=330.0)
    from hymnstring.nodes import step_size
    from hymnstring.harness import Node
    old = step_size.NODE

    def boom(given):
        raise RuntimeError("interrupted")

    monkeypatch.setattr(step_size, "NODE", Node(old.name, old.input, old.output, boom))
    with pytest.raises(stages.StageFailed):
        hear(case.wav, case.hymn, case.out, store=case.store)
    assert not (case.out / "audio.sha256").exists()
    monkeypatch.setattr(step_size, "NODE", old)
    ran = spy_runs(monkeypatch)
    hear(case.wav, case.hymn, case.out, store=case.store)
    assert ran == list(STAGES[2:])
    assert (case.out / "audio.sha256").read_text(encoding="utf-8").strip() == stages.audio_digest(case.wav)


def test_the_interpreter_input_carries_the_audio_digest_and_rows_say_reused(case):
    heard = hear(case.wav, case.hymn, case.out, store=case.store)
    assert chain.interpreter_input(heard).recording == stages.audio_digest(case.wav)
    judged = judge(heard, true_writer(case.string), 3, case.out / "claude")
    assert all(p.to_json()["reused"] is None for p in judged.phrases)
    given = read_json(judged.folder / "hazzat_interpreter.in.json")
    assert given["recording"] == stages.audio_digest(case.wav)
    assert all(row["reused"] is None for row in read_json(judged.folder / "interpretation.json")["phrases"])
