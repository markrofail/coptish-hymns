"""Pronunciation: the sounds sung for each syllable."""

import os
from pathlib import Path

from hymnstring.contracts import PreparedText, Sounds
from hymnstring.harness import ContractError, Node
from hymnstring.llm import LLMError, Recorder, ReplayMiss, config
from hymnstring.pronounce import PronounceError, pronounce


def run(given: PreparedText) -> Sounds:
    try:
        recorder = Recorder(Path(os.environ.get("HYMNSTRING_LLM_STORE", "work/llm")))
    except ValueError as error:  # a bad HYMNSTRING_LLM or config.BACKEND value
        raise ContractError(f"pronunciation: {error}") from error
    try:
        return pronounce(given, recorder)
    except PronounceError as error:
        raise ContractError(f"pronunciation: {error}") from error
    except ReplayMiss as error:
        if config.BACKEND == "api":
            how = "Run this node once with HYMNSTRING_LLM=record and ANTHROPIC_API_KEY set to record Claude's answer."
        else:
            how = "Run this node once with HYMNSTRING_LLM=record, with Claude Code signed in, to record Claude's answer."
        raise ContractError(f"pronunciation: {error}. {how}") from error
    except LLMError as error:
        raise ContractError(f"pronunciation: Claude's exceptions failed: {error}") from error


NODE = Node("pronunciation", PreparedText, Sounds, run)
