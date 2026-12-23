"""The one LLM client wrapper: every call is recorded under a hash of its inputs.

Tests run in replay mode and never call Claude. Set HYMNSTRING_LLM=record to
make real calls and save them. A call goes through Claude Code's scripted mode
(`claude -p`) by default, which needs Claude Code signed in (run `claude`, then
`/login`); with config.BACKEND = "api" it goes to the API with ANTHROPIC_API_KEY. Record mode never replaces a recording: when the
file for a call already exists, its answer is returned and no call is made. To
re-record a call, delete its file. A recording is written whole or not at all (a temporary file, then a rename).
A caller's `check` refuses an answer by raising LLMError:
a new answer that fails it is not saved, and a stored one that fails it is reported with its path. A saved recording holds the hashes of the
system prompt and the schema, not their text; the key is over the full request.
"""

import hashlib
import json
import os
import subprocess
import tempfile
import threading
from pathlib import Path
from collections.abc import Callable
from typing import Any, Literal

import anthropic

from hymnstring.llm import config

FALLBACK_BETA = "server-side-fallback-2026-07-01"
BACKENDS = ("claude_code", "api")
# Claude Code would use these instead of the owner's login.
_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")
_run = subprocess.run  # looked up at call time, so tests can replace it


class LLMError(RuntimeError):
    """A call failed or came back unusable."""


class ReplayMiss(LLMError):
    """Replay mode found no recording for this call."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _write_whole(path: Path, text: str) -> None:
    """Writes `text` to `path` whole or not at all: into a temporary file in the same directory, then renamed over
    `path`. A kill during the write leaves no truncated recording, which every rerun would then fail to read."""
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            file.write(text)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


class Recorder:
    def __init__(
        self,
        store: Path,
        mode: Literal["replay", "record"] | None = None,
        client: object | None = None,
        run: Callable[..., subprocess.CompletedProcess] | None = None,
    ):
        if config.BACKEND not in BACKENDS:
            raise ValueError(f"config.BACKEND must be 'claude_code' or 'api', not {config.BACKEND!r}")
        self.store = Path(store)
        self.mode = mode or os.environ.get("HYMNSTRING_LLM") or "replay"
        if self.mode not in ("replay", "record"):
            raise ValueError(f"HYMNSTRING_LLM must be replay or record, not {self.mode!r}")
        self._client = client
        self._runner = run
        self._lock = threading.Lock()

    def _request(self, system: str, user: str, schema: dict) -> dict:
        return {
            "model": config.MODEL,
            "effort": config.EFFORT,
            "max_tokens": config.MAX_TOKENS,
            "system": system,
            "user": user,
            "schema": schema,
        }

    def key(self, system: str, user: str, schema: dict) -> str:
        return hashlib.sha256(_canonical(self._request(system, user, schema)).encode("utf-8")).hexdigest()

    def ask_json(
        self, name: str, system: str, user: str, schema: dict, check: Callable[[Any], object] | None = None
    ) -> dict:
        """The answer to one request. `check`, if given, takes the parsed answer and raises LLMError to refuse it."""
        key = self.key(system, user, schema)
        path = self.store / f"{name}-{key[:16]}.json"
        if path.exists():
            recording = json.loads(path.read_text(encoding="utf-8"))
            parsed = json.loads(recording["response"]["text"])
            if check:
                try:
                    check(parsed)
                except LLMError as error:
                    raise type(error)(
                        f"{error}. The recording {path.resolve()} doesn't hold up: "
                        "delete it and rerun with HYMNSTRING_LLM=record to ask again"
                    ) from error
            return parsed
        if self.mode == "replay":
            raise ReplayMiss(
                f"no recording {path.name} in {self.store}; record it with HYMNSTRING_LLM=record"
            )

        response = self._call(system, user, schema)
        try:
            parsed = json.loads(response["text"])
        except json.JSONDecodeError as error:
            raise LLMError(f"the answer is not valid JSON ({error}); text was {response['text'][:80]!r}") from error
        if check:
            check(parsed)  # a refused answer is never saved
        self.store.mkdir(parents=True, exist_ok=True)
        request = self._request(system, user, schema)
        request["system_sha256"] = hashlib.sha256(_canonical(request.pop("system")).encode("utf-8")).hexdigest()
        request["schema_sha256"] = hashlib.sha256(_canonical(request.pop("schema")).encode("utf-8")).hexdigest()
        recording = {"key": key, "request": request, "response": response}
        _write_whole(path, json.dumps(recording, ensure_ascii=False, indent=2) + "\n")
        return parsed

    def _call(self, system: str, user: str, schema: dict) -> dict:
        if config.BACKEND == "claude_code":
            return self._call_claude_code(system, user, schema)
        return self._call_api(system, user, schema)

    def _call_claude_code(self, system: str, user: str, schema: dict) -> dict:
        argv = [
            config.CLAUDE_BIN, "-p", "--safe-mode", "--tools", "", "--strict-mcp-config",
            "--no-session-persistence", "--disable-slash-commands",
            "--model", config.MODEL, "--effort", config.EFFORT,
            "--system-prompt", system, "--json-schema", _canonical(schema), "--output-format", "json",
        ]
        env = {k: v for k, v in os.environ.items() if k not in _CREDENTIALS}
        run = self._runner or _run
        try:
            with tempfile.TemporaryDirectory() as cwd:  # one per call: calls run in parallel
                done = run(
                    argv, input=user, capture_output=True, text=True, encoding="utf-8", env=env, cwd=cwd,
                    timeout=config.CLAUDE_TIMEOUT_S,
                )
        except FileNotFoundError:
            raise LLMError(
                f"Claude Code ({config.CLAUDE_BIN!r}) was not found: it is not installed or not on PATH; "
                "install it and sign in (run `claude`, then `/login`), or set config.BACKEND = 'api'"
            ) from None
        except subprocess.TimeoutExpired:
            raise LLMError(f"Claude Code timed out after {config.CLAUDE_TIMEOUT_S} s") from None
        except OSError as error:
            raise LLMError(f"Claude Code ({config.CLAUDE_BIN!r}) could not be run: {type(error).__name__}") from None
        try:
            out = json.loads(done.stdout)
        except (json.JSONDecodeError, TypeError):
            out = None
        # The reason for a failure is in stdout's `result`, even when the exit code is not 0.
        if isinstance(out, dict) and out.get("is_error"):
            raise LLMError(f"Claude Code reported an error: {str(out.get('result'))[:300]}")
        if done.returncode != 0:
            raise LLMError(
                f"Claude Code exited with code {done.returncode}: stderr {(done.stderr or '')[:300]!r}; "
                f"stdout {(done.stdout or '')[:300]!r}"
            )
        if out is None:
            raise LLMError(f"Claude Code's output is not JSON: {(done.stdout or '')[:300]!r}")
        if not isinstance(out, dict):
            raise LLMError(f"Claude Code's output is not a JSON object: {done.stdout[:300]!r}")
        if out.get("structured_output") is None:
            raise LLMError(f"Claude Code gave no structured_output: {str(out.get('result'))[:300]}")
        return {
            "text": json.dumps(out["structured_output"], ensure_ascii=False),
            "stop_reason": out.get("stop_reason"),
            "model": ",".join(sorted(out.get("modelUsage") or {})),
            "usage": out.get("usage"),
            "backend": "claude_code",
            "cost_estimate_usd": out.get("total_cost_usd"),
        }

    def _call_api(self, system: str, user: str, schema: dict) -> dict:
        with self._lock:
            if self._client is None:
                self._client = anthropic.Anthropic(max_retries=5)
        try:
            with self._client.beta.messages.stream(
                model=config.MODEL,
                max_tokens=config.MAX_TOKENS,
                thinking={"type": "adaptive"},
                output_config={
                    "effort": config.EFFORT,
                    "format": {"type": "json_schema", "schema": schema},
                },
                fallbacks="default",
                betas=[FALLBACK_BETA],
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            ) as stream:
                message = stream.get_final_message()
        except anthropic.APIError as error:
            # The SDK's message only: the error also holds the request, whose headers carry the key.
            raise LLMError(f"the API call failed ({type(error).__name__}): {error.message}") from None
        if message.stop_reason in ("refusal", "max_tokens"):
            raise LLMError(f"the call ended with stop_reason {message.stop_reason}")
        text = "".join(block.text for block in message.content if block.type == "text")
        usage = message.usage
        if hasattr(usage, "model_dump"):
            usage = usage.model_dump()
        return {
            "text": text,
            "stop_reason": message.stop_reason,
            "model": message.model,
            "usage": dict(usage),
            "backend": "api",
        }
