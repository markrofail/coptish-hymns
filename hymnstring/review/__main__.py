"""The review page from the command line.

    python -m hymnstring.review --in render_input.json --text prepared_text.json --library DIR [--port N]

Writes the page to the input's out_path (a local file for read-only playback), then serves it and
the recording on 127.0.0.1 and prints one line, the page's address. Ctrl-C stops it.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from hymnstring.contracts import RenderInput
from hymnstring.contracts.text import PreparedText
from hymnstring.harness import ContractError
from hymnstring.library import default_root
from hymnstring.nodes.render import run as render
from hymnstring.review.server import Session, make_server

T = TypeVar("T", bound=BaseModel)


class CommandError(Exception):
    """Something to report on one line and exit 2."""


def _one_line(message: object) -> str:
    return " ".join(str(message).split())


def _load(path: Path, model: type[T]) -> T:
    try:
        raw = path.read_text("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise CommandError(f"{path}: cannot read: {_one_line(error)}") from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise CommandError(f"{path}: not JSON: {error}") from error
    try:
        return model.model_validate(payload)
    except ValidationError as error:
        raise CommandError(f"{path}: not a {model.__name__}: {_one_line(error)}") from error


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.review", description=__doc__.split("\n\n")[0])
    parser.add_argument("--in", dest="input", type=Path, required=True, help="a RenderInput JSON file")
    parser.add_argument("--text", type=Path, required=True, help="a PreparedText JSON file")
    parser.add_argument("--library", type=Path, default=None, help="the hymn library folder (default: the usual one)")
    parser.add_argument("--port", type=int, default=0, help="the port on 127.0.0.1 (default: any free one)")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        given = _load(args.input, RenderInput)
        text = _load(args.text, PreparedText)
        if not 0 <= args.port <= 65535:
            raise CommandError(f"--port {args.port}: not a port")
        try:
            render(given)
        except ContractError as error:
            raise CommandError(_one_line(error)) from error
        session = Session(
            string=given.string,
            text=text,
            library_root=args.library if args.library is not None else default_root(),
            report=given.report,
            recording=given.recording,
            syllable_times=given.syllable_times,
        )
        try:
            server = make_server(session, port=args.port)
        except OSError as error:
            raise CommandError(f"cannot listen on 127.0.0.1:{args.port}: {_one_line(error)}") from error
    except CommandError as error:
        print(error, file=sys.stderr)
        return 2
    print(f"http://127.0.0.1:{server.server_address[1]}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
