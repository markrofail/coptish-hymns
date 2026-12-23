"""Hazzat interpreter: makes the cantor-like calls and writes the string, one phrase at a time.

The loop (`loop.interpret`): for each text line (D3: phrase p{k+1} is line k), Claude is shown the phrase's evidence,
the hymn so far and any earlier tries, and answers one line of notation. The answer is cleaned, parsed with the
accepted phrases before it, validated, and its syllables are compared with the line's, red and gray letters included
(D16). Then the round-trip check runs on the hymn so far. A phrase that fails goes back with its errors, caveats and
notes, up to 3 tries.

- D6, D10: when no try parses, the baseline phrase is written (so every output parses); when tries parse but fail
  the check, the last parsed try is kept and the phrase counts as not passing.
- D7: no answer is refused at the client, so every answer is recorded and replays; a bad answer is an ordinary try.
- D12: with `last_try` and `last_report`, a passing phrase is kept without a call, and a failing one is rewritten
  with its last notation and errors as context, which does not use up a try.

Run on its own: `python -m hymnstring.nodes.hazzat_interpreter --in input.json`. Calls need
`HYMNSTRING_LLM=record` (with Claude Code signed in) the first time; recordings live in `store()`.

Known limits:
- Phrases are text lines.
- One step and unit per phrase, looked up at its middle.
- Joins, ticks and fast marks with whole-number lengths aren't scored.
- When the step node measured no step in any section (about 1 hymn in 100), the evidence uses a rough step fitted to
  the whole hymn's moves (`evidence.hymn_rough_step`), and the evidence says so. It may be off by a factor of 2: fitted
  as if no step were measured, it is right within 10% on 249 of 250 cached synthetic hymns, and twice the step on
  4029. The round trip is given the step node's empty step, so it leaves such a hymn's pitch unchecked ("pitch not
  checked: no step estimate"): its phrases pass on timing alone.
"""

import os
from pathlib import Path

from hymnstring.contracts import HymnString, InterpreterInput
from hymnstring.harness import ContractError, Node
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.nodes.hazzat_interpreter.loop import ClaudeWriter, interpret
from hymnstring.slice_a.run import work_dir


def store() -> Path:
    """`HYMNSTRING_LLM_STORE`, else `work_dir() / "llm"`."""
    given = os.environ.get("HYMNSTRING_LLM_STORE")
    return Path(given) if given else work_dir() / "llm"


def run(data: InterpreterInput) -> HymnString:
    try:
        recorder = Recorder(store())
    except ValueError as error:
        raise ContractError(f"hazzat_interpreter: {error}") from error
    try:
        return interpret(data, ClaudeWriter(recorder)).string
    except ReplayMiss as error:
        raise ContractError(
            f"hazzat_interpreter: {error}. Run this node once with HYMNSTRING_LLM=record, with Claude Code "
            "signed in, to record Claude's answers.") from error
    except LLMError as error:
        raise ContractError(f"hazzat_interpreter: Claude's answer failed: {error}") from error


NODE = Node("hazzat_interpreter", InterpreterInput, HymnString, run)
