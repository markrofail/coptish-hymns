import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from library_helpers import EXCERPTS, all_at_once, prepared, renamed

from hymnstring.library.__main__ import main

CONTRACTS = Path(__file__).parent.parent / "fixtures/contracts"
DOX = EXCERPTS["doxologies-introduction"]
MARTHA = renamed(DOX, "Ⲙⲁⲣⲓⲁⲙ", "Ⲙⲁⲣⲑⲁ")
# DOX against MARTHA: the one changed word is 2 edits on 6 letters, where 1 is allowed
MARTHA_PAIR = "expected {} verdict different score 1.000 changes 1 spelling_margin none change_margin 1 first change ⲙⲁⲣⲓⲁⲙ -> ⲙⲁⲣⲑⲁ"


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
    (tmp_path / "a-twin.txt").write_text(MARTHA, "utf-8")
    (tmp_path / "a-ten.txt").write_text(EXCERPTS["tenthino"], "utf-8")

    code, out, err = run(capsys, "check", tmp_path)
    lines = out.splitlines()
    assert code == 0 and err == ""
    assert len(lines) == 7
    assert lines[-1] == "6 pairs, 0 wrong"
    assert not any(line.startswith("WRONG") for line in lines)
    assert "a-dox.txt a-twin.txt " + MARTHA_PAIR.format("different") in lines
    variant = next(line for line in lines if line.startswith("a-dox.txt b-dox.txt "))
    assert re.fullmatch(
        r"a-dox\.txt b-dox\.txt expected same verdict same score \d\.\d{3} changes 0 spelling_margin (-\d+|0) change_margin none",
        variant,
    )
    for line in lines[:-1]:
        assert re.fullmatch(r"(WRONG )?\S+ \S+ expected \w+ verdict \w+ score \d\.\d{3} changes \d+ .*", line)
        change = re.search(r" first change (.*) -> (.*)$", line)
        assert change is None or all(len(side) <= 40 for side in change.groups())


def test_check_marks_a_wrong_pair(tmp_path, capsys):
    # labelled the same hymn, but Ⲙⲁⲣⲓⲁⲙ became Ⲙⲁⲣⲑⲁ
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(MARTHA, "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0 and err == ""
    assert out.splitlines() == ["WRONG a-dox.txt b-dox.txt " + MARTHA_PAIR.format("same"), "1 pairs, 1 wrong"]


def test_check_truncates_a_long_word_change(tmp_path, capsys):
    # No word of one is close to a word of the other, so the whole text is one word change: 50 letters each side,
    # 50 edits where 1 + 50 // 8 = 7 are allowed. Each side is cut to 39 letters and an ellipsis.
    (tmp_path / "p-one.txt").write_text(" ".join(["ⲁⲃⲁⲃⲁⲃⲁⲃⲁⲃ"] * 5), "utf-8")
    (tmp_path / "q-two.txt").write_text(" ".join(["ⲟⲡⲟⲡⲟⲡⲟⲡⲟⲡ"] * 5), "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0 and err == ""
    assert out.splitlines() == [
        "p-one.txt q-two.txt expected different verdict different score 1.000 changes 1 spelling_margin none"
        " change_margin 43 first change " + "ⲁⲃ" * 19 + "ⲁ…" + " -> " + "ⲟⲡ" * 19 + "ⲟ…",
        "1 pairs, 0 wrong",
    ]


def test_check_reports_a_refused_file_and_leaves_it_out(tmp_path, capsys):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "c-bad.txt").write_text("Ⲁ̅ⲃ̅ⲅ̅ⲇ̅ⲉ̅ⲍ̅", "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0
    assert out.splitlines()[-1] == "1 pairs, 0 wrong"
    assert "c-bad.txt" in err and "c-bad.txt" not in out


@pytest.mark.parametrize("content", ["", "  \n \n"])
def test_check_leaves_out_an_empty_file(tmp_path, capsys, content):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "c-empty.txt").write_text(content, "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0
    assert out.splitlines()[-1] == "1 pairs, 0 wrong"
    assert "c-empty.txt" in err and "c-empty.txt" not in out
    assert "Traceback" not in out + err


def test_check_leaves_out_a_file_with_no_label(tmp_path, capsys):
    (tmp_path / "a-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "b-dox.txt").write_text(DOX, "utf-8")
    (tmp_path / "dox.txt").write_text(DOX, "utf-8")
    code, out, err = run(capsys, "check", tmp_path)
    assert code == 0
    # identical texts: nothing changed, so no margins
    assert out.splitlines() == [
        "a-dox.txt b-dox.txt expected same verdict same score 1.000 changes 0 spelling_margin none change_margin none",
        "1 pairs, 0 wrong",
    ]
    assert len(err.splitlines()) == 1 and str(tmp_path / "dox.txt") in err and "'-'" in err


def _refused(path: Path) -> None:
    """Rewrites a stored or given text.json so its first line holds an abbreviation that isn't in the table."""
    stored = json.loads(path.read_text("utf-8"))
    stored["lines"][0]["text"] = "Ⲁ̅ⲃ̅ⲅ̅"
    path.write_text(json.dumps(stored, ensure_ascii=False), "utf-8")


@pytest.mark.parametrize(
    "case", ["missing", "not_json", "wrong_contract", "refused_text", "corrupt_entry", "refused_stored_text"]
)
def test_errors_exit_2_with_one_line(tmp_path, capsys, case):
    library = tmp_path / "lib"
    text = write_text_json(tmp_path / "t.json", DOX)
    named = {"corrupt_entry": "entry.json", "refused_stored_text": "text.json"}
    if case == "missing":
        given = tmp_path / "nope.json"
    elif case == "not_json":
        given = tmp_path / "bad.json"
        given.write_text("{nope", "utf-8")
    elif case == "wrong_contract":
        given = CONTRACTS / "hymn_string.json"
    elif case == "refused_text":
        given = write_text_json(tmp_path / "refused.json", DOX)
        _refused(given)
    else:
        run(capsys, "add-string", "--library", library, "--text", text, "--string", CONTRACTS / "hymn_string.json")
        folder = next(library.iterdir())
        if case == "corrupt_entry":
            folder.joinpath("entry.json").write_text("{", "utf-8")
        else:
            _refused(folder / "text.json")
        given = text
    code, out, err = run(capsys, "lookup", "--library", library, "--text", given)
    assert code == 2
    assert out == ""
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert named.get(case, given.name) in err


@pytest.mark.skipif(os.name != "posix" or os.geteuid() == 0, reason="needs a folder this user can't write to")
def test_an_unwritable_library_exits_2_with_one_line(tmp_path, capsys):
    library = tmp_path / "locked"
    library.mkdir()
    text = write_text_json(tmp_path / "t.json", DOX)
    library.chmod(0o500)
    try:
        code, out, err = run(capsys, "add-string", "--library", library, "--text", text, "--string", CONTRACTS / "hymn_string.json")
    finally:
        library.chmod(0o700)
    assert (code, out) == (2, "")
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err and str(library) in err


def test_a_library_that_is_a_file_exits_2_with_one_line(tmp_path, capsys):
    library = tmp_path / "afile"
    library.write_text("not a folder", "utf-8")
    text = write_text_json(tmp_path / "t.json", DOX)
    code, out, err = run(capsys, "add-string", "--library", library, "--text", text, "--string", CONTRACTS / "hymn_string.json")
    assert (code, out) == (2, "")
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err and str(library) in err


def test_runs_as_a_module(tmp_path):
    text = write_text_json(tmp_path / "t.json", DOX)
    env = {**os.environ, "HYMNSTRING_LIBRARY": str(tmp_path / "lib")}
    done = subprocess.run(
        [sys.executable, "-m", "hymnstring.library", "lookup", "--text", str(text)],
        env=env, capture_output=True, text=True, cwd=Path(__file__).parent.parent,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) is None
