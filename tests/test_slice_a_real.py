"""Slice A on the real hymn from the work folder. Opt-in: nothing from work/ is ever committed."""

import os

import pytest

from hymnstring.harness import ContractError
from hymnstring.slice_a import run_slice, work_dir

NAME = "doxologies-conclusion"
SYLLABLES = 158


def test_the_real_hymn_renders_with_correct_syllables(tmp_path):
    if os.environ.get("HYMNSTRING_REAL") != "1":
        pytest.skip("opt-in: set HYMNSTRING_REAL=1")
    work = work_dir()
    hymn_text = work / "hymns" / NAME / "hymn_text.json"
    store = work / "llm"
    string = work / "slice-a" / NAME / "string.placeholder.json"
    for needed in (hymn_text, store, string):
        if not needed.exists():
            pytest.skip(f"missing {needed}")
    try:
        result = run_slice(hymn_text, string, tmp_path, store)
    except (ContractError, ValueError) as error:
        pytest.fail(f"the slice stopped (replay only, nothing was recorded): {error}")
    assert result.check.ok, result.check.problems
    assert result.check.syllables_checked == SYLLABLES
