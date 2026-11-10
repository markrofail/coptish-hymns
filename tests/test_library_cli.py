import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from hymnstring.library.__main__ import main
from tests.library_helpers import EXCERPTS, all_at_once, prepared, renamed

CONTRACTS = Path(__file__).parent.parent / "fixtures/contracts"
DOX = EXCERPTS["doxologies-introduction"]


def write_text_json(path: Path, raw: str) -> Path:
    path.write_text(prepared(raw).model_dump_json(), "utf-8")
    return path


def run(capsys, *argv):
    code = main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_round_trip(tmp_path, capsys):
    library = tmp_path / "lib"
    original = write_text_json(tmp_path / "original.json", DOX)
    variant = write_text_json(tmp_path / "variant.json", all_at_once(DOX))
    string = CONTRACTS / "hymn_string.json"

    code, added, _ = run(capsys, "add-string", "--library", library, "--text", original, "--string", string)
    assert code == 0
    code, found, _ = run(capsys, "lookup", "--library", library, "--text", variant)
    assert code == 0
    assert found == added
    assert json.loads(found)["strings"]
    assert found.endswith("}\n")


def test_lookup_in_an_empty_library_prints_null(tmp_path, capsys):
    text = write_text_json(tmp_path / "t.json", DOX)
    assert run(capsys, "lookup", "--library", tmp_path / "none", "--text", text) == (0, "null\n", "")


def test_add_correction_is_stored_under_the_fingerprint(tmp_path, capsys):
    library = tmp_path / "lib"
    text = write_text_json(tmp_path / "t.json", DOX)
    code, out, _ = run(
        capsys, "add-correction", "--library", library, "--text", text,
        "--correction", CONTRACTS / "review_record.json",
    )
    assert code == 0
    entry = json.loads(out)
    assert len(entry["corrections"]) == 1
    assert entry["corrections"][0]["fingerprint"] == entry["fingerprint"]
    assert (library / entry["fingerprint"].removeprefix("sha256:") / "entry.json").is_file()


def test_check_compares_every_pair(tmp_path, capsys):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(all_at_once(DOX), "utf-8")
    (tmp_path / "a-twin.txt").write_text(renamed(DOX, "Ⲙⲁⲣⲓⲁⲙ", "Ⲙⲁⲣⲑⲁ"), "utf-8")
    (tmp_path / "a-ten.txt").write_text(EXCERPTS["tenthino"], "utf-8")

    code, out, err = run(capsys, "check", tmp_path)
    lines = out.splitlines()
    print("\n".join(lines))
    assert code == 0 and err == ""
    assert len(lines) == 7
    assert lines[-1] == "6 pairs, 0 wrong"
    first = next(line for line in lines if "a-dox.txt" in line and "b-dox.txt" in line)
    assert "same" in first


def test_check_reports_a_refused_file_and_leaves_it_out(tmp_path, capsys):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "c-bad.txt").write_text("Ⲁ̅ⲃ̅ⲅ̅ⲇ̅ⲉ̅ⲍ̅", "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0
    assert out.splitlines()[-1] == "1 pairs, 0 wrong"
    assert "c-bad.txt" in out + err


@pytest.mark.parametrize("content", ["", "  \n \n"])
def test_check_leaves_out_an_empty_file(tmp_path, capsys, content):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "c-empty.txt").write_text(content, "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0
    assert out.splitlines()[-1] == "1 pairs, 0 wrong"
    assert "c-empty.txt" in out + err
    assert "Traceback" not in out + err


@pytest.mark.parametrize("case", ["missing", "not_json", "wrong_contract", "corrupt_entry"])
def test_errors_exit_2_with_one_line(tmp_path, capsys, case):
    library = tmp_path / "lib"
    text = write_text_json(tmp_path / "t.json", DOX)
    if case == "missing":
        given = tmp_path / "nope.json"
    elif case == "not_json":
        given = tmp_path / "bad.json"
        given.write_text("{nope", "utf-8")
    elif case == "wrong_contract":
        given = CONTRACTS / "hymn_string.json"
    else:
        run(capsys, "add-string", "--library", library, "--text", text, "--string", CONTRACTS / "hymn_string.json")
        next(library.iterdir()).joinpath("entry.json").write_text("{", "utf-8")
        given = text
    code, out, err = run(capsys, "lookup", "--library", library, "--text", given)
    assert code == 2
    assert out == ""
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert (given.name if case != "corrupt_entry" else "entry.json") in err


def test_runs_as_a_module(tmp_path):
    text = write_text_json(tmp_path / "t.json", DOX)
    env = {**os.environ, "HYMNSTRING_LIBRARY": str(tmp_path / "lib")}
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.library", "lookup", "--text", str(text)],
        env=env, capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) is None
