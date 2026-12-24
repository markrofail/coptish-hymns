"""The stand-in's commands (stand-in, not a cantor; no command here calls Claude):

- `packet --run RUN --reference REF --out DIR`: the blind reading packet;
- `pilot --run RUN --a A.json ... --b B.json ...`: the pilot figures and PASS/FAIL against the fixed bar;
- `settle-packet --run RUN --interpreter claude --packet DIR --a ... --b ... --out DIR --key FILE`: the unlabelled
  proposals for reader C, and the key (kept outside the packet) that says who wrote each;
- `settle --run RUN --interpreter claude --a ... --b ... [--decisions C.json ...] --key KEY --reference REF --out DIR`:
  the settled references, the corrections, their traces to nodes and a report (all labelled stand-in);
- `done --run RUN --review DIR --reference REF`: the Done-when check, recomputed from the files (exit 1 if it fails).
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from pydantic import ValidationError

from hymnstring.audio import AudioError
from hymnstring.contracts import HymnString, PreparedText, RoundTripReport, Sounds
from hymnstring.harness import run_node
from hymnstring.nodes import round_trip_check
from hymnstring.nodes.lyric_aligner.evaluate import read_taps
from hymnstring.slice_b.stages import write_json
from hymnstring.slice_c.standin.compare import reader_step_by_verse, with_verse_steps, without_joins
from hymnstring.slice_c.standin.done import CORRECTIONS, REPORT, SETTLED, TRACES, check_done
from hymnstring.slice_c.standin.packets import packet_from_run
from hymnstring.slice_c.standin.pictures import PictureError
from hymnstring.slice_c.standin.readings import STAND_IN, ReadingError, read_reading
from hymnstring.slice_c.standin.settle import (
    PILOT_F1,
    PILOT_PHRASES,
    RATIO,
    SettleError,
    acceptance,
    corrections,
    pilot,
    proposals,
    read_decisions,
    read_key,
    settle,
    stand_in_string,
    write_settling_packet,
)
from hymnstring.slice_c.standin.trace import (
    BLAME_ORDER,
    TraceError,
    labelled,
    load_run,
    settled_to_json,
    trace_all,
    traces_json,
    with_causes,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m hymnstring.slice_c.standin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    packet = commands.add_parser("packet", help="build the pictures and files the blind readers get (zero calls)")
    packet.add_argument("--run", required=True, type=Path, help="the run folder of the chain")
    packet.add_argument("--reference", required=True, type=Path, help="the syllable starts (a taps file)")
    packet.add_argument("--out", required=True, type=Path, help="the packet folder")
    packet.add_argument("--no-png", action="store_true", help="write SVG only")
    check = commands.add_parser("pilot", help="check the two readers against the fixed pilot bar (zero calls)")
    check.add_argument("--run", required=True, type=Path, help="the run folder of the chain (for its text)")
    check.add_argument("--a", required=True, nargs="+", type=Path, help="reader A's part files")
    check.add_argument("--b", required=True, nargs="+", type=Path, help="reader B's part files")
    check.add_argument("--phrases", nargs="+", default=list(PILOT_PHRASES), help="the pilot phrases (p1 to p4)")
    settling = commands.add_parser("settle-packet", help="write the proposals reader C chooses between (zero calls)")
    settling.add_argument("--run", required=True, type=Path, help="the run folder of the chain")
    settling.add_argument("--interpreter", required=True, choices=("claude", "baseline"))
    settling.add_argument("--packet", required=True, type=Path, help="the reading packet (pictures, syllables)")
    settling.add_argument("--a", required=True, nargs="+", type=Path, help="reader A's part files")
    settling.add_argument("--b", required=True, nargs="+", type=Path, help="reader B's part files")
    settling.add_argument("--out", required=True, type=Path, help="the settling packet folder")
    settling.add_argument("--key", required=True, type=Path, help="where the answer key goes: outside --out")
    settle_cmd = commands.add_parser("settle", help="settle the references, write the corrections and trace them "
                                                    "to nodes (zero calls)")
    settle_cmd.add_argument("--run", required=True, type=Path, help="the run folder of the chain")
    settle_cmd.add_argument("--interpreter", required=True, choices=("claude", "baseline"))
    settle_cmd.add_argument("--a", required=True, nargs="+", type=Path, help="reader A's part files")
    settle_cmd.add_argument("--b", required=True, nargs="+", type=Path, help="reader B's part files")
    settle_cmd.add_argument("--decisions", nargs="*", default=[], type=Path, help="reader C's part files")
    settle_cmd.add_argument("--key", required=True, type=Path, help="the answer key written by settle-packet")
    settle_cmd.add_argument("--reference", required=True, type=Path, help="the syllable starts (a taps file)")
    settle_cmd.add_argument("--out", required=True, type=Path, help="the review folder")
    done = commands.add_parser("done", help="the Done-when check, recomputed from the files (zero calls)")
    done.add_argument("--run", required=True, type=Path, help="the run folder of the chain")
    done.add_argument("--interpreter", default="claude", choices=("claude", "baseline"))
    done.add_argument("--review", required=True, type=Path, help="the review folder written by settle")
    done.add_argument("--reference", required=True, type=Path, help="the syllable starts (a taps file)")
    return parser


def _stage(run: Path, name: str, model):
    try:
        return model.model_validate_json((run / name).read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise SettleError(f"cannot read {run / name}: {error}") from None


def _pilot(args) -> int:
    text = _stage(args.run, "text_prep.out.json", PreparedText)
    phrases = tuple(args.phrases)
    result = pilot(read_reading(args.a, text), read_reading(args.b, text), phrases)
    standard = phrases == PILOT_PHRASES
    print(f"pilot phrases: {' '.join(phrases)}" + ("" if standard else
          f" (NOT the real pilot, which is {' '.join(PILOT_PHRASES)})"))
    print(f"note-start F1 {result.f1:.3f} (bar {PILOT_F1:.2f}), unit ratio {result.unit_ratio:.3f}, "
          f"step ratio {result.step_ratio:.3f} (bar {RATIO}), tokens {result.tokens_matched}/{result.tokens_slots} "
          "(reported only)")
    print("PASS" if result.passes else "FAIL")
    return 0 if result.passes else 1


def _settle_packet(args) -> int:
    text = _stage(args.run, "text_prep.out.json", PreparedText)
    sounds = _stage(args.run, "pronunciation.out.json", Sounds)
    chain = _stage(args.run / args.interpreter, "hazzat_interpreter.out.json", HymnString)
    shown = write_settling_packet(chain, read_reading(args.a, text), read_reading(args.b, text), text, sounds,
                                  args.packet, args.out, args.key)
    print(f"settling packet written to {args.out}: {len(shown)} phrases for reader C; key at {args.key}")
    return 0


def _pct(part: int, whole: int) -> str:
    return f"{part}/{whole}" + (f" ({100 * part / whole:.1f}%)" if whole else "")


def _round_trip(files, string: HymnString) -> tuple[int, int, list[str]]:
    """The round-trip node on `string` with the step and pulse of `files`: passed, total, failed phrase ids."""
    report = RoundTripReport.model_validate(run_node(round_trip_check.NODE, {
        "string": string.model_dump(mode="json"), "text": files.text.model_dump(mode="json"),
        "pitch_track": files.track.model_dump(mode="json"), "pulse_unit": files.pulse.model_dump(mode="json"),
        "step_size": files.step.model_dump(mode="json"), "syllable_times": files.times.model_dump(mode="json")}))
    failed = [c.phrase_id for c in report.phrases if not c.passed]
    return len(report.phrases) - len(failed), len(report.phrases), failed


def _shown(figures: tuple[int, int, list[str]]) -> str:
    passed, total, failed = figures
    return f"{passed}/{total}" + (f" (fail: {', '.join(failed)})" if failed else "")


def _round_trip_lines(run: Path, interpreter: str, chain: HymnString, settled, a, b) -> list[str]:
    """The round trip of the stand-in's string against the chain's, joined as written and like for like (D14 ledger,
    final review I1). Reported only: stand-in, not a cantor, and not a quality comparison."""
    string, why = stand_in_string(chain, settled)
    if string is None:
        return [f"Stand-in string round trip (joined, as the chain's): not assembled, so not checked: {why}"]
    files = load_run(run, interpreter)
    try:
        joined = (_round_trip(files, string), _round_trip(files, chain))
        flat = (_round_trip(files, without_joins(string)), _round_trip(files, without_joins(chain)))
        own = with_verse_steps(files, reader_step_by_verse(a, b, files.text))
        redrawn = (_round_trip(own, without_joins(string)), _round_trip(own, without_joins(chain)))
    except Exception as error:  # noqa: BLE001 - reported, never fatal to the review files
        return [f"Stand-in string round trip: assembled but the round trip could not run: "
                f"{type(error).__name__}: {error}"]
    return [
        f"Stand-in string round trip (joined, as the chain's; the chain's joins are kept on phrase-relative readings, "
        f"so drift builds up and this is not like for like): stand-in string {_shown(joined[0])}; "
        f"chain's string {_shown(joined[1])}",
        f"Round trip, like for like, joins dropped (every phrase its own chain; stand-in, not a cantor): "
        f"stand-in string {_shown(flat[0])}; chain's string {_shown(flat[1])}",
        f"Round trip, joins dropped and redrawn with the stand-in's own step (the median of the readers' step_cents "
        f"for each verse): stand-in string {_shown(redrawn[0])}; chain's string {_shown(redrawn[1])}",
        "The interpreter retried each phrase (up to 3 tries) against this very round trip, so the chain's string was "
        "selected against it and the stand-in's was not: neither figure is a quality comparison.",
    ]


def _settle(args) -> int:
    text = _stage(args.run, "text_prep.out.json", PreparedText)
    sounds = _stage(args.run, "pronunciation.out.json", Sounds)
    chain = _stage(args.run / args.interpreter, "hazzat_interpreter.out.json", HymnString)
    a, b = read_reading(args.a, text), read_reading(args.b, text)
    key = read_key(args.key)
    full = proposals(chain, a, b, text, sounds)
    shown = {pid: full[pid] for pid in key if pid in full}
    decisions = read_decisions(args.decisions, text, shown) if args.decisions else {}
    settled = settle(chain, a, b, full, decisions, text, sounds, key=key)
    starts = read_taps(args.reference, text)
    run = load_run(args.run, args.interpreter)
    traces = trace_all(run, settled, starts)
    records = with_causes(corrections(chain, settled, text), traces)
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / SETTLED, labelled("phrases", settled_to_json(settled)))
    write_json(out / CORRECTIONS, [r.model_dump(mode="json") for r in records])
    write_json(out / TRACES, labelled("traces", traces_json(traces)))

    figures = acceptance(chain, settled, text)
    by_how = Counter(s.decided_by for s in settled.values())
    unreviewed = [pid for pid, s in settled.items() if s.decided_by == "unreviewed"]
    by_node = {node: [r.phrase_id for r in records if r.caused_by == node] for node in BLAME_ORDER}
    try:
        pil = pilot(a, b)
        pilot_line = (f"note-start F1 {pil.f1:.3f} (bar {PILOT_F1:.2f}), unit ratio {pil.unit_ratio:.3f}, "
                      f"step ratio {pil.step_ratio:.3f} (bar {RATIO}): {'PASS' if pil.passes else 'FAIL'}")
    except SettleError as error:
        pilot_line = f"not available: {error}"
    skipped = [f"{t.phrase_id} syllable {y.syllable}" for t in traces for y in t.syllables
               for c in y.checks if c.skipped]
    sources = Counter()
    for pid, d in decisions.items():
        if d.choice in ("own", "none"):
            sources[d.choice] += 1
        else:
            sources["+".join(key[pid][d.choice]["sources"])] += 1
    lines = [
        f"Stand-in review report (stand-in, not a cantor; readers {a.reader}, {b.reader} and C): {args.run}",
        f"label: {STAND_IN}",
        f"Acceptance: phrases {_pct(figures.phrases_accepted, figures.phrases_reviewed)}, syllables "
        f"{_pct(figures.syllables_accepted, figures.syllables_reviewed)}, tokens "
        f"{_pct(figures.tokens_matched, figures.tokens_slots)}",
        f"Settled by: agreement {by_how['agreement']}, adjudicator {by_how['adjudicator']}, "
        f"unreviewed {by_how['unreviewed']}" + (f" ({', '.join(unreviewed)})" if unreviewed else ""),
        f"Pilot: {pilot_line}",
        "C's choices by source: " + (", ".join(f"{k} {v}" for k, v in sorted(sources.items())) or "none"),
        f"Corrections: {len(records)}",
        "Skipped aligner checks (no reference start): " + (", ".join(skipped) or "none"),
        "Corrections by node: " + ", ".join(
            f"{node} {len(ids)}" + (f" ({', '.join(ids)})" if ids else "") for node, ids in by_node.items()),
        *_round_trip_lines(args.run, args.interpreter, chain, settled, a, b),
    ]
    (out / REPORT).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0


def _done(args) -> int:
    text = _stage(args.run, "text_prep.out.json", PreparedText)
    report = check_done(args.run, args.review, read_taps(args.reference, text), args.interpreter)
    print("\n".join(report.report_lines()))
    return 0 if report.holds else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "pilot":
            return _pilot(args)
        if args.command == "settle-packet":
            return _settle_packet(args)
        if args.command == "settle":
            return _settle(args)
        if args.command == "done":
            return _done(args)
        out = packet_from_run(args.run, args.reference, args.out, png=not args.no_png)
    except (PictureError, AudioError, ReadingError, SettleError, TraceError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"packet written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
