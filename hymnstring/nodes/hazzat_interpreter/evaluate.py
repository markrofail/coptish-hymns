"""Scores the interpreter on the synthetic hymns against the Done-when: every output parses, at least 85% of tokens
are correct, and at least 95% of phrases pass within 3 tries. (Owner's decision, 2026-12-23: the token bar was 90%,
and 90% is revisited once hand-tapped real notes exist; the remaining errors are upstream onset errors that can't be
fixed safely on synthetic audio alone.)

Dev seeds are 4000-4049 and 5200-5299, and check seeds 5600-5699 (one run takes seeds from one range); the
held-out seeds 4100-4149 are run once, on the final code, with `--held-out`.

    python -m hymnstring.nodes.hazzat_interpreter.evaluate --first-seed 4000 --count 50 --interpreter baseline

`--interpreter baseline` makes no Claude call. `--interpreter claude` replays recordings unless the run has
`HYMNSTRING_LLM=record`. No crash ends a run: a hymn that fails is recorded as such and counts against the bars.
A call that fails (Claude Code exits with an error, times out or answers with no usable JSON, an expired login, a
usage limit) measured nothing about the interpreter: its hymn is unfinished and not judged, no new hymn starts after
it, and the report gives no verdict. The same command again resumes the run: recorded answers replay free.
"""

import argparse
import json
import math
import multiprocessing
import os
import statistics
import sys
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Literal

from hymnstring.contracts import HymnString
from hymnstring.contracts.inputs import InterpreterInput
from hymnstring.contracts.judgement import PhraseString
from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.nodes.hazzat_interpreter import config, hymns, loop
from hymnstring.nodes.hazzat_interpreter.baseline import baseline_phrase
from hymnstring.nodes.hazzat_interpreter.evidence import hymn_evidence
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter, Writer, interpret
from hymnstring.nodes.hazzat_interpreter.prompt import SYSTEM, PhraseRequest, library_lines, user_message
from hymnstring.nodes.hazzat_interpreter.score import (
    bracket_counts,
    join_change,
    phrase_tokens,
    score_phrase,
    true_join_changes,
)
from hymnstring.nodes.pulse_unit.evaluate import score as pulse_score
from hymnstring.nodes.step_size.evaluate import score as step_score
from hymnstring.notation import parse_hymn

TOKEN_BAR = 0.85  # owner's decision, 2026-12-23: 85% now, 90% revisited once hand-tapped real notes exist
PASS_BAR = 0.95
TOLERANCE = 0.10
STOPPING = ("limit", "error")  # statuses after which no new hymn starts; a rerun of the same command resumes


class CallCapReached(LLMError):
    """The run's cap on live calls is used up."""


class CappedRecorder(Recorder):
    """A Recorder that counts live calls and refuses the one after `max_calls`. Replayed answers never reach
    `_call`, so they are free. A call that fails still counts: it may have used the allowance."""

    def __init__(self, store, max_calls: int | None, **kwargs):
        super().__init__(store, **kwargs)
        self.max_calls = max_calls
        self.calls = 0
        self.capped = False  # set once a live call has been refused; replays never set it
        self._count_lock = threading.Lock()

    def _call(self, system: str, user: str, schema: dict) -> dict:
        with self._count_lock:
            if self.max_calls is not None and self.calls >= self.max_calls:
                self.capped = True
                raise CallCapReached(f"the cap of {self.max_calls} live calls is reached")
            self.calls += 1
        return super()._call(system, user, schema)


@dataclass(frozen=True)
class PhraseRow:
    seed: int
    phrase_id: str
    tries: int
    first_parsed: bool
    parsed: bool
    passed: bool
    true_passes: bool
    matched: int
    slots: int
    true_by_type: dict
    matched_by_type: dict
    join_written: bool
    join_right: bool | None
    motifs: tuple[int, int]  # (written, true)
    repeats: tuple[int, int]


@dataclass(frozen=True)
class HymnRow:
    seed: int
    status: Literal["done", "unrecorded", "limit", "error", "not started", "capped", "crash"]
    message: str
    phrases: tuple[PhraseRow, ...]
    pulse_ratio: float | None
    step_ratio: float | None
    pulse_sections: int | None = None  # sections the pulse node found (node inputs only)


@dataclass(frozen=True)
class Summary:
    inputs: str
    writer: str
    hymns: tuple[HymnRow, ...]
    calls: int


def _ratio(values: list[float]) -> float | None:
    """The first true section's ratio (a hymn has one section), or None when nothing was found there."""
    return None if not values or math.isnan(values[0]) else float(values[0])


def _true_passes(string: HymnString, data, k: int) -> bool:
    prefix = HymnString(format_version=1, phrases=string.phrases[: k + 1])
    return loop._round_trip(prefix, k, data).phrases[k].passed


def _crash_rows(seed: int) -> tuple[PhraseRow, ...]:
    """A crashed hymn's phrases as failures: not parsed, not passed, no token matched over the true string's
    tokens. Empty when even the true string can't be built."""
    try:
        string, _ = hymns.interpreter_hymn(seed)
        true = parse_hymn(string.text)
        return tuple(
            PhraseRow(seed=seed, phrase_id=p.phrase_id, tries=0, first_parsed=False, parsed=False, passed=False,
                      true_passes=True, matched=0, slots=len(phrase_tokens(t)), true_by_type={}, matched_by_type={},
                      join_written=False, join_right=None, motifs=(0, 0), repeats=(0, 0))
            for p, t in zip(string.phrases, true.phrases))
    except Exception:  # noqa: BLE001
        return ()


def _short(text: str, limit: int = 200) -> str:
    """A failure's reason on one line, at most `limit` characters."""
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1] + "…"


def evaluate_seed(seed: int, inputs: str, writer: Writer, max_tries: int, cache: Path,
                  dump: list | None = None) -> HymnRow:
    """One hymn: interpreted, then scored against its true string. Never raises: a failure is a row with a status."""
    try:
        case = hymns.case(seed, inputs, cache)  # type: ignore[arg-type]
        result = interpret(case.data, writer, max_tries)
        true_hymn = parse_hymn(case.string.text)
        written_hymn = parse_hymn(result.string.text)
        joins = true_join_changes(true_hymn)
        rows, lines = [], []
        for k, res in enumerate(result.phrases):
            written, true = written_hymn.phrases[k], true_hymn.phrases[k]
            score = score_phrase(written, true)
            wj, tj = join_change(written), joins[k]
            true_passes = _true_passes(case.string, case.data, k)
            rows.append(PhraseRow(
                seed=seed, phrase_id=res.phrase_id, tries=len(res.tries),
                first_parsed=bool(res.tries) and res.tries[0].parsed, parsed=res.parsed, passed=res.passed,
                true_passes=true_passes, matched=score.matched, slots=score.slots,
                true_by_type=dict(score.true_by_type), matched_by_type=dict(score.matched_by_type),
                join_written=wj is not None, join_right=None if tj is None else wj == tj,
                motifs=(bracket_counts(written)[0], bracket_counts(true)[0]),
                repeats=(bracket_counts(written)[1], bracket_counts(true)[1]),
            ))
            lines.append({
                "seed": seed, "phrase_id": res.phrase_id, "true": case.string.phrases[k].notation,
                "final": res.notation, "parsed": res.parsed, "passed": res.passed, "true_passes": true_passes,
                "tries": [{"notation": t.notation, "parsed": t.parsed, "passed": t.passed, "errors": list(t.errors),
                           "caveats": list(t.caveats)} for t in res.tries],
                "matched": score.matched, "slots": score.slots,
            })
        pulse = step = sections = None
        if inputs == "node":
            sections = len(case.data.pulse_unit.sections)
            pulse = _ratio(pulse_score(case.truth.pulse_unit, case.data.pulse_unit))
            step = _ratio(step_score(case.truth.step_size, case.data.step_size))
        if dump is not None:
            dump.extend(lines)
        return HymnRow(seed, "done", "", tuple(rows), pulse, step, sections)
    except CallCapReached as error:
        return HymnRow(seed, "capped", str(error), (), None, None)
    except ReplayMiss as error:
        return HymnRow(seed, "unrecorded", str(error), (), None, None)
    except LLMError as error:  # the call failed: nothing about the interpreter was measured, so not judged
        if "limit" in str(error).lower():
            return HymnRow(seed, "limit", str(error), (), None, None)
        return HymnRow(seed, "error", _short(str(error)), (), None, None)
    except Exception as error:  # noqa: BLE001 - one hymn must never end a run; a code or data failure is judged
        return HymnRow(seed, "crash", f"{type(error).__name__}: {error}", _crash_rows(seed), None, None)


def _prepare_one(seed: int, cache: str) -> int:
    hymns.heard(seed, Path(cache))
    return seed


def prepare(seeds: Sequence[int], cache: Path, jobs: int) -> None:
    """Fills the audio-chain cache. In a `spawn` pool when `jobs > 1`, else in this process. A seed that fails is
    left for `evaluate_seed`, which records it as a crash."""
    if jobs <= 1:
        for seed in seeds:
            try:
                hymns.heard(seed, cache)
            except Exception:  # noqa: BLE001
                pass
        return
    with ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
        for future in [pool.submit(_prepare_one, s, str(cache)) for s in seeds]:
            try:
                future.result()
            except Exception:  # noqa: BLE001
                pass


def evaluate(seeds: Sequence[int], inputs: str, writer_name: str, workers: int, cache: Path,
             recorder: Recorder | None, jobs: int = 1, dump: list | None = None) -> Summary:
    prepare(seeds, cache, jobs)
    if writer_name == "baseline":
        writer, max_tries = BaselineWriter(), 1
    else:
        if recorder is None:
            raise ValueError("the claude interpreter needs a recorder")
        writer, max_tries = ClaudeWriter(recorder), config.MAX_TRIES
    stopped = threading.Event()  # set by the first hymn that stops on a usage limit or a failed call
    with ThreadPoolExecutor(max(1, workers)) as pool:
        def one(seed: int) -> HymnRow:
            if getattr(recorder, "capped", False):  # no new hymn starts once a live call has been refused
                return HymnRow(seed, "capped", "a live call was refused by the cap before this hymn started", (), None, None)
            if stopped.is_set():  # nor after a usage limit or a failed call: each would send one more call
                return HymnRow(seed, "not started", "an earlier hymn stopped on a usage limit or a failed call",
                               (), None, None)
            row = evaluate_seed(seed, inputs, writer, max_tries, cache, dump)
            if row.status in STOPPING:
                stopped.set()
            return row

        rows = list(pool.map(one, seeds))
    return Summary(inputs, writer_name, tuple(rows), getattr(recorder, "calls", 0))


def estimate_lines(seeds: Sequence[int], inputs: str, cache: Path, calls_per_phrase: float, output_per_call: int,
                   chars_per_token: float) -> list[str]:
    """What a batch would cost, from its first-try prompts alone (the hymn so far filled in from baseline phrases).
    Makes no writer call."""
    datas = [hymns.case(seed, inputs, cache).data for seed in seeds]  # type: ignore[arg-type]
    label = f"hymns: {len(seeds)} (seeds {seeds[0]}..{seeds[-1]}), inputs: {inputs}"
    return estimate_from_inputs(datas, label, calls_per_phrase, output_per_call, chars_per_token)


def estimate_from_inputs(datas: Sequence[InterpreterInput], label: str, calls_per_phrase: float, output_per_call: int,
                         chars_per_token: float) -> list[str]:
    """The estimate for hymns whose interpreter inputs are already built. Makes no writer call."""
    sizes: list[int] = []
    for data in datas:
        accepted: list[PhraseString] = []
        for ev_ in hymn_evidence(data):
            request = PhraseRequest(ev_, tuple(accepted), (), library_lines(data.library, ev_.phrase_id))
            sizes.append(len(user_message(request)))
            accepted.append(PhraseString(phrase_id=ev_.phrase_id, direction="ltr", notation=baseline_phrase(ev_)))
    phrases = len(sizes)
    system = len(SYSTEM)
    per_call = (system + statistics.mean(sizes)) / chars_per_token + 1000 if sizes else 0.0
    lines = [
        label,
        f"phrases: {phrases}",
        f"system prompt: {system} chars",
        f"first-try user message: mean {statistics.mean(sizes) if sizes else 0:.0f} chars, max {max(sizes, default=0)} chars",
        f"estimated input tokens per call: {per_call:.0f} (chars / {chars_per_token:g} + 1000 overhead)",
    ]
    for label, rate in (("1.0", 1.0), (f"{calls_per_phrase:g}", calls_per_phrase), ("3.0", 3.0)):
        calls = phrases * rate
        lines.append(f"projected calls at {label} per phrase: {calls:.0f}; input tokens {calls * per_call:,.0f}; "
                     f"output tokens {calls * output_per_call:,.0f} (at {output_per_call} per call)")
    return lines


def _phrases(summary: Summary) -> list[PhraseRow]:
    return [p for h in summary.hymns for p in h.phrases]


def _exact(bar) -> Fraction:
    """The bar as an exact ratio, from its decimal form: 0.85 is 17/20, not the float nearest it."""
    return Fraction(str(bar))


def _holds(k: int, n: int, bar) -> bool:
    """k/n >= bar, in integers on the bar's exact ratio; never with n = 0."""
    ratio = _exact(bar)
    return n > 0 and k * ratio.denominator >= n * ratio.numerator


def _percent(bar) -> str:
    return f"{float(_exact(bar) * 100):g}%"


def _unfinished(summary: Summary) -> int:
    """Hymns that are not judged: a crash is judged as failed phrases; a hymn that did not finish (a usage limit, a
    failed call, not started after either, the cap, a replay with no recording) is not."""
    return sum(h.status not in ("done", "crash") for h in summary.hymns)


def bars(summary: Summary) -> list[tuple[str, bool]]:
    note = " (reference, not the gate)" if summary.writer == "baseline" or summary.inputs == "true" else ""
    unfinished = _unfinished(summary)
    names = ("every output parses", "tokens correct", "phrases passing within 3 tries")
    if unfinished:
        return [(f"{n}: not judged: {unfinished} hymns unfinished{note}", False) for n in names]
    rows = _phrases(summary)
    n = len(rows)
    parsed = sum(p.parsed for p in rows)
    matched, slots = sum(p.matched for p in rows), sum(p.slots for p in rows)
    judged = [p for p in rows if p.true_passes]
    passed = sum(p.passed for p in judged)
    passed_all = sum(p.passed for p in rows)
    return [
        (f"every output parses: {parsed}/{n}{note}", n > 0 and parsed == n),
        (f"tokens correct: {matched}/{slots} = {matched / slots if slots else 0:.3f} "
         f"(>= {_percent(TOKEN_BAR)}){note}", _holds(matched, slots, TOKEN_BAR)),
        (f"phrases passing within 3 tries: {passed}/{len(judged)} over phrases whose true string passes "
         f"(>= {_percent(PASS_BAR)}); over all phrases {passed_all}/{n}{note}", _holds(passed, len(judged), PASS_BAR)),
    ]


def _share(k: int, n: int) -> str:
    return f"{k}/{n} = {k / n:.3f}" if n else f"{k}/0"


def report_lines(summary: Summary, held_out: bool = False) -> list[str]:
    """The report. A Claude run off the held-out seeds is marked as dev or check figures; while any hymn is
    unfinished, the bars are not judged and there is no verdict."""
    lines = [f"inputs: {summary.inputs}; interpreter: {summary.writer}"]
    for h in summary.hymns:
        if h.status == "done":
            ps = h.phrases
            lines.append(f"seed {h.seed}: done, passed {sum(p.passed for p in ps)}/{len(ps)}, "
                         f"tries {[p.tries for p in ps]}, tokens {sum(p.matched for p in ps)}/{sum(p.slots for p in ps)}")
        else:
            lines.append(f"seed {h.seed}: {h.status.upper() if h.status == 'crash' else h.status}: {h.message}")
    rows = _phrases(summary)
    n = len(rows)
    hist = {1: 0, 2: 0, 3: 0}
    fallback = crashed = 0
    for h in summary.hymns:
        if h.status == "crash":  # no try was made: not a fallback (D6), which wrote the baseline after 3 tries
            crashed += len(h.phrases)
            continue
        for p in h.phrases:
            if not p.parsed:
                fallback += 1
            else:
                hist[min(max(p.tries, 1), 3)] += 1
    lines.append(f"tries: 1 try {hist[1]}, 2 tries {hist[2]}, 3 tries {hist[3]}, fallback {fallback}, "
                 f"crashed {crashed} (of {n})")
    judged = [p for p in rows if p.true_passes]
    lines.append(f"pass within 3 tries: {_share(sum(p.passed for p in judged), len(judged))} (true string passes); "
                 f"all phrases {_share(sum(p.passed for p in rows), n)}")
    lines.append(f"first-try parse: {_share(sum(p.first_parsed for p in rows), n)}")
    types: dict[str, list[int]] = {}
    for p in rows:
        for t, count in p.true_by_type.items():
            entry = types.setdefault(t, [0, 0])
            entry[0] += p.matched_by_type.get(t, 0)
            entry[1] += count
    lines.append("tokens by type (matched/true): " + ", ".join(
        f"{t} {m}/{c}" for t, (m, c) in sorted(types.items())))
    joined = [p for p in rows if p.join_right is not None]
    lines.append(f"join: written {sum(p.join_written for p in joined)}/{len(joined)}, "
                 f"right {sum(bool(p.join_right) for p in joined)}/{len(joined)}")
    lines.append(f"motif uses written/true: {sum(p.motifs[0] for p in rows)}/{sum(p.motifs[1] for p in rows)}; "
                 f"repeats written/true: {sum(p.repeats[0] for p in rows)}/{sum(p.repeats[1] for p in rows)}")
    done = [h for h in summary.hymns if h.status == "done"]
    if summary.inputs == "node":
        def within(values):
            return sum(v is not None and abs(v - 1) <= TOLERANCE for v in values)

        right = sum(h.pulse_sections == 1 and within([h.pulse_ratio]) for h in done)
        extra = sum((h.pulse_sections or 0) > 1 for h in done)
        lines.append(f"node pulse: one section within 10% {_share(right, len(done))}; extra sections {extra}; "
                     f"node step within 10%: {_share(within([h.step_ratio for h in done]), len(done))}")
    else:
        lines.append("node pulse: one section within 10%: n/a (true inputs)")
    lines.append(f"live calls made: {summary.calls}")
    results = bars(summary)
    unfinished = _unfinished(summary)
    if unfinished:
        lines.extend(f"----  {label}" for label, _ in results)
        stopped = sum(h.status in (*STOPPING, "not started") for h in summary.hymns)
        if stopped:
            lines.append(f"unfinished: {stopped} hymns (limit/error) — rerun the same command to resume; "
                         "recorded calls replay")
        lines.append(f"verdict: none: {unfinished} hymns unfinished")
        return lines
    for label, ok in results:
        lines.append(f"{'PASS' if ok else 'FAIL'}  {label}")
    mark = " (dev/check figures, not the gate)" if summary.writer == "claude" and not held_out else ""
    lines.append("verdict: " + ("all bars hold" if all(ok for _, ok in results) else "a bar fails") + mark)
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.nodes.hazzat_interpreter.evaluate", description=__doc__.split("\n")[0])
    parser.add_argument("--first-seed", type=int, required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--inputs", choices=("node", "true"), default="node")
    parser.add_argument("--interpreter", choices=("claude", "baseline"), default="claude")
    parser.add_argument("--held-out", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--cache-dir", type=Path, default=hymns.DEFAULT_CACHE)
    parser.add_argument("--store", type=Path, default=None)
    parser.add_argument("--dump", type=Path, default=None)
    parser.add_argument("--max-calls", type=int, default=None,
                        help="hard cap on live calls; required when recording with --interpreter claude")
    parser.add_argument("--estimate", action="store_true", help="print the batch's size and projected cost; no calls")
    parser.add_argument("--calls-per-phrase", type=float, default=1.35)
    parser.add_argument("--output-per-call", type=int, default=4000)
    parser.add_argument("--chars-per-token", type=float, default=3.0)
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    if args.count < 1:
        print("--count must be at least 1", file=sys.stderr)
        return 2
    seeds = list(range(args.first_seed, args.first_seed + args.count))
    ranges = (hymns.HELD_OUT,) if args.held_out else (hymns.DEV, hymns.DEV2, hymns.CHECK)
    if not any(all(s in allowed for s in seeds) for allowed in ranges):
        which = ("held-out seeds 4100-4149" if args.held_out
                 else "dev seeds 4000-4049 or 5200-5299, or check seeds 5600-5699 (held-out needs --held-out)")
        print(f"seeds {seeds[0]}..{seeds[-1]} are not all {which}", file=sys.stderr)
        return 2
    if args.estimate:
        prepare(seeds, args.cache_dir, args.jobs)
        try:
            for line in estimate_lines(seeds, args.inputs, args.cache_dir, args.calls_per_phrase,
                                       args.output_per_call, args.chars_per_token):
                print(line)
        except Exception as error:  # noqa: BLE001
            print(f"the estimate failed: {type(error).__name__}: {error}", file=sys.stderr)
            return 1
        return 0
    recorder = None
    if args.interpreter == "claude":
        if os.environ.get("HYMNSTRING_LLM") == "record" and args.max_calls is None:
            print("recording live calls needs --max-calls N (a hard cap on calls)", file=sys.stderr)
            return 2
        from hymnstring.nodes.hazzat_interpreter import store
        recorder = CappedRecorder(args.store or store(), args.max_calls)
    started = time.time()
    dump: list = []
    summary = evaluate(seeds, args.inputs, args.interpreter, args.workers, args.cache_dir, recorder,
                       args.jobs, dump)
    for line in report_lines(summary, held_out=args.held_out):
        print(line)
    print(f"wall time: {time.time() - started:.0f} s")
    if args.dump:
        dump.sort(key=lambda d: (d["seed"], d["phrase_id"]))
        args.dump.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in dump), encoding="utf-8")
    return 0 if all(ok for _, ok in bars(summary)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
