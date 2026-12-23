"""The Slice C command: a recording and its Unicode Coptic text through every node to the review page (D3).

    python -m hymnstring.slice_c --audio PATH --text PATH [--tradition greco_bohairic|old_bohairic] [--out DIR]
        [--library DIR] [--store DIR] [--interpreter claude|baseline] [--fresh]

`--text` is a `HymnText` `.json`, or else a UTF-8 text file of Unicode Coptic, one hymn line per line. The stage files
go to `--out` (default `work_dir()/slice-c/<audio stem slug>`), and the interpreter's, the round trip's, the page and
the summary to `<out>/<interpreter>/`. Claude answers replay from `--store` (default `HYMNSTRING_LLM_STORE`, else
`work_dir()/llm`); recording live calls needs `--max-calls`, which this version doesn't take yet.

Exit codes: 0 when the syllable check and "every phrase passes the round-trip check or is flagged" both hold; 1 when
one fails, with each problem on its own line; 2 for a bad input, a node's refusal, a failed stage or a missing
recording, with the message and no traceback.
"""

import argparse
import os
import sys
from pathlib import Path

from hymnstring.harness import ContractError
from hymnstring.llm import Recorder, ReplayMiss
from hymnstring.nodes.hazzat_interpreter import config as interpreter_config
from hymnstring.nodes.hazzat_interpreter import store as default_store
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter
from hymnstring.slice_a.run import work_dir
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c.chain import (
    INTERPRETERS,
    InputError,
    default_out,
    every_phrase_passes_or_is_flagged,
    hear,
    judge,
    read_text,
    serve_command,
    summary,
)
from hymnstring.slice_c.stages import StageFailed


def recording() -> bool:
    """Whether Claude calls would be recorded live (HYMNSTRING_LLM=record). Tests replace this, not the variable."""
    return os.environ.get("HYMNSTRING_LLM") == "record"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hymnstring.slice_c",
        description="Run a recording and its Unicode Coptic text through every node to the review page.")
    parser.add_argument("--audio", type=Path, required=True, help="the recording, in any format ffmpeg reads")
    parser.add_argument("--text", type=Path, required=True,
                        help="a HymnText .json, or a UTF-8 text file of Unicode Coptic, one hymn line per line")
    parser.add_argument("--tradition", choices=["greco_bohairic", "old_bohairic"], default="greco_bohairic",
                        help="the tradition of a plain text file (a .json carries its own)")
    parser.add_argument("--out", type=Path, help="the hymn's folder; default <work>/slice-c/<audio stem slug>")
    parser.add_argument("--library", type=Path,
                        help="the hymn library to look the text up in (off when not given); fixes saved from the "
                             "page go here, else to <work>/library")
    parser.add_argument("--store", type=Path, help="recordings folder; default HYMNSTRING_LLM_STORE, else <work>/llm")
    parser.add_argument("--interpreter", choices=INTERPRETERS, default="claude")
    parser.add_argument("--fresh", action="store_true", help="run every stage again")
    return parser


def _spans(spans) -> str:
    return ", ".join(f"{s.start_s:.1f}-{s.end_s:.1f} s" for s in spans) or "none"


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if recording():
            raise InputError("recording needs --max-calls, which this version of the command doesn't take yet; "
                             "run without HYMNSTRING_LLM=record to replay recorded answers")
        hymn_text = read_text(args.text, args.tradition)
        out = Path(args.out if args.out is not None else default_out(args.audio)).resolve()
        store = Path(args.store) if args.store is not None else default_store()
        heard = hear(args.audio, hymn_text, out, store=store, library=args.library, fresh=args.fresh)
        if args.interpreter == "baseline":
            writer, max_tries = BaselineWriter(), 1
        else:
            writer, max_tries = ClaudeWriter(Recorder(store, mode="replay")), interpreter_config.MAX_TRIES
        judged = judge(heard, writer, max_tries, out / args.interpreter)
    except (InputError, ContractError, StageFailed, OSError, ReplayMiss) as error:
        print(error, file=sys.stderr)
        return 2

    serve = serve_command(judged, heard, args.library if args.library is not None else work_dir() / "library")
    phrases = judged.phrases
    message = f"{len(phrases)} phrases written by the {args.interpreter} interpreter"
    write_json(judged.folder / "summary.json", summary(
        heard, judged, status="done", message=message, live_calls=0, folder_calls=0, serve=serve))

    clause = every_phrase_passes_or_is_flagged(judged)
    print("status: done")
    print(f"phrases: {len(phrases)}; passed the round trip: {sum(p.passed for p in phrases)}; "
          f"flagged on the page: {sum(p.flagged for p in phrases)}; "
          f"written by the fallback: {sum(not p.parsed for p in phrases)}")
    print(f"every phrase passes the round-trip check or is flagged: {'yes' if clause else 'no'}")
    print(f"syllable check: {'ok' if judged.syllables.ok else 'problems'}, "
          f"{judged.syllables.syllables_checked} syllables")
    print(f"audio not in the text: {_spans(heard.times.catch_all)}")
    print("live calls: this run 0; all runs of this folder 0")
    print(f"page: {judged.page.resolve()}")
    print(f"to fix phrases and save them: {serve}")
    if judged.syllables.ok and clause:
        return 0
    for problem in judged.syllables.problems:
        print(problem)
    for p in phrases:
        if not (p.passed or p.flagged):
            print(f"phrase {p.phrase_id} fails the round-trip check but the page does not flag it")
    return 1
