import json
import os
import subprocess
import sys

from test_pronounce import ANSWER, TEXT, record


def run_node(store, *, env_extra=None):
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    env.update(HYMNSTRING_LLM="replay", HYMNSTRING_LLM_STORE=str(store), **(env_extra or {}))
    return subprocess.run(
        [sys.executable, "-m", "hymnstring.nodes.pronunciation"],
        input=TEXT.model_dump_json(),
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
    assert "ANTHROPIC_API_KEY" in done.stderr
    assert "Traceback" not in done.stderr
