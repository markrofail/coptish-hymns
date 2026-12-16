import json
import os
import subprocess
import sys

from pronounce_helpers import ANSWER, TEXT, record

from hymnstring.contracts import PreparedText


def run_node(store, text=TEXT, llm="replay"):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env.update(HYMNSTRING_LLM=llm, HYMNSTRING_LLM_STORE=str(store))
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.pronunciation"],
        input=text.model_dump_json(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )


def test_the_node_replays_from_the_store_it_is_given(tmp_path):
    record(tmp_path / "llm", ANSWER)

    done = run_node(tmp_path / "llm")

    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert [s["romanised"] for s in result["syllables"]][2:5] == ["a", "bra", "a"]


def test_a_missing_recording_exits_2_naming_what_to_record(tmp_path):
    done = run_node(tmp_path / "empty")

    assert done.returncode == 2
    assert "HYMNSTRING_LLM=record" in done.stderr
    assert "Claude Code signed in" in done.stderr
    assert "Traceback" not in done.stderr


def test_old_bohairic_exits_2_naming_the_tradition(tmp_path):
    old = PreparedText.model_validate({**TEXT.model_dump(mode="json"), "tradition": "old_bohairic"})

    done = run_node(tmp_path, old)

    assert done.returncode == 2
    assert "old_bohairic" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_recorded_answer_that_does_not_hold_up_exits_2_naming_the_problem(tmp_path):
    record(tmp_path, {1: {"corrections": [{**ANSWER[1]["corrections"][0], "reason": ""}]}})

    done = run_node(tmp_path)

    assert done.returncode == 2
    assert "reason is empty" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_bad_llm_setting_exits_2(tmp_path):
    done = run_node(tmp_path, llm="bogus")

    assert done.returncode == 2
    assert "bogus" in done.stderr
    assert "Traceback" not in done.stderr


def test_a_recording_with_an_empty_syllable_exits_2_naming_the_word_and_the_file(tmp_path):
    bad = {1: {"corrections": [{**ANSWER[1]["corrections"][0], "sounds": [["a"], [], ["a"]]}]}}
    record(tmp_path, bad)

    done = run_node(tmp_path)

    assert done.returncode == 2
    assert "ⲁⲃⲣⲁⲁⲙ" in done.stderr
    assert "syllable 1 has no sounds" in done.stderr
    assert "delete it and rerun with HYMNSTRING_LLM=record" in done.stderr
    assert "Traceback" not in done.stderr
