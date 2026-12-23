"""The stand-in's commands (stand-in, not a cantor; no command here calls Claude):

- `packet --run RUN --reference REF --out DIR`: the blind reading packet;
- `pilot --run RUN --a A.json ... --b B.json ...`: the pilot figures and PASS/FAIL against the fixed bar;
- `settle-packet --run RUN --interpreter claude --packet DIR --a ... --b ... --out DIR --key FILE`: the unlabelled
  proposals for reader C, and the key (kept outside the packet) that says who wrote each.
"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from hymnstring.audio import AudioError
from hymnstring.contracts import HymnString, PreparedText, Sounds
from hymnstring.slice_c.standin.packets import packet_from_run
from hymnstring.slice_c.standin.pictures import PictureError
from hymnstring.slice_c.standin.readings import ReadingError, read_reading
from hymnstring.slice_c.standin.settle import PILOT_F1, PILOT_PHRASES, RATIO, SettleError, pilot, write_settling_packet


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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "pilot":
            return _pilot(args)
        if args.command == "settle-packet":
            return _settle_packet(args)
        out = packet_from_run(args.run, args.reference, args.out, png=not args.no_png)
    except (PictureError, AudioError, ReadingError, SettleError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"packet written to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
