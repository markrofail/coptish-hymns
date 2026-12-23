"""Hazzat interpreter: makes the cantor-like calls and writes the string, one phrase at a time.

The loop (`loop.interpret`): for each text line (D3: phrase p{k+1} is line k), Claude is shown the phrase's evidence,
the hymn so far and any earlier tries, and answers one line of notation. The answer is cleaned, parsed with the
accepted phrases before it, validated, and its syllables are compared with the line's, red and gray letters included
(D16). Then the round-trip check runs on the hymn so far. A phrase that fails goes back with its errors, caveats and
notes, up to 3 tries.

- D6, D10: when no try parses, the baseline phrase is written (so every output parses); when tries parse but fail
  the check, the last parsed try is kept and the phrase counts as not passing. In the baseline phrase, a syllable
  with no candidate note gets a length-1 placeholder note, so aligner times that leave a syllable empty no longer
  crash the writer (2026-12-23).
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
- A move next to a vibrato note still carries an `expect` that its glide can't honour: the glide excludes the vibrato
  band, so that move's glide says nothing about abruptness (final review M3). Deferred past B4.
- The join line's `expect` is computed across a trailing breath of the previous phrase, where the prompt says a move
  after a pause is a slope (final review M6). Joins aren't scored, so no bar is affected. Deferred past B4.
- The pulse node has one tempo per section and fails about 2-3 in 100 one-tempo hymns: a whole short hymn at the wrong
  octave (seeds 5401, 5455, ambiguous even on true notes), or an inner split that halves the lengths of part of a
  hymn (5232, 5062, 5115). The interpreter reads those lengths as given, so such a hymn loses many length tokens
  (about 1 pooled point). It is inside the populations measured below.

Figures (token accuracy = correct/slots; node inputs unless marked true; Claude's 3-try loop, thinking on):
- Dev B2b, seeds 4026-4037 at dc1d200 (the fixed pulse): 815/975 = 0.836, parse 48/48, pass 47/48. Baseline on the
  same seeds: node 0.793, true 0.805. This was before the evidence push, so it is superseded as an estimate of the
  final node.
- Check C1, fresh seeds 5600-5611 at 800dc93 (not the gate): 948/1053 = 0.900, parse 48/48, pass 48/48. Baseline
  934/1067 = 0.875 (Claude +2.5).
- Held-out B4, seeds 4100-4149 at 800dc93, run once on 2026-12-23: parse 200/200, tokens 3695/4193 = 0.881, pass
  196/196 over phrases whose true string passes (199/200 over all). Baseline on the same seeds: node 3605/4247 =
  0.849 (Claude +3.2), true inputs 0.866. By type: fast 708/867, move 1261/1428, note 1323/1399, pause 153/178,
  vibrato 250/305. 214 Claude calls (492 of 500 in the whole milestone).
- The bar is 85% of tokens (owner's decision of 2026-12-23); 90% is revisited once real tapped notes exist.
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
