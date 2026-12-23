import hashlib
import json
import subprocess
import threading
from pathlib import Path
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
    def __init__(self, text='{"a": "ⲁ"}', stop_reason="end_turn", raises=None):
        self.calls = []
        self.raises = raises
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
        if self.raises:
            raise self.raises
        return FakeStream(self.message)


@pytest.fixture(autouse=True)
def api_backend(monkeypatch):
    """The tests with a fake API client exercise the API path; the Claude Code tests switch it back."""
    monkeypatch.setattr(config, "BACKEND", "api")


def recorder(tmp_path, client=None, mode="record"):
    return Recorder(tmp_path, mode=mode, client=client)


def test_replay_miss_names_the_file(tmp_path):
    with pytest.raises(ReplayMiss) as err:
        recorder(tmp_path, mode="replay").ask_json("greet", "s", "u", SCHEMA)
    assert "greet-" in str(err.value)
    assert str(tmp_path) in str(err.value)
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
    assert call["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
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
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: built.append(kw) or client)
    r = Recorder(tmp_path, mode="record")
    assert built == []
    r.ask_json("n", "s", "u", SCHEMA)
    assert built == [{"max_retries": 5}]


def test_recording_holds_no_secrets(tmp_path):
    recorder(tmp_path, FakeClient()).ask_json("n", "s", "u", SCHEMA)
    text = next(tmp_path.glob("n-*.json")).read_text(encoding="utf-8")
    assert "ANTHROPIC_API_KEY" not in text
    assert "sk-ant" not in text
    assert json.loads(text)["response"]["backend"] == "api"


def test_unknown_mode_is_refused(tmp_path):
    with pytest.raises(ValueError, match="replay or record"):
        Recorder(tmp_path, mode="live")


@pytest.mark.parametrize("text", ["", "not json {"])
def test_answer_that_is_not_json_raises_and_saves_nothing(tmp_path, text):
    with pytest.raises(LLMError, match="not valid JSON"):
        recorder(tmp_path, FakeClient(text=text)).ask_json("n", "s", "u", SCHEMA)
    assert list(tmp_path.glob("*.json")) == []


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def test_record_mode_returns_an_existing_recording_and_makes_no_call(tmp_path):
    first = FakeClient(text='{"a": "one"}')
    recorder(tmp_path, first).ask_json("n", "s", "u", SCHEMA)
    second = FakeClient(text='{"a": "two"}')
    assert recorder(tmp_path, second).ask_json("n", "s", "u", SCHEMA) == {"a": "one"}
    assert second.calls == []
    assert "one" in next(tmp_path.glob("n-*.json")).read_text(encoding="utf-8")


def test_a_recording_holds_hashes_not_the_system_and_schema_and_the_key_is_unchanged(tmp_path):
    recorder(tmp_path, FakeClient()).ask_json("n", "my system", "my user", SCHEMA)
    (path,) = tmp_path.glob("n-*.json")
    saved = json.loads(path.read_text(encoding="utf-8"))
    request = saved["request"]
    assert request["system_sha256"] == sha("my system")
    assert request["schema_sha256"] == sha(SCHEMA)
    assert "system" not in request and "schema" not in request
    assert request["user"] == "my user"
    assert {request["model"], request["effort"], request["max_tokens"]} == {config.MODEL, config.EFFORT, config.MAX_TOKENS}
    full = {
        "model": config.MODEL,
        "effort": config.EFFORT,
        "max_tokens": config.MAX_TOKENS,
        "system": "my system",
        "user": "my user",
        "schema": SCHEMA,
    }
    expected = sha(full)
    assert saved["key"] == expected
    assert Recorder(tmp_path, mode="replay").key("my system", "my user", SCHEMA) == expected
    assert path.name == f"n-{expected[:16]}.json"


def test_threads_asking_at_once_build_one_client(tmp_path, monkeypatch):
    import time

    import anthropic

    built = []
    client = FakeClient()

    def slow_build(**kwargs):
        built.append(kwargs)
        time.sleep(0.05)
        return client

    monkeypatch.setattr(anthropic, "Anthropic", slow_build)
    r = Recorder(tmp_path, mode="record")
    start = threading.Barrier(8)
    errors = []

    def go(i):
        try:
            start.wait()
            r.ask_json("n", "s", f"u{i}", SCHEMA)
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert len(built) == 1
    assert len(client.calls) == 8


def refuse(answer):
    raise LLMError("word 'x': not good")


def test_a_refused_answer_in_record_mode_saves_nothing_and_re_raises(tmp_path):
    client = FakeClient()
    with pytest.raises(LLMError, match="not good"):
        recorder(tmp_path, client).ask_json("n", "s", "u", SCHEMA, check=refuse)
    assert len(client.calls) == 1
    assert list(tmp_path.glob("*.json")) == []


def test_a_checked_answer_is_saved_and_the_check_sees_the_parsed_answer(tmp_path):
    seen = []
    got = recorder(tmp_path, FakeClient()).ask_json("n", "s", "u", SCHEMA, check=seen.append)
    assert seen == [{"a": "ⲁ"}] and got == {"a": "ⲁ"}
    assert len(list(tmp_path.glob("n-*.json"))) == 1


@pytest.mark.parametrize("mode", ["replay", "record"])
def test_a_stored_recording_that_fails_its_check_names_the_file_and_what_to_do(tmp_path, mode):
    recorder(tmp_path, FakeClient()).ask_json("n", "s", "u", SCHEMA)
    (path,) = tmp_path.glob("n-*.json")
    client = FakeClient()
    with pytest.raises(LLMError) as error:
        recorder(tmp_path, client, mode=mode).ask_json("n", "s", "u", SCHEMA, check=refuse)
    message = str(error.value)
    assert str(path.resolve()) in message
    assert "delete it and rerun with HYMNSTRING_LLM=record to ask again" in message
    assert "not good" in message
    assert client.calls == [] and path.exists()


def test_a_check_that_passes_leaves_a_stored_recording_alone(tmp_path):
    recorder(tmp_path, FakeClient()).ask_json("n", "s", "u", SCHEMA)
    assert recorder(tmp_path, mode="replay").ask_json("n", "s", "u", SCHEMA, check=lambda a: None) == {"a": "ⲁ"}


def test_an_sdk_error_becomes_an_llm_error_without_the_request_headers(tmp_path):
    import anthropic
    import httpx2

    request = httpx2.Request("POST", "https://api.example/v1", headers={"x-api-key": "sk-ant-secret"})
    client = FakeClient(raises=anthropic.APIConnectionError(message="Connection error.", request=request))
    with pytest.raises(LLMError) as error:
        recorder(tmp_path, client).ask_json("n", "s", "u", SCHEMA)
    assert "Connection error." in str(error.value)
    assert "sk-ant" not in str(error.value)
    assert list(tmp_path.glob("*.json")) == []


GOOD = {
    "is_error": False,
    "subtype": "success",
    "structured_output": {"greeting": "hi"},
    "result": "...",
    "stop_reason": "tool_use",
    "usage": {"input_tokens": 2},
    "modelUsage": {"claude-opus-5-5": {}},
    "total_cost_usd": 0.01,
}


class FakeRun:
    def __init__(self, stdout=None, returncode=0, stderr="", raises=None):
        self.stdout = json.dumps(GOOD) if stdout is None else stdout
        self.returncode, self.stderr, self.raises = returncode, stderr, raises
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, self.stderr)


@pytest.fixture
def claude_code(monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "claude_code")


def test_claude_code_command_is_minimal(tmp_path, monkeypatch, claude_code):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.setenv(name, "dummy")
    run = FakeRun()
    Recorder(tmp_path / "store", mode="record", run=run).ask_json("n", "my system", "my user", SCHEMA)
    ((argv, kwargs),) = run.calls
    assert argv[0] == config.CLAUDE_BIN
    for flag in ("-p", "--safe-mode", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
        assert flag in argv
    pairs = set(zip(argv, argv[1:]))
    for pair in [
        ("--tools", ""),
        ("--model", config.MODEL),
        ("--effort", config.EFFORT),
        ("--system-prompt", "my system"),
        ("--output-format", "json"),
    ]:
        assert pair in pairs
    (schema_text,) = [b for a, b in zip(argv, argv[1:]) if a == "--json-schema"]
    assert json.loads(schema_text) == SCHEMA
    assert kwargs["input"] == "my user"
    assert kwargs["encoding"] == "utf-8"
    assert not {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"} & set(kwargs["env"])
    assert kwargs["cwd"] not in (str(tmp_path), str(Path.cwd()))
    assert kwargs["timeout"] == config.CLAUDE_TIMEOUT_S


def test_claude_code_answer_is_recorded(tmp_path, claude_code):
    got = Recorder(tmp_path, mode="record", run=FakeRun()).ask_json("n", "s", "u", SCHEMA)
    assert got == {"greeting": "hi"}
    (path,) = tmp_path.glob("n-*.json")
    text = path.read_text(encoding="utf-8")
    response = json.loads(text)["response"]
    assert response["backend"] == "claude_code"
    assert response["model"] == "claude-opus-5-5"
    assert json.loads(response["text"]) == {"greeting": "hi"}
    assert response["cost_estimate_usd"] == 0.01
    assert "ANTHROPIC_API_KEY" not in text and "sk-ant" not in text


@pytest.mark.parametrize(
    "run, message",
    [
        (FakeRun(returncode=1, stderr="boom"), "boom"),
        (FakeRun(stdout=json.dumps({**GOOD, "is_error": True, "result": "Claude usage limit reached"})), "usage limit"),
        (FakeRun(stdout="not json"), "not JSON"),
        (FakeRun(stdout=json.dumps({k: v for k, v in GOOD.items() if k != "structured_output"})), "structured_output"),
        (
            FakeRun(
                returncode=1,
                stderr="[claude-code:x] {}",
                stdout=json.dumps({"is_error": True, "subtype": "success", "result": "Claude usage limit reached"}),
            ),
            "usage limit",
        ),
        (FakeRun(raises=FileNotFoundError("claude")), "claude"),
        (FakeRun(raises=PermissionError("claude")), "could not be run"),
        (FakeRun(raises=subprocess.TimeoutExpired("claude", 1)), "timed out"),
    ],
)
def test_claude_code_failures_raise_and_save_nothing(tmp_path, claude_code, run, message):
    with pytest.raises(LLMError, match=message):
        Recorder(tmp_path, mode="record", run=run).ask_json("n", "s", "u", SCHEMA)
    assert list(tmp_path.glob("*.json")) == []


def test_key_is_the_same_for_both_backends(tmp_path, monkeypatch):
    keys = []
    for backend in ("api", "claude_code"):
        monkeypatch.setattr(config, "BACKEND", backend)
        keys.append(Recorder(tmp_path).key("s", "u", SCHEMA))
    assert keys[0] == keys[1]


def test_unknown_backend_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKEND", "web")
    with pytest.raises(ValueError, match="claude_code.*api"):
        Recorder(tmp_path)


def test_default_runner_is_guarded(tmp_path, claude_code):
    with pytest.raises(pytest.fail.Exception):
        Recorder(tmp_path, mode="record").ask_json("n", "s", "u", SCHEMA)


class DyingFile:
    """A file that dies after writing a few characters, as a kill during the write would leave it."""

    def __init__(self, real):
        self.real = real

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.real.close()
        return False

    def write(self, text):
        self.real.write(text[:10])
        self.real.flush()
        raise OSError("killed during the write")


def test_a_write_that_dies_leaves_no_truncated_recording(tmp_path, claude_code, monkeypatch):
    """Recordings are written whole or not at all (a temporary file in the same directory, then a rename): a
    recording already at the path is never left truncated, and a call whose write died is asked again."""
    import os
    from hymnstring.llm import client
    recorder = Recorder(tmp_path, mode="record", run=None)
    path = tmp_path / f"n-{recorder.key('s', 'u', SCHEMA)[:16]}.json"
    whole = json.dumps({"key": "k", "response": {"text": json.dumps({"greeting": "earlier"})}})
    good = FakeRun()

    def racing(argv, **kwargs):  # another worker finishes the same call while this one waits
        path.write_text(whole, encoding="utf-8")
        return good(argv, **kwargs)

    real_fdopen = os.fdopen
    monkeypatch.setattr(client.os, "fdopen", lambda fd, *a, **kw: DyingFile(real_fdopen(fd, *a, **kw)))
    with pytest.raises(OSError, match="killed"):
        Recorder(tmp_path, mode="record", run=racing).ask_json("n", "s", "u", SCHEMA)
    assert path.read_text(encoding="utf-8") == whole
    assert [p.name for p in tmp_path.iterdir()] == [path.name]  # no temporary file left behind

    path.unlink()
    with pytest.raises(OSError, match="killed"):
        Recorder(tmp_path, mode="record", run=FakeRun()).ask_json("n", "s", "u", SCHEMA)
    assert list(tmp_path.iterdir()) == []  # nothing half-written: replay misses, and a record run asks again
    with pytest.raises(ReplayMiss):
        Recorder(tmp_path, mode="replay").ask_json("n", "s", "u", SCHEMA)


def test_a_recording_is_renamed_into_place(tmp_path, claude_code, monkeypatch):
    import os
    from hymnstring.llm import client
    moves = []
    real_replace = os.replace

    def spy(src, dst):
        moves.append((Path(src).parent, Path(dst)))
        return real_replace(src, dst)

    monkeypatch.setattr(client.os, "replace", spy)
    got = Recorder(tmp_path, mode="record", run=FakeRun()).ask_json("n", "s", "u", SCHEMA)
    (path,) = tmp_path.glob("n-*.json")
    assert moves == [(tmp_path, path)]
    assert got == {"greeting": "hi"} and json.loads(path.read_text(encoding="utf-8"))["key"]
    assert path.read_text(encoding="utf-8").endswith("\n")
