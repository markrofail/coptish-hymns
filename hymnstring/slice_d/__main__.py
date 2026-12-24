import argparse
import sys
from pathlib import Path

from hymnstring.library import LibraryError
from hymnstring.review.fixes import FixRefused
from hymnstring.slice_d.feed import feed, read_corrections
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
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.command == "feed":
            fed = feed(args.run, read_corrections(args.corrections), args.library, interpreter=args.interpreter)
            print(f"saved {len(fed.phrases)} stand-in corrections (stand-in, not a cantor) to {fed.library}: "
                  f"{' '.join(fed.phrases)}")
        else:
            names = prepare_run(args.source, args.out)
            print(f"copied {len(names)} stage files from {args.source} to {args.out}")
    except (SliceDError, FixRefused, LibraryError, OSError, ValueError) as error:
        print(f"error: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
