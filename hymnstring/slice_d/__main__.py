import argparse
import json
import sys
from pathlib import Path

from hymnstring.contracts import PreparedText
from hymnstring.library import Library, LibraryError
from hymnstring.slice_d import compare as cmp
from hymnstring.review.fixes import FixRefused
from hymnstring.slice_d.feed import feed, read_corrections, read_recording
from hymnstring.slice_c.standin.readings import ReadingError, read_reading
from hymnstring.slice_c.standin.settle import SettleError, read_key
from hymnstring.slice_d.reuse import write_retest_packet, write_run2_packet
from hymnstring.slice_d.folders import SliceDError, prepare_run, refuse_inside_slice_c


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.slice_d")
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("feed", help="save stand-in corrections into a library")
    f.add_argument("--run", type=Path, required=True)
    f.add_argument("--corrections", type=Path, required=True)
    f.add_argument("--library", type=Path, required=True)
    f.add_argument("--interpreter", default="claude")
    f.add_argument("--approvals", type=Path, help="a review's settled.json: its accepted phrases are approved")
    p = sub.add_parser("prepare", help="copy run 1's stage files into a run-2 folder")
    p.add_argument("--from", dest="source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    k = sub.add_parser("compare", help="the Done-when and the honesty figures for run 2 against run 1")
    for flag in ("run1", "review1", "run2", "review2", "library"):
        k.add_argument(f"--{flag}", type=Path, required=True)
    k.add_argument("--reused", type=Path)
    k.add_argument("--a", nargs="+", type=Path)
    k.add_argument("--b", nargs="+", type=Path)
    k.add_argument("--d", nargs="+", type=Path)
    k.add_argument("--retest-old", nargs="+", type=Path)
    k.add_argument("--retest-new", nargs="+", type=Path)
    k.add_argument("--interpreter", default="claude")
    k.add_argument("--out", type=Path)
    for name, helptext in (("settle-packet", "run 2's packet: ask C only about phrases whose proposals changed"),
                           ("retest-packet", "run 1's packet for chosen phrases, to ask C again")):
        c = sub.add_parser(name, help=helptext)
        c.add_argument("--run", type=Path, required=True)
        c.add_argument("--packet", type=Path, required=True)
        c.add_argument("--a", nargs="+", type=Path, required=True)
        c.add_argument("--b", nargs="+", type=Path, required=True)
        c.add_argument("--old-key", type=Path, required=True)
        c.add_argument("--out", type=Path, required=True)
        c.add_argument("--key", type=Path, required=True)
        c.add_argument("--interpreter", default="claude")
        if name == "settle-packet":
            c.add_argument("--old-decisions", nargs="+", type=Path, required=True)
            c.add_argument("--reused", type=Path, required=True)
        else:
            c.add_argument("--phrases", nargs="+", required=True)
    return parser


def _readers(args):
    try:
        text = PreparedText.model_validate_json((args.run / "text_prep.out.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SliceDError(f"{args.run}: cannot read the text: {error}") from None
    return read_reading(args.a, text), read_reading(args.b, text)


def _compare(args) -> int:
    if args.out is not None:
        refuse_inside_slice_c(args.out, "--out")
    if bool(args.retest_old) != bool(args.retest_new):
        raise SliceDError("--retest-old and --retest-new go together")
    if args.d and not (args.a and args.b):
        raise SliceDError("--d needs --a and --b (the ceiling)")
    count1 = cmp.count_run(args.run1, args.review1, args.interpreter)
    count2 = cmp.count_run(args.run2, args.review2, args.interpreter)
    evidence = cmp.evidence_differences(args.run1, args.run2, args.interpreter)
    text = PreparedText.model_validate_json((args.run2 / "text_prep.out.json").read_text(encoding="utf-8"))
    entry = Library(args.library).lookup(text)
    reused: list[str] = []
    if args.reused:
        try:
            reused = [e["phrase_id"] for e in json.loads(args.reused.read_text(encoding="utf-8"))["decisions"]]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise SliceDError(f"{args.reused}: not a decisions file: {error!r}") from None
    rows = cmp.phrase_rows(args.run1, args.review1, args.run2, args.review2, entry, reused, args.interpreter)
    held = None
    if args.d:
        d, a, b = (read_reading(files, text) for files in (args.d, args.a, args.b))
        held = cmp.held_out(args.run1, args.run2, d, a, b, args.interpreter)
    again = cmp.retest(args.retest_old, args.retest_new, text) if args.retest_old else None
    (p1, n), (p2, _) = (cmp.round_trip_passed(r, args.interpreter) for r in (args.run1, args.run2))
    done = cmp.DoneWhen(count1, count2, tuple(evidence))
    reuse = cmp.reuse_counts(args.run2, args.interpreter, required=cmp.names_recording(args.run2, args.interpreter))
    report = "\n".join(cmp.report_lines(done, rows, held, again, (p1, p2, n), reuse)) + "\n"
    print(report, end="")
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
    return 0 if done.holds else 1


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "feed":
            fed = feed(args.run, read_corrections(args.corrections), args.library, interpreter=args.interpreter,
                       approvals=args.approvals)
            print(f"saved {len(fed.phrases)} stand-in corrections and {fed.approvals} stand-in approvals "
                  f"(stand-in, not a cantor) for recording {read_recording(args.run)[:8]}")
        elif args.command == "compare":
            return _compare(args)
        elif args.command == "settle-packet":
            a, b = _readers(args)
            got = write_run2_packet(args.run, args.interpreter, args.packet, a, b, read_key(args.old_key),
                                    args.old_decisions, args.out, args.key, args.reused)
            print(f"reused {len(got.reused)} decisions (proposals unchanged): {' '.join(got.reused)}; "
                  f"ask C about {len(got.ask)} phrases: {' '.join(got.ask)} (stand-in, not a cantor)")
        elif args.command == "retest-packet":
            a, b = _readers(args)
            got = write_retest_packet(args.run, args.interpreter, args.packet, a, b, read_key(args.old_key),
                                      args.phrases, args.out, args.key)
            print(f"retest packet for {' '.join(got)} (stand-in, not a cantor)")
        else:
            names = prepare_run(args.source, args.out)
            print(f"copied {len(names)} stage files from {args.source} to {args.out}")
    except (SliceDError, ReadingError, SettleError, FixRefused, LibraryError, OSError, ValueError) as error:
        print(f"error: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    except Exception as error:  # exit 1 means "does not hold", so a crash must not look like a result
        print(f"error: unexpected {type(error).__name__}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
