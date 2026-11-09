import json
from types import SimpleNamespace

import pytest

from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.llm import config

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}, "required": ["a"]}


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class FakeClient:
    def __init__(self, text='{"a": "ⲁ"}', stop_reason="end_turn"):
        self.calls = []
        self.message = SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking="hmm"),
                SimpleNamespace(type="text", text=text),
            ],
            stop_reason=stop_reason,
            model=config.MODEL,
            usage={"input_tokens": 3, "output_tokens": 4},
        )
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.calls.append(kwargs)
        return FakeStream(self.message)


def recorder(tmp_path, client=None, mode="record"):
    return Recorder(tmp_path, mode=mode, client=client)


def test_replay_miss_names_the_file(tmp_path):
    with pytest.raises(ReplayMiss) as err:
        recorder(tmp_path, mode="replay").ask_json("greet", "s", "u", SCHEMA)
    assert "greet-" in str(err.value)
    assert "HYMNSTRING_LLM=record" in str(err.value)


def test_mode_defaults_to_environment_then_replay(tmp_path, monkeypatch):
    assert Recorder(tmp_path).mode == "replay"
    monkeypatch.setenv("HYMNSTRING_LLM", "record")
    assert Recorder(tmp_path).mode == "record"


def test_record_then_replay_without_client(tmp_path):
    client = FakeClient()
    first = recorder(tmp_path, client).ask_json("greet", "s", "u", SCHEMA)
    assert first == {"a": "ⲁ"}
    files = list(tmp_path.glob("greet-*.json"))
    assert len(files) == 1
    assert "ⲁ" in files[0].read_text(encoding="utf-8")
    assert files[0].read_text(encoding="utf-8").endswith("\n")

    again = recorder(tmp_path, mode="replay").ask_json("greet", "s", "u", SCHEMA)
    assert again == first
    assert len(client.calls) == 1


def test_recording_directory_is_created(tmp_path):
    store = tmp_path / "a" / "b"
    Recorder(store, mode="record", client=FakeClient()).ask_json("n", "s", "u", SCHEMA)
    assert len(list(store.glob("n-*.json"))) == 1


def test_key_changes_with_each_input_and_ignores_dict_order(tmp_path, monkeypatch):
    r = recorder(tmp_path)
    base = r.key("s", "u", SCHEMA)
    assert r.key("s2", "u", SCHEMA) != base
    assert r.key("s", "u2", SCHEMA) != base
    assert r.key("s", "u", {"type": "object"}) != base
    reordered = dict(reversed(list(SCHEMA.items())))
    assert r.key("s", "u", reordered) == base
    for attr, value in [("MODEL", "other"), ("EFFORT", "low"), ("MAX_TOKENS", 5)]:
        monkeypatch.setattr(config, attr, value)
        assert r.key("s", "u", SCHEMA) != base
        monkeypatch.undo()


def test_request_shape(tmp_path):
    client = FakeClient()
    recorder(tmp_path, client).ask_json("greet", "sys", "usr", SCHEMA)
    (call,) = client.calls
    assert call["model"] == "claude-opus-5-5"
    assert call["max_tokens"] == 32000
    assert call["output_config"] == {
        "effort": "high",
        "format": {"type": "json_schema", "schema": SCHEMA},
    }
    assert call["fallbacks"] == "default"
    assert call["betas"] == ["server-side-fallback-2026-07-01"]
    assert call["thinking"] == {"type": "adaptive"}
    assert call["system"] == "sys"
    assert call["messages"] == [{"role": "user", "content": "usr"}]
    for banned in ("temperature", "top_p", "top_k"):
        assert banned not in call


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_bad_stop_reason_raises_and_saves_nothing(tmp_path, stop):
    with pytest.raises(LLMError, match=stop):
        recorder(tmp_path, FakeClient(stop_reason=stop)).ask_json("n", "s", "u", SCHEMA)
    assert list(tmp_path.glob("*.json")) == []


def test_replay_never_builds_a_client(tmp_path):
    # The conftest guard fails the test if anthropic.Anthropic is constructed.
    with pytest.raises(ReplayMiss):
        Recorder(tmp_path).ask_json("n", "s", "u", SCHEMA)


def test_record_without_client_builds_one_lazily(tmp_path, monkeypatch):
    import anthropic

    built = []
    client = FakeClient()
    monkeypatch.setattr(anthropic, "Anthropic", lambda: built.append(1) or client)
    r = Recorder(tmp_path, mode="record")
    assert built == []
    r.ask_json("n", "s", "u", SCHEMA)
    assert built == [1]


def test_recording_holds_no_secrets(tmp_path):
    recorder(tmp_path, FakeClient()).ask_json("n", "s", "u", SCHEMA)
    text = next(tmp_path.glob("n-*.json")).read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY" not in text
    assert "sk-ant" not in text


def test_unknown_mode_is_refused(tmp_path):
    with pytest.raises(ValueError, match="replay or record"):
        Recorder(tmp_path, mode="live")


@pytest.mark.parametrize("text", ["", "not json {"])
def test_answer_that_is_not_json_raises_and_saves_nothing(tmp_path, text):
    with pytest.raises(LLMError, match="not valid JSON"):
        recorder(tmp_path, FakeClient(text=text)).ask_json("n", "s", "u", SCHEMA)
    assert list(tmp_path.glob("*.json")) == []
