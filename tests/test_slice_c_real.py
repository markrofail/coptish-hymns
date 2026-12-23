"""The Conclusion of the Doxologies through Slice C's command on the real recording. Opt-in: it needs
HYMNSTRING_REAL=1 and the owner's recording, text and recorded answers under work/. It never calls Claude."""

import json
import os
import shutil
from pathlib import Path

import pytest

from hymnstring.slice_a.run import work_dir
from hymnstring.slice_c import command

WORK = work_dir()
AUDIO = WORK / "recordings/ibrahim-ayad-doxologies-conclusion-annual.mp3"
TEXT = WORK / "hymns/doxologies-conclusion/hymn_text.json"
STORE = WORK / "llm"
FOLDER = WORK / "slice-c/doxologies-conclusion"


@pytest.fixture(autouse=True)
def real_only(monkeypatch):
    if os.environ.get("HYMNSTRING_REAL") != "1":
        pytest.skip("set HYMNSTRING_REAL=1 to run the Conclusion through the real chain")
    for path in (AUDIO, TEXT, STORE):
        if not path.exists():
            pytest.skip(f"missing {path}")
    monkeypatch.delenv("HYMNSTRING_LLM", raising=False)


def _summary(out: Path, interpreter: str) -> dict:
    return json.loads((out / interpreter / "summary.json").read_text(encoding="utf-8"))


def test_the_conclusion_runs_with_the_baseline(tmp_path):
    code = command.main(["--audio", str(AUDIO), "--text", str(TEXT), "--out", str(tmp_path / "out"),
                         "--store", str(STORE), "--interpreter", "baseline"])
    assert code == 0
    summary = _summary(tmp_path / "out", "baseline")
    assert len(summary["phrases"]) == 16
    assert summary["syllable_check"]["syllables_checked"] == 158
    assert summary["syllable_check"]["ok"]
    assert summary["every_phrase_passes_or_is_flagged"]
    assert any(start > 99 for start, _ in summary["catch_all"])


def test_the_conclusion_replays_with_claude(tmp_path):
    if not FOLDER.exists():
        pytest.skip(f"missing {FOLDER}: R1 not recorded yet")
    out = tmp_path / "out"
    shutil.copytree(FOLDER, out, ignore=shutil.ignore_patterns("baseline", "claude", "runs.jsonl"))
    command.main(["--audio", str(AUDIO), "--text", str(TEXT), "--out", str(out), "--store", str(STORE),
                  "--interpreter", "claude"])
    summary = _summary(out, "claude")
    if summary["status"] == "unrecorded":
        pytest.skip("R1 not recorded yet")
    assert summary["status"] == "done"
    assert summary["live_calls"] == 0
