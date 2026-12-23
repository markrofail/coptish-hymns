"""`python -m hymnstring.slice_c.standin packet --run RUN --reference REF --out DIR`: the blind reading packet."""

import argparse
import sys
from pathlib import Path

from hymnstring.audio import AudioError
from hymnstring.slice_c.standin.packets import packet_from_run
from hymnstring.slice_c.standin.pictures import PictureError


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m hymnstring.slice_c.standin", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    packet = commands.add_parser("packet", help="build the pictures and files the blind readers get (zero calls)")
    packet.add_argument("--run", required=True, type=Path, help="the run folder of the chain")
    packet.add_argument("--reference", required=True, type=Path, help="the syllable starts (a taps file)")
    packet.add_argument("--out", required=True, type=Path, help="the packet folder")
    packet.add_argument("--no-png", action="store_true", help="write SVG only")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        out = packet_from_run(args.run, args.reference, args.out, png=not args.no_png)
    except (PictureError, AudioError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"packet written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
