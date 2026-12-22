"""The chain command: text prep, pronunciation and the renderer, then the syllable check."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pronounce_helpers import record

from hymnstring.contracts import HymnString, HymnText, PreparedText, Sounds
from hymnstring.harness import ContractError
from hymnstring.notation import parse_hymn, validate
from hymnstring.notation.model import Bead, Fast, Motif, Note, Repeat, Syllable
from hymnstring.slice_a import run as run_module
from hymnstring.slice_a.check import check_syllables
from hymnstring.slice_a.run import main, run_slice, work_dir
from hymnstring.text import prepare

TEXT = "ⲁⲗⲏ ⲁⲃⲣⲁⲁⲙ\nⲁⲗⲏ"  # syllables: ⲁ ⲗⲏ ⲁⲃ ⲣⲁ ⲁⲙ | ⲁ ⲗⲏ
STRING = ["p1 ltr: ⲁ:2 ⲗⲏ:2 ⲁⲃ:2 ⲣⲁ:2 ⲁⲙ:2", "p2 ltr: ⲁ:2 ⲗⲏ:2"]


def write_string(path, lines=STRING):
    phrases = []
    for line in lines:
        head, notation = line.split(": ", 1)
        phrase_id, direction = head.split()
        phrases.append({"phrase_id": phrase_id, "direction": direction, "notation": notation})
    path.write_text(json.dumps({"format_version": 1, "phrases": phrases}, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def inputs(tmp_path):
    hymn = HymnText(text=TEXT, tradition="greco_bohairic")
    hymn_path = tmp_path / "hymn_text.json"
    hymn_path.write_text(hymn.model_dump_json(), encoding="utf-8")
    string_path = tmp_path / "string.json"
    write_string(string_path)
    store = tmp_path / "llm"
    record(store, {}, prepare(hymn))
    return hymn_path, string_path, store


def test_the_chain_writes_every_stage_and_passes(inputs, tmp_path):
    hymn_path, string_path, store = inputs

    result = run_slice(hymn_path, string_path, tmp_path / "out", store)

    assert result.check.ok, result.check.problems
    assert result.check.syllables_checked == 7
    names = {"hymn_text.json", "prepared.json", "sounds.json", "render_input.json", "page.html", "check.json"}
    assert set(result.files) == names
    assert all(path.is_file() for path in result.files.values())
    assert result.html_path == tmp_path / "out" / "page.html"


def test_a_replay_miss_exits_2_naming_record_and_not_calling_claude(inputs, tmp_path, capsys):
    hymn_path, string_path, _ = inputs

    code = main(["--hymn-text", str(hymn_path), "--string", str(string_path), "--out", str(tmp_path / "out"), "--llm-store", str(tmp_path / "empty")])

    assert code == 2
    err = capsys.readouterr().err
    assert "HYMNSTRING_LLM=record" in err
    assert "Traceback" not in err


def test_run_slice_raises_contract_error_on_a_replay_miss(inputs, tmp_path):
    hymn_path, string_path, _ = inputs

    with pytest.raises(ContractError, match="HYMNSTRING_LLM=record"):
        run_slice(hymn_path, string_path, tmp_path / "out", tmp_path / "empty")


def test_the_store_env_is_restored_after_the_call(inputs, tmp_path, monkeypatch):
    hymn_path, string_path, store = inputs
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", "before")

    run_slice(hymn_path, string_path, tmp_path / "out", store)

    import os

    assert os.environ["HYMNSTRING_LLM_STORE"] == "before"


def test_a_string_with_a_missing_lyric_exits_1_naming_the_syllable(inputs, tmp_path, capsys):
    hymn_path, string_path, store = inputs
    write_string(string_path, ["p1 ltr: ⲁ:2 ⲁⲃ:2 ⲣⲁ:2 ⲁⲙ:2", STRING[1]])

    code = main(["--hymn-text", str(hymn_path), "--string", str(string_path), "--out", str(tmp_path / "out"), "--llm-store", str(store)])

    assert code == 1
    out = capsys.readouterr().out
    assert "syllable 1" in out or "phrase 1" in out
    assert "syllable 1" in out


def test_a_passing_run_exits_0(inputs, tmp_path):
    hymn_path, string_path, store = inputs

    code = main(["--hymn-text", str(hymn_path), "--string", str(string_path), "--out", str(tmp_path / "out"), "--llm-store", str(store)])

    assert code == 0


def test_check_json_says_placeholder(inputs, tmp_path):
    hymn_path, string_path, store = inputs

    result = run_slice(hymn_path, string_path, tmp_path / "out", store)

    report = json.loads(result.files["check.json"].read_text(encoding="utf-8"))
    assert report["string_status"] == "placeholder, not cantor-approved"
    assert report["ok"] is True
    assert report["syllables_checked"] == 7


def test_a_bad_hymn_text_file_exits_2(inputs, tmp_path, capsys):
    _, string_path, store = inputs
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")

    code = main(["--hymn-text", str(bad), "--string", str(string_path), "--out", str(tmp_path / "out"), "--llm-store", str(store)])

    assert code == 2
    assert "Traceback" not in capsys.readouterr().err
    with pytest.raises(ValueError):
        run_slice(bad, string_path, tmp_path / "out", store)


def test_a_missing_file_exits_2(inputs, tmp_path, capsys):
    _, string_path, store = inputs

    code = main(["--hymn-text", str(tmp_path / "nope.json"), "--string", str(string_path), "--out", str(tmp_path / "out"), "--llm-store", str(store)])

    assert code == 2
    assert "nope.json" in capsys.readouterr().err


def test_llm_store_defaults_to_the_env_var(inputs, tmp_path, monkeypatch):
    hymn_path, string_path, store = inputs
    monkeypatch.setenv("HYMNSTRING_LLM_STORE", str(store))

    code = main(["--hymn-text", str(hymn_path), "--string", str(string_path), "--out", str(tmp_path / "out")])

    assert code == 0


def test_work_dir_prefers_the_env_var(monkeypatch, tmp_path):
    monkeypatch.setenv("HYMNSTRING_WORK", str(tmp_path / "w"))

    assert work_dir() == tmp_path / "w"


def test_work_dir_without_env_is_the_main_checkout_work_folder(monkeypatch):
    monkeypatch.delenv("HYMNSTRING_WORK", raising=False)
    common = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, check=True
    ).stdout.strip()
    expected = Path(common).parent / "work"

    assert work_dir() == expected
    here = Path(run_module.__file__).resolve().parents[2]
    if here != Path(common).parent:
        assert here not in work_dir().parents


def test_work_dir_falls_back_to_local_work_outside_git(monkeypatch, tmp_path):
    monkeypatch.delenv("HYMNSTRING_WORK", raising=False)
    monkeypatch.setattr(run_module.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("git")))

    assert work_dir() == Path("work")


def test_the_module_runs_from_the_command_line(inputs, tmp_path):
    hymn_path, string_path, store = inputs

    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.slice_a", "--hymn-text", str(hymn_path), "--string", str(string_path),
         "--out", str(tmp_path / "out"), "--llm-store", str(store)],
        capture_output=True, text=True, encoding="utf-8",
    )

    assert done.returncode == 0, done.stderr


# The committed CI fixture: small non-tasbeha text, a placeholder string (lengths and ^/v only).
FIXTURES = Path(__file__).parent.parent / "fixtures" / "slice_a"
FIXTURE_HYMN = FIXTURES / "hymn_text.json"
FIXTURE_STRING = FIXTURES / "string.placeholder.json"

# Word 2 (ⲡⲉ) gets a sung-but-unwritten ⲛ; word 3 (Ⲡⲁⲛⲧⲟⲕⲣⲁⲧⲱⲣ) has a written-but-silent final ⲣ.
FIXTURE_ANSWER = {
    2: {"corrections": [{"sounds": [["p", "e"]], "silent": [], "added": [{"syllable": 0, "position": 1, "letter": "ⲛ"}], "reason": "added letter"}]},
    3: {"corrections": [{"sounds": [["p", "a", "n"], ["t", "o", "k"], ["r", "a"], ["t", "o"]],
                         "silent": [{"syllable": 3, "position": 2, "letter": "ⲣ"}], "added": [], "reason": "silent final ⲣ"}]},
}


def fixture_prepared():
    return prepare(HymnText.model_validate_json(FIXTURE_HYMN.read_text(encoding="utf-8")))


def test_the_fixture_hymn_renders_with_correct_syllables_end_to_end(tmp_path):
    prepared = fixture_prepared()
    record(tmp_path / "llm", FIXTURE_ANSWER, prepared)

    code = main(["--hymn-text", str(FIXTURE_HYMN), "--string", str(FIXTURE_STRING),
                 "--out", str(tmp_path / "out"), "--llm-store", str(tmp_path / "llm")])

    assert code == 0
    report = json.loads((tmp_path / "out" / "check.json").read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["syllables_checked"] == len(prepared.syllables) == 12


def _syllable_lyrics(items):
    """Syllable lyrics (not vowel labels) in reading order, looking inside fast groups, repeats and motifs."""
    found = []
    for item in items:
        if isinstance(item, Note) and isinstance(item.lyric, Syllable):
            found.append(item.lyric)
        elif isinstance(item, Fast):
            found += _syllable_lyrics(tuple(b for b in item.items if isinstance(b, Bead)))
        elif isinstance(item, Bead) and isinstance(item.lyric, Syllable):
            found.append(item.lyric)
        elif isinstance(item, (Repeat, Motif)):
            found += _syllable_lyrics(item.items)
    return found


def test_the_fixture_string_parses_validates_and_has_one_lyric_per_syllable():
    hymn_string = HymnString.model_validate_json(FIXTURE_STRING.read_text(encoding="utf-8"))
    parsed = parse_hymn("\n".join(f"{ph.phrase_id} {ph.direction}: {ph.notation}" for ph in hymn_string.phrases))

    assert validate(parsed) == []
    lyrics = sum(len(_syllable_lyrics(phrase.items)) for phrase in parsed.phrases)
    assert lyrics == len(fixture_prepared().syllables) == 12


def _node(module, payload, env=None):
    done = subprocess.run([sys.executable, "-m", module], input=json.dumps(payload, ensure_ascii=False),
                          capture_output=True, text=True, encoding="utf-8", env=env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def _lyrics(html):
    return re.findall(r'<text[^>]*class="lyric"[^>]*>.*?</text>', html, re.S)


def test_the_chain_runs_as_separate_node_processes_too(tmp_path):
    record(tmp_path / "llm", FIXTURE_ANSWER, fixture_prepared())
    out = tmp_path / "out"
    code = main(["--hymn-text", str(FIXTURE_HYMN), "--string", str(FIXTURE_STRING),
                 "--out", str(out), "--llm-store", str(tmp_path / "llm")])
    assert code == 0
    composed = (out / "page.html").read_text(encoding="utf-8")

    env = {**os.environ, "HYMNSTRING_LLM_STORE": str(tmp_path / "llm")}
    prepared = _node("hymnstring.nodes.text_prep", json.loads(FIXTURE_HYMN.read_text(encoding="utf-8")))
    assert len(prepared["syllables"]) == 12
    assert prepared == json.loads((out / "prepared.json").read_text(encoding="utf-8"))

    sounds = _node("hymnstring.nodes.pronunciation", prepared, env)  # fed text prep's output
    assert len(sounds["syllables"]) == 12
    assert [(f["letter"], f["position"]) for f in sounds["syllables"][7]["added"]] == [("ⲛ", 1)]
    assert [(f["letter"], f["position"]) for f in sounds["syllables"][11]["silent"]] == [("ⲣ", 2)]
    assert sounds == json.loads((out / "sounds.json").read_text(encoding="utf-8"))

    page_path = tmp_path / "separate.html"
    _node("hymnstring.nodes.render", {"string": json.loads(FIXTURE_STRING.read_text(encoding="utf-8")),
                                      "out_path": str(page_path), "report": None, "recording": None, "syllable_times": None})
    separate = page_path.read_text(encoding="utf-8")

    # The render node never sees the text, so the last link is the check: the separate nodes' own
    # prepared text and sounds against the separate page, as run_slice does it.
    check = check_syllables(separate, PreparedText.model_validate(prepared), Sounds.model_validate(sounds))
    assert check.ok, check.problems
    assert check.syllables_checked == 12
    assert _lyrics(separate) and _lyrics(separate) == _lyrics(composed)
