"""The hymn library from the command line: python -m hymnstring.library."""

import argparse
import json
import sys
from itertools import combinations
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from hymnstring.contracts import HymnText
from hymnstring.contracts.judgement import HymnString, ReviewRecord
from hymnstring.contracts.text import PreparedText
from hymnstring.library import Library, LibraryError, compare, default_root, same_hymn, skeleton
from hymnstring.text import TextError, prepare

T = TypeVar("T", bound=BaseModel)


class CommandError(Exception):
    """Something to report on one line and exit 2."""


def _one_line(message: object) -> str:
    return " ".join(str(message).split())


def _read_text(path: Path) -> str:
    try:
        return path.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise CommandError(f"{path}: cannot read: {_one_line(error)}") from error


def _load(path: Path, model: type[T]) -> T:
    raw = _read_text(path)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise CommandError(f"{path}: not JSON: {error}") from error
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        raise CommandError(f"{path}: not a {model.__name__}: {_one_line(error)}") from error


def _prepare(path: Path) -> PreparedText:
    try:
        return prepare(HymnText(text=_read_text(path), tradition="greco_bohairic"))
    except (TextError, ValidationError) as error:
        raise CommandError(f"{path}: {_one_line(error)}") from error


def _load_text(path: Path) -> PreparedText:
    """A --text file, which today's text prep must still read, as the library will."""
    text = _load(path, PreparedText)
    try:
        skeleton(text)
    except TextError as error:
        raise CommandError(f"{path}: text prep refuses it: {_one_line(error)}") from error
    return text


def _show(model: BaseModel | None) -> None:
    payload = model.model_dump(mode="json") if model else None
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _lookup(args: argparse.Namespace) -> int:
    _show(Library(args.library).lookup(_load_text(args.text)))
    return 0


def _add_string(args: argparse.Namespace) -> int:
    text, string = _load_text(args.text), _load(args.string, HymnString)
    _show(Library(args.library).add_string(text, string))
    return 0


def _add_correction(args: argparse.Namespace) -> int:
    text, correction = _load_text(args.text), _load(args.correction, ReviewRecord)
    _show(Library(args.library).add_correction(text, correction))
    return 0


def _hymn_of(path: Path) -> str:
    return path.stem.partition("-")[2]


def _cut(words: str) -> str:
    return words if len(words) <= 40 else words[:39] + "…"


def _margin(margin: int | None) -> str:
    return "none" if margin is None else str(margin)


def _check(args: argparse.Namespace) -> int:
    if not args.folder.is_dir():
        raise CommandError(f"{args.folder}: not a folder")
    skeletons = {}
    for path in sorted(args.folder.glob("*.txt")):
        if "-" not in path.stem:
            print(f"left out: {path}: the name has no '-', so it names no hymn", file=sys.stderr)
            continue
        try:
            skeletons[path] = skeleton(_prepare(path))
        except CommandError as error:
            print(f"left out: {error}", file=sys.stderr)
    pairs = wrong = 0
    for a, b in combinations(skeletons, 2):
        comparison = compare(skeletons[a], skeletons[b])
        expected, verdict = _hymn_of(a) == _hymn_of(b), same_hymn(comparison)
        pairs += 1
        wrong += expected != verdict
        line = (
            f"{a.name} {b.name} expected {'same' if expected else 'different'}"
            f" verdict {'same' if verdict else 'different'} score {comparison.score:.3f}"
            f" changes {len(comparison.word_changes)} spelling_margin {_margin(comparison.spelling_margin)}"
            f" change_margin {_margin(comparison.change_margin)}"
        )
        if comparison.word_changes:
            old, new = comparison.word_changes[0]
            line += f" first change {_cut(old)} -> {_cut(new)}"
        print(("WRONG " if expected != verdict else "") + line)
    print(f"{pairs} pairs, {wrong} wrong")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.library")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, run, *files: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name)
        sub.add_argument("--library", type=Path, default=default_root(), help="default: $HYMNSTRING_LIBRARY or work/library")
        for option in files:
            sub.add_argument(f"--{option}", type=Path, required=True, metavar="FILE")
        sub.set_defaults(run=run)
        return sub

    command("lookup", _lookup, "text")
    command("add-string", _add_string, "text", "string")
    command("add-correction", _add_correction, "text", "correction")
    command("check", _check).add_argument("folder", type=Path, metavar="DIR")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except CommandError as error:
        print(error, file=sys.stderr)
    except LibraryError as error:
        print(f"library: {_one_line(error)}", file=sys.stderr)
    except TextError as error:
        print(f"text: {_one_line(error)}", file=sys.stderr)
    except OSError as error:  # an unwritable --library, or one that is a file
        print(f"cannot read or write: {_one_line(error)}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
