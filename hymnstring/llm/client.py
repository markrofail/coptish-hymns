"""The one LLM client wrapper: every call is recorded under a hash of its inputs.

Tests run in replay mode and never call the API. Set HYMNSTRING_LLM=record to
make real calls and save them. Record mode never replaces a recording: when the
file for a call already exists, its answer is returned and no call is made. To
re-record a call, delete its file. A saved recording holds the hashes of the
system prompt and the schema, not their text; the key is over the full request.
"""

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any, Literal

from hymnstring.llm import config

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMError(RuntimeError):
    """A call failed or came back unusable."""


class ReplayMiss(LLMError):
    """Replay mode found no recording for this call."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class Recorder:
    def __init__(
        self,
        store: Path,
        mode: Literal["replay", "record"] | None = None,
        client: object | None = None,
    ):
        self.store = Path(store)
        self.mode = mode or os.environ.get("HYMNSTRING_LLM") or "replay"
        if self.mode not in ("replay", "record"):
            raise ValueError(f"HYMNSTRING_LLM must be replay or record, not {self.mode!r}")
        self._client = client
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

    def ask_json(self, name: str, system: str, user: str, schema: dict) -> dict:
        key = self.key(system, user, schema)
        path = self.store / f"{name}-{key[:16]}.json"
        if path.exists():
            recording = json.loads(path.read_text(encoding="utf-8"))
            return json.loads(recording["response"]["text"])
        if self.mode == "replay":
            raise ReplayMiss(f"no recording {path.name}; record it with HYMNSTRING_LLM=record")

        response = self._call(system, user, schema)
        try:
            parsed = json.loads(response["text"])
        except json.JSONDecodeError as error:
            raise LLMError(f"the answer is not valid JSON ({error}); text was {response['text'][:80]!r}") from error
        self.store.mkdir(parents=True, exist_ok=True)
        request = self._request(system, user, schema)
        request["system_sha256"] = hashlib.sha256(_canonical(request.pop("system")).encode("utf-8")).hexdigest()
        request["schema_sha256"] = hashlib.sha256(_canonical(request.pop("schema")).encode("utf-8")).hexdigest()
        recording = {"key": key, "request": request, "response": response}
        path.write_text(json.dumps(recording, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return parsed

    def _call(self, system: str, user: str, schema: dict) -> dict:
        with self._lock:
            if self._client is None:
                import anthropic

                self._client = anthropic.Anthropic(max_retries=5)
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
        }
