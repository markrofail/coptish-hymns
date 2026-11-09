"""The one LLM client wrapper: every call is recorded under a hash of its inputs.

Tests run in replay mode and never call the API. Set HYMNSTRING_LLM=record to
make real calls and save them.
"""

import hashlib
import json
import os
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
        if self.mode == "replay":
            if not path.exists():
                raise ReplayMiss(f"no recording {path.name}; record it with HYMNSTRING_LLM=record")
            recording = json.loads(path.read_text(encoding="utf-8"))
            return json.loads(recording["response"]["text"])

        response = self._call(system, user, schema)
        try:
            parsed = json.loads(response["text"])
        except json.JSONDecodeError as error:
            raise LLMError(f"the answer is not valid JSON ({error}); text was {response['text'][:80]!r}") from error
        self.store.mkdir(parents=True, exist_ok=True)
        recording = {"key": key, "request": self._request(system, user, schema), "response": response}
        path.write_text(json.dumps(recording, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return parsed

    def _call(self, system: str, user: str, schema: dict) -> dict:
        if self._client is None:
            import anthropic

            self._client = anthropic.Anthropic()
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
            system=system,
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
