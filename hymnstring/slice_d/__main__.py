import argparse
import sys
from pathlib import Path

from hymnstring.contracts import PreparedText
from hymnstring.library import LibraryError
from hymnstring.review.fixes import FixRefused
from hymnstring.slice_d.feed import feed, read_corrections
from hymnstring.slice_c.standin.readings import ReadingError, read_reading
from hymnstring.slice_c.standin.settle import SettleError, read_key
from hymnstring.slice_d.reuse import write_retest_packet, write_run2_packet
from hymnstring.slice_d.folders import SliceDError, prepare_run


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.slice_d")
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("feed", help="save stand-in corrections into a library")
    f.add_argument("--run", type=Path, required=True)
    f.add_argument("--corrections", type=Path, required=True)
    f.add_argument("--library", type=Path, required=True)
    f.add_argument("--interpreter", default="claude")
    p = sub.add_parser("prepare", help="copy run 1's stage files into a run-2 folder")
    p.add_argument("--from", dest="source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "feed":
            fed = feed(args.run, read_corrections(args.corrections), args.library, interpreter=args.interpreter)
            print(f"saved {len(fed.phrases)} stand-in corrections (stand-in, not a cantor) to {fed.library}: "
                  f"{' '.join(fed.phrases)}")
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
