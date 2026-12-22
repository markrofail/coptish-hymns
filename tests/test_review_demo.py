import json
import subprocess
import sys
import wave
from pathlib import Path

from hymnstring.contracts import RenderInput
from hymnstring.contracts.text import PreparedText
from hymnstring.library import Library

ROOT = Path(__file__).parent.parent


def run_demo(out, *extra):
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.review", "demo", "--out", str(out), *extra],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
    )


def test_demo_writes_only_under_out_and_a_valid_render_input(tmp_path):
    out = tmp_path / "session"
    before = {p for p in tmp_path.rglob("*")}
    done = run_demo(out)
    assert done.returncode == 0, done.stderr
    written = {p for p in tmp_path.rglob("*")} - before
    assert all(out == p or out in p.parents for p in written)
    assert (out / "string.wav").is_file() and (out / "library").is_dir() and not any((out / "library").iterdir())
    with wave.open(str(out / "string.wav"), "rb") as wav:
        assert wav.getnframes() > 0
    given = RenderInput.model_validate_json((out / "render_input.json").read_text("utf-8"))
    assert given.recording.path == str(out / "string.wav")
    assert given.syllable_times is not None and len(given.syllable_times.syllables) == 5
    assert [p.passed for p in given.report.phrases] == [False]  # one failed phrase to see flagged
    assert Path(given.out_path).parent == out
    text = PreparedText.model_validate_json((out / "prepared_text.json").read_text("utf-8"))
    assert Library(out / "library").lookup(text) is None  # the fingerprint is one the library accepts


def test_demo_prints_the_exact_serve_command(tmp_path):
    out = tmp_path / "session"
    done = run_demo(out)
    line = next(l for l in done.stdout.splitlines() if "hymnstring.review" in l)
    assert f"--in {out / 'render_input.json'}" in line
    assert f"--text {out / 'prepared_text.json'}" in line
    assert f"--library {out / 'library'}" in line


def test_demo_serve_command_is_full_and_shell_quoted(tmp_path):
    import shlex

    out = tmp_path / "my session"
    done = run_demo(out)
    line = next(l for l in done.stdout.splitlines() if "hymnstring.review" in l)
    words = shlex.split(line)
    assert words[0] == sys.executable
    assert words[words.index("--in") + 1] == str(out / "render_input.json")
    assert words[words.index("--library") + 1] == str(out / "library")
