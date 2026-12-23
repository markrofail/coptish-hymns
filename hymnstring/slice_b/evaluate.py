"""Scores Slice B on its eight-phrase synthetic hymns against the Done-when (D5): every output parses, every
syllable appears once, in order, under its string on the review page, and at least 85% of tokens are correct.

The gate is one run: synthesiser syllable times, node inputs, the Claude interpreter and the held-out seeds
7500-7519, all twenty named with `--held-out`. Every other run is a reference and says so; a Claude run on dev
seeds (7000-7099) marks its verdict as dev figures.

    python -m hymnstring.slice_b.evaluate --first-seed 7000 --count 50 --interpreter baseline --jobs 4

`--interpreter baseline` makes no Claude call. `--interpreter claude` replays recordings, unless the run has
HYMNSTRING_LLM=record (the controller only), which records them and then requires `--max-calls N`, the cap on live
calls of that run. `--estimate` prints what a Claude run would cost and calls nothing. Each hymn's files are
under `<out-root>/<seed>/`, and a rerun reuses the audio stages (`--fresh` runs them again). No crash ends a run: a
hymn that fails, a node included, is recorded as a crash and judged as failed phrases. A call that fails (a usage
limit, an error, a refused call past the cap, a replay with no recording) measured nothing: its hymn is
unfinished, no new hymn starts after it, and the report gives no verdict. A run is resumed by running
it again: recorded answers replay free and the stage files are reused. A resume of a recording batch passes
`--max-calls` = the batch's cap minus the live calls of every earlier run of that batch (stop and ask the owner if
that is 0 or less), because the cap counts per run; each run writes its own log and dump (h.txt, h-resume1.txt;
h.jsonl, h-resume1.jsonl). Never pass `--fresh` on the held-out run, its resume or its replay check: audio stages
are not bit-reproducible, so the recorded answers would miss.

`--onset-hint-radius S` sets the onset node's HINT_RADIUS_S (0 turns the soft syllable start off) here and in every
audio worker. Stage files are reused by their inputs alone, so it needs its own `--out-root`, never the default
root; the root is marked with onset-hint.txt, and a marked root runs only with the radius written there.
"""

import argparse
import json
import math
import multiprocessing
import statistics
import sys
import threading
import time
from collections import Counter
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from hymnstring.llm import LLMError, Recorder, ReplayMiss
from hymnstring.nodes.hazzat_interpreter import config as interpreter_config
from hymnstring.nodes.hazzat_interpreter import store
from hymnstring.nodes.hazzat_interpreter.evaluate import (
    STOPPING,
    CallCapReached,
    CappedRecorder,
    _holds,
    _percent,
    _short,
    estimate_from_inputs,
)
from hymnstring.nodes.hazzat_interpreter.loop import BaselineWriter, ClaudeWriter, Writer
from hymnstring.nodes.hazzat_interpreter.score import phrase_tokens
from hymnstring.nodes.note_onsets import config as onset_config
from hymnstring.nodes.pulse_unit.evaluate import score as pulse_score
from hymnstring.nodes.step_size.evaluate import score as step_score
from hymnstring.notation import parse_hymn
from hymnstring.slice_b.chain import Inputs, Times, _interpreter_input, default_root, hear, judge, recording
from hymnstring.slice_b.hymns import DEV, HELD_OUT, ONSET_DEV, ONSET_HELD_OUT, slice_b_hymn
from hymnstring.slice_b.score import start_error

TOKEN_BAR = 0.85  # owner's decision of 2026-12-23, the same bar as the interpreter
TOLERANCE = 0.10  # pulse and step within 10% of the true section's
HINT_FILE = "onset-hint.txt"  # in an out-root made with --onset-hint-radius: that radius
REFERENCE = " (reference, not the gate)"
DEV_FIGURES = " (dev figures, not the gate)"


@dataclass(frozen=True)
class PhraseRow:
    seed: int
    phrase_id: str
    tries: int
    parsed: bool
    passed: bool
    matched: int
    slots: int
    true_by_type: dict
    matched_by_type: dict
    join_right: bool | None


@dataclass(frozen=True)
class HymnRow:
    seed: int
    status: Literal["done", "unrecorded", "limit", "error", "not started", "capped", "crash"]
    message: str
    phrases: tuple[PhraseRow, ...]
    page_ok: bool | None  # every syllable once, in order, under its string (check_syllables)
    start_median_s: float | None  # syllable start error, for times other than the synthesiser's
    start_within_250: float | None
    pulse_ratios: tuple[float, ...]  # the pulse node's unit over the true one, per true section
    step_ratios: tuple[float, ...]  # the step node's step over the true one, per true section; NaN: none found
    pulse_sections: int | None  # sections the pulse node found
    report_failed: int | None  # phrases the final round trip failed


@dataclass(frozen=True)
class Summary:
    times: str
    inputs: str
    writer: str
    held_out: bool
    hymns: tuple[HymnRow, ...]
    calls: int


def _unfinished_row(seed: int, status: str, message: str) -> HymnRow:
    return HymnRow(seed, status, message, (), None, None, None, (), (), None, None)  # type: ignore[arg-type]


def _crash_rows(seed: int) -> tuple[PhraseRow, ...]:
    """A crashed hymn's phrases as failures: not parsed, not passed, no token matched over the true string's
    tokens. Empty when even the true string can't be built."""
    try:
        string, _ = slice_b_hymn(seed)
        true = parse_hymn(string.text)
        rows = []
        for p, t in zip(string.phrases, true.phrases):
            tokens = phrase_tokens(t)
            rows.append(PhraseRow(seed=seed, phrase_id=p.phrase_id, tries=0, parsed=False, passed=False, matched=0,
                                  slots=len(tokens), true_by_type=dict(Counter(token[0] for token in tokens)),
                                  matched_by_type={}, join_right=None))
        return tuple(rows)
    except Exception:  # noqa: BLE001
        return ()


def evaluate_seed(seed: int, times: Times, inputs: Inputs, writer: Writer, writer_name: str, max_tries: int,
                  root: Path, dump: list | None = None) -> HymnRow:
    """One hymn through the chain, under `root / str(seed)`, scored against its true string. Never raises: a
    failure is a row with a status."""
    try:
        string, settings = slice_b_hymn(seed)
        heard = hear(string, settings, Path(root) / str(seed), times=times, inputs=inputs)
        result = judge(heard, writer, max_tries, heard.folder / writer_name)
        score = result.score
        rows, lines = [], []
        for k, (res, phrase) in enumerate(zip(result.interpretation.phrases, score.phrases)):
            rows.append(PhraseRow(
                seed=seed, phrase_id=res.phrase_id, tries=len(res.tries), parsed=res.parsed, passed=res.passed,
                matched=phrase.matched, slots=phrase.slots, true_by_type=dict(phrase.true_by_type),
                matched_by_type=dict(phrase.matched_by_type), join_right=score.joins[k]))
            lines.append({
                "seed": seed, "phrase_id": res.phrase_id, "true": heard.string.phrases[k].notation,
                "final": res.notation, "parsed": res.parsed, "passed": res.passed,
                "tries": [{"notation": t.notation, "parsed": t.parsed, "passed": t.passed, "errors": list(t.errors),
                           "caveats": list(t.caveats)} for t in res.tries],
                "matched": phrase.matched, "slots": phrase.slots,
            })
        median = within = None
        if times != "synth":
            starts = start_error(heard.times, heard.truth.syllable_times)
            median, within = starts.median_error_s, starts.within_250
        pulse = tuple(float(r) for r in pulse_score(heard.truth.pulse_unit, heard.node_pulse))
        step = tuple(float(r) for r in step_score(heard.truth.step_size, heard.node_step))
        failed = sum(not p.passed for p in result.report.phrases)
        if dump is not None:
            dump.extend(lines)
        return HymnRow(seed, "done", "", tuple(rows), result.syllables.ok, median, within, pulse, step,
                       len(heard.node_pulse.sections), failed)
    except CallCapReached as error:
        return _unfinished_row(seed, "capped", str(error))
    except ReplayMiss as error:
        return _unfinished_row(seed, "unrecorded", str(error))
    except LLMError as error:  # the call failed: nothing about the chain was measured, so not judged
        if "limit" in str(error).lower():
            return _unfinished_row(seed, "limit", str(error))
        return _unfinished_row(seed, "error", _short(str(error)))
    except Exception as error:  # noqa: BLE001 - one hymn must never end a run; a node or code failure is judged
        return HymnRow(seed, "crash", f"{type(error).__name__}: {error}", _crash_rows(seed), False, None, None,
                       (), (), None, None)


def _prepare_one(seed: int, times: str, inputs: str, root: str, fresh: bool, hint_radius: float | None = None
                 ) -> int:
    """One seed's audio stages. A `spawn` worker starts with the node's settings as written, so `hint_radius`
    (`--onset-hint-radius`) is set here; None leaves the setting alone."""
    if hint_radius is not None:
        onset_config.HINT_RADIUS_S = hint_radius
    string, settings = slice_b_hymn(seed)
    hear(string, settings, Path(root) / str(seed), times=times, inputs=inputs, fresh=fresh)  # type: ignore[arg-type]
    return seed


def prepare(seeds: Sequence[int], times: Times, inputs: Inputs, root: Path, jobs: int, fresh: bool = False,
            hint_radius: float | None = None) -> None:
    """Runs the audio half of the chain for each seed, so the stage files are there. In a `spawn` pool when
    `jobs > 1`, else in this process. A seed that fails is left for `evaluate_seed`, which records it.
    `hint_radius`, if given, is the onset node's HINT_RADIUS_S in every worker."""
    if jobs <= 1:
        for seed in seeds:
            try:
                _prepare_one(seed, times, inputs, str(root), fresh, hint_radius)
            except Exception:  # noqa: BLE001
                pass
        return
    with ProcessPoolExecutor(jobs, mp_context=multiprocessing.get_context("spawn")) as pool:
        for future in [pool.submit(_prepare_one, s, times, inputs, str(root), fresh, hint_radius) for s in seeds]:
            try:
                future.result()
            except Exception:  # noqa: BLE001
                pass


def evaluate(seeds: Sequence[int], times: Times, inputs: Inputs, writer_name: str, workers: int, root: Path,
             recorder: Recorder | None, jobs: int = 1, held_out: bool = False, dump: list | None = None,
             fresh: bool = False, hint_radius: float | None = None) -> Summary:
    if writer_name == "baseline":
        writer, max_tries = BaselineWriter(), 1
    elif writer_name == "claude":
        if recorder is None:
            raise ValueError("the claude interpreter needs a recorder")
        writer, max_tries = ClaudeWriter(recorder), interpreter_config.MAX_TRIES
    else:
        raise ValueError(f"the interpreter is 'claude' or 'baseline', not {writer_name!r}")
    prepare(seeds, times, inputs, root, jobs, fresh, hint_radius=hint_radius)
    stopped = threading.Event()  # set by the first hymn that stops on a usage limit or a failed call
    with ThreadPoolExecutor(max(1, workers)) as pool:
        def one(seed: int) -> HymnRow:
            if getattr(recorder, "capped", False):  # no new hymn starts once a live call has been refused
                return _unfinished_row(seed, "capped", "a live call was refused by the cap before this hymn started")
            if stopped.is_set():  # nor after a usage limit or a failed call: each would send one more call
                return _unfinished_row(seed, "not started", "an earlier hymn stopped on a usage limit or a failed call")
            row = evaluate_seed(seed, times, inputs, writer, writer_name, max_tries, root, dump)
            if row.status in STOPPING:
                stopped.set()
            return row

        rows = list(pool.map(one, seeds))
    return Summary(times, inputs, writer_name, held_out, tuple(rows), getattr(recorder, "calls", 0))


def _gate_shaped(summary: Summary) -> bool:
    """Synthesiser times, node inputs and Claude: the gate's run, on the held-out seeds or on dev ones."""
    return summary.times == "synth" and summary.inputs == "node" and summary.writer == "claude"


def _bar_note(summary: Summary) -> str:
    return "" if _gate_shaped(summary) else REFERENCE


def _verdict_note(summary: Summary) -> str:
    if not _gate_shaped(summary):
        return REFERENCE
    return "" if summary.held_out else DEV_FIGURES


def _phrases(summary: Summary) -> list[PhraseRow]:
    return [p for h in summary.hymns for p in h.phrases]


def _judged(summary: Summary) -> list[HymnRow]:
    return [h for h in summary.hymns if h.status in ("done", "crash")]


def _unfinished(summary: Summary) -> int:
    """Hymns that are not judged: a crash is judged as failed phrases; a hymn that did not finish (a usage limit, a
    failed call, not started after either, the cap, a replay with no recording) is not."""
    return len(summary.hymns) - len(_judged(summary))


def bars(summary: Summary) -> list[tuple[str, bool]]:
    note = _bar_note(summary)
    unfinished = _unfinished(summary)
    names = ("every output parses", "every syllable once, in order, under its string", "tokens correct")
    if unfinished:
        return [(f"{n}: not judged: {unfinished} hymns unfinished{note}", False) for n in names]
    rows = _phrases(summary)
    judged = _judged(summary)
    n = len(rows)
    parsed = sum(p.parsed for p in rows)
    pages = sum(h.page_ok is True for h in judged)
    matched, slots = sum(p.matched for p in rows), sum(p.slots for p in rows)
    return [
        (f"every output parses: {parsed}/{n} phrases{note}", n > 0 and parsed == n),
        (f"every syllable once, in order, under its string: {pages}/{len(judged)} hymns{note}",
         bool(judged) and pages == len(judged)),
        (f"tokens correct: {matched}/{slots} = {_truncated(matched, slots):.3f} "
         f"(>= {_percent(TOKEN_BAR)}){note}", _holds(matched, slots, TOKEN_BAR)),
    ]


def _truncated(matched: int, slots: int) -> float:
    """The fraction cut (not rounded) to 3 decimals, so it never reads as the bar when the exact value is under it."""
    return matched * 1000 // slots / 1000 if slots else 0.0


def _within(value: float) -> bool:
    return not math.isnan(value) and abs(value - 1) <= TOLERANCE


def _hymn_line(h: HymnRow, synth_times: bool) -> str:
    if h.status not in ("done", "crash"):
        return f"seed {h.seed}: {h.status}: {h.message}"
    ps = h.phrases
    figures = (f"tokens {sum(p.matched for p in ps)}/{sum(p.slots for p in ps)}, "
               f"passed {sum(p.passed for p in ps)}/{len(ps)}, tries {[p.tries for p in ps]}, "
               f"page {'ok' if h.page_ok else 'failed'}")
    if not synth_times and h.start_median_s is not None and h.start_within_250 is not None:
        figures += f", starts: median {h.start_median_s * 1000:.0f} ms, within 250 ms {h.start_within_250:.3f}"
    if h.status == "crash":
        return f"seed {h.seed}: CRASH: {h.message}; {figures}"
    return f"seed {h.seed}: done, {figures}"


def _seed_set(summary: Summary) -> str:
    """The header's name for the seeds: the onset sets (8000-8099 dev, 8100-8199 held-out) by their range."""
    seeds = [h.seed for h in summary.hymns]
    if seeds and all(s in ONSET_HELD_OUT for s in seeds):
        return "onset held-out"
    if seeds and all(s in ONSET_DEV for s in seeds):
        return "onset dev"
    return "held-out" if summary.held_out else "dev"


def report_lines(summary: Summary) -> list[str]:
    """The report. While any hymn is unfinished, the bars are not judged and there is no verdict."""
    synth_times = summary.times == "synth"
    lines = [f"times: {summary.times}; inputs: {summary.inputs}; interpreter: {summary.writer}; "
             f"seeds: {_seed_set(summary)}"]
    lines.extend(_hymn_line(h, synth_times) for h in summary.hymns)
    rows = _phrases(summary)
    hist = {1: 0, 2: 0, 3: 0}
    fallback = crashed = 0
    for h in summary.hymns:
        if h.status == "crash":  # no try was made: not a fallback, which wrote the baseline after its last try
            crashed += len(h.phrases)
            continue
        for p in h.phrases:
            if not p.parsed:
                fallback += 1
            else:
                hist[min(max(p.tries, 1), 3)] += 1
    lines.append(f"tries: 1 try {hist[1]}, 2 tries {hist[2]}, 3 tries {hist[3]}, fallback {fallback}, "
                 f"crashed {crashed} (of {len(rows)})")
    types: dict[str, list[int]] = {}
    for p in rows:
        for t, count in p.true_by_type.items():
            entry = types.setdefault(t, [0, 0])
            entry[0] += p.matched_by_type.get(t, 0)
            entry[1] += count
    lines.append("tokens by type (matched/true): " + ", ".join(
        f"{t} {m}/{c}" for t, (m, c) in sorted(types.items())))
    joined = [p for p in rows if p.join_right is not None]
    lines.append(f"joins right: {sum(bool(p.join_right) for p in joined)}/{len(joined)}")
    judged = _judged(summary)
    under = [h.seed for h in judged
             if not _holds(sum(p.matched for p in h.phrases), sum(p.slots for p in h.phrases), TOKEN_BAR)]
    lines.append(f"hymns under {_percent(TOKEN_BAR)} tokens: {len(under)} of {len(judged)}"
                 + (f" (seeds {', '.join(map(str, under))})" if under else ""))
    done = [h for h in summary.hymns if h.status == "done"]
    pulse_ok = sum(_within(r) for h in done for r in h.pulse_ratios)
    pulse_n = sum(len(h.pulse_ratios) for h in done)
    step_ok = sum(_within(r) for h in done for r in h.step_ratios)
    step_n = sum(len(h.step_ratios) for h in done)
    found = Counter(min(h.pulse_sections, 3) for h in done if h.pulse_sections is not None)
    lines.append(f"node pulse: within 10% in {pulse_ok}/{pulse_n} true sections; sections found per hymn: "
                 f"1: {found[1]}, 2: {found[2]}, 3+: {found[3]}"
                 + (f", none: {found[0]}" if found[0] else ""))
    lines.append(f"node step: within 10% in {step_ok}/{step_n} true sections")
    if not synth_times:
        medians = [h.start_median_s for h in done if h.start_median_s is not None]
        shares = [h.start_within_250 for h in done if h.start_within_250 is not None]
        if medians and shares:
            lines.append(f"syllable starts ({summary.times}): median of hymn medians "
                         f"{statistics.median(medians) * 1000:.0f} ms; mean within-250 ms share "
                         f"{statistics.mean(shares):.3f} ({len(medians)} hymns)")
    lines.append(f"final round trip failed: {sum(h.report_failed or 0 for h in done)}/"
                 f"{sum(len(h.phrases) for h in done)} phrases")
    lines.append(f"live calls made: {summary.calls}")
    results = bars(summary)
    unfinished = _unfinished(summary)
    note = _verdict_note(summary)
    if unfinished:
        lines.extend(f"----  {label}" for label, _ in results)
        statuses = ", ".join(sorted({h.status for h in summary.hymns} - {"done", "crash"}))
        lines.append(f"unfinished: {unfinished} hymns ({statuses}) — rerun the same command to resume; recorded calls "
                     "replay and stage files are reused")
        lines.append(f"verdict: none: {unfinished} hymns unfinished{note}")
        return lines
    lines.extend(f"{'PASS' if ok else 'FAIL'}  {label}" for label, ok in results)
    lines.append("verdict: " + ("all bars hold" if all(ok for _, ok in results) else "a bar fails") + note)
    return lines


def _seeds_allowed(seeds: list[int], held_out: bool, onset_held_out: bool = False) -> bool:
    if held_out and onset_held_out:
        return False
    if held_out:
        return seeds == list(HELD_OUT)
    if onset_held_out:
        return all(s in ONSET_HELD_OUT for s in seeds)
    return all(s in DEV for s in seeds) or all(s in ONSET_DEV for s in seeds)


def _hint_refusal(hint: float | None, out_root: Path | None) -> str | None:
    """Why the run's onset hint radius can't go with its out-root, or None. Stage files are reused by their inputs
    alone, so a root made with one radius must never be run with another: `--onset-hint-radius` needs its own
    `--out-root` (never the default root, which holds the default radius's runs), and a root that holds
    HINT_FILE is run only with the radius written there."""
    if hint is not None and not (math.isfinite(hint) and hint >= 0):
        return f"--onset-hint-radius must be at least 0, not {hint}"
    if hint is not None and (out_root is None or out_root.resolve() == default_root().resolve()):
        return "--onset-hint-radius needs its own --out-root, not the default root"
    marker = out_root / HINT_FILE if out_root is not None else None
    if marker is None or not marker.is_file():
        return None
    made = marker.read_text(encoding="utf-8").strip()
    try:
        same = hint is not None and float(made) == hint
    except ValueError:
        same = False
    return None if same else f"this out-root was made with --onset-hint-radius {made}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hymnstring.slice_b.evaluate", description=__doc__.split("\n")[0])
    parser.add_argument("--first-seed", type=int, required=True)
    parser.add_argument("--count", type=int, default=1)
    parser.add_argument("--times", choices=("synth", "aligner", "aligner-like"), default="synth")
    parser.add_argument("--inputs", choices=("node", "true"), default="node")
    parser.add_argument("--interpreter", choices=("claude", "baseline"), default="claude")
    parser.add_argument("--held-out", action="store_true", help="the held-out run: exactly seeds 7500-7519")
    parser.add_argument("--onset-held-out", action="store_true",
                        help="the onset milestone's held-out run: seeds inside 8100-8199, zero calls")
    parser.add_argument("--workers", type=int, default=4, help="hymns interpreted at once")
    parser.add_argument("--jobs", type=int, default=1, help="processes for the audio half of the chain")
    parser.add_argument("--out-root", type=Path, default=None, help="default: <work>/slice-b")
    parser.add_argument("--store", type=Path, default=None,
                        help="recordings folder; default HYMNSTRING_LLM_STORE, else <work>/llm")
    parser.add_argument("--dump", type=Path, default=None, help="JSON lines, one per phrase")
    parser.add_argument("--fresh", action="store_true", help="run every audio stage again")
    parser.add_argument("--onset-hint-radius", type=float, default=None, metavar="S",
                        help="the onset node's HINT_RADIUS_S (0: the soft syllable start off); needs --out-root, "
                             "which then holds only runs with this radius")
    parser.add_argument("--max-calls", type=int, default=None,
                        help="cap on live Claude calls; required to record with --interpreter claude")
    parser.add_argument("--estimate", action="store_true",
                        help="print what the run would cost from its first-try prompts; no writer call, no score")
    parser.add_argument("--calls-per-phrase", type=float, default=1.07, help="estimate: calls per phrase (B4's rate)")
    parser.add_argument("--output-per-call", type=int, default=4000, help="estimate: output tokens per call")
    parser.add_argument("--chars-per-token", type=float, default=3.0, help="estimate: characters per input token")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return int(stop.code or 0)
    if args.count < 1:
        print("--count must be at least 1", file=sys.stderr)
        return 2
    seeds = list(range(args.first_seed, args.first_seed + args.count))
    if args.interpreter == "claude" and any(s in ONSET_DEV or s in ONSET_HELD_OUT for s in seeds):
        print("seeds 8000-8199 are zero-call ranges: use --interpreter baseline", file=sys.stderr)
        return 2
    if not _seeds_allowed(seeds, args.held_out, args.onset_held_out):
        if args.held_out and args.onset_held_out:
            print("--held-out and --onset-held-out cannot be used together", file=sys.stderr)
        elif args.onset_held_out:
            print(f"an onset held-out run needs seeds inside {ONSET_HELD_OUT.start}-{ONSET_HELD_OUT.stop - 1}, "
                  f"not {seeds[0]}..{seeds[-1]}", file=sys.stderr)
        elif args.held_out:
            print(f"a held-out run names exactly seeds {HELD_OUT.start}-{HELD_OUT.stop - 1} "
                  f"(--first-seed {HELD_OUT.start} --count {len(HELD_OUT)} --held-out), "
                  f"not {seeds[0]}..{seeds[-1]}", file=sys.stderr)
        else:
            print(f"seeds {seeds[0]}..{seeds[-1]} are not all dev seeds {DEV.start}-{DEV.stop - 1} "
                  "(the held-out seeds need --held-out)", file=sys.stderr)
        return 2
    if args.interpreter == "claude" and recording() and args.max_calls is None and not args.estimate:
        print("recording with --interpreter claude needs --max-calls N", file=sys.stderr)
        return 2
    root = args.out_root or default_root()
    refused = _hint_refusal(args.onset_hint_radius, args.out_root)
    if refused:
        print(refused, file=sys.stderr)
        return 2
    hint = args.onset_hint_radius
    if hint is not None:
        root.mkdir(parents=True, exist_ok=True)
        (root / HINT_FILE).write_text(f"{hint}\n", encoding="utf-8")
        onset_config.HINT_RADIUS_S = hint
    if args.estimate:
        prepare(seeds, args.times, args.inputs, root, args.jobs, args.fresh, hint_radius=hint)
        datas = []
        for seed in seeds:
            string, settings = slice_b_hymn(seed)
            heard = hear(string, settings, root / str(seed), times=args.times, inputs=args.inputs)
            datas.append(_interpreter_input(heard))
        label = f"hymns: {len(seeds)} (seeds {seeds[0]}..{seeds[-1]}), times: {args.times}, inputs: {args.inputs}"
        for line in estimate_from_inputs(datas, label, args.calls_per_phrase, args.output_per_call,
                                         args.chars_per_token):
            print(line)
        return 0
    recorder = None
    if args.interpreter == "claude":
        recorder = CappedRecorder(args.store or store(), args.max_calls)
    started = time.time()
    dump: list = []
    summary = evaluate(seeds, args.times, args.inputs, args.interpreter, args.workers, root, recorder, args.jobs,
                       args.held_out, dump, fresh=args.fresh, hint_radius=hint)
    for line in report_lines(summary):
        print(line)
    print(f"wall time: {time.time() - started:.0f} s")
    if args.dump:
        dump.sort(key=lambda d: d["seed"])  # stable: each hymn's phrases stay in order
        args.dump.parent.mkdir(parents=True, exist_ok=True)
        args.dump.write_text("".join(json.dumps(d, ensure_ascii=False) + "\n" for d in dump), encoding="utf-8")
    return 0 if all(ok for _, ok in bars(summary)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
