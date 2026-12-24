"""The review page from the command line.

    python -m hymnstring.review --in render_input.json --text prepared_text.json --library DIR [--recording SHA] [--port N]
    python -m hymnstring.review demo [--out DIR]     a synthetic session to try the page on

Writes the page to the input's out_path (a local file for read-only playback), then serves it and
the recording on 127.0.0.1 and prints one line, the page's address. Ctrl-C stops it.

After a restart the page starts from the --in string, not from the saved fixes, so corrections do not
chain across restarts. A Slice C run given `--library DIR` shows them to the interpreter (Slice D).
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from hymnstring.contracts import RenderInput
from hymnstring.contracts.text import PreparedText
from hymnstring.harness import ContractError
from hymnstring.library import LibraryError, default_root, skeleton
from hymnstring.library.store import _folder_name
from hymnstring.nodes.render import run as render
from hymnstring.review.server import Session, make_server
from hymnstring.text import TextError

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
    parser.add_argument("--recording", default=None, help="the audio file's sha256 (64 lowercase hex): fixes name it and the page can mark phrases right")
    parser.add_argument("--port", type=int, default=0, help="the port on 127.0.0.1 (default: any free one)")
    return parser


def _check_text_for_library(path: Path, text: PreparedText) -> None:
    """Refuses now what the library would refuse on the first save: a fingerprint that names no folder,
    or a text that today's text prep won't read. Both checks are the library's own."""
    try:
        _folder_name(text.fingerprint)
    except LibraryError as error:
        raise CommandError(f"{path}: {_one_line(error)}") from error
    try:
        skeleton(text)
    except TextError as error:
        raise CommandError(f"{path}: text prep refuses it: {_one_line(error)}") from error


def _check_recording(claimed: str, given: RenderInput) -> None:
    """--recording must be the digest of the audio this page serves, or fixes would name the wrong recording."""
    if given.recording is None:
        raise CommandError("--recording: the input names no recording to check it against")
    from hymnstring.slice_c.stages import audio_digest

    try:
        actual = audio_digest(Path(given.recording.path))
    except OSError as error:
        raise CommandError(f"--recording: cannot read the audio {given.recording.path}: {_one_line(error)}") from error
    if actual != claimed:
        raise CommandError(f"--recording {claimed}: the audio {given.recording.path} has sha256 {actual}")


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["demo"]:
        from hymnstring.review.demo import main as demo_main

        return demo_main(argv[1:])
    args = _parser().parse_args(argv)
    try:
        given = _load(args.input, RenderInput)
        text = _load(args.text, PreparedText)
        _check_text_for_library(args.text, text)
        if args.recording is not None and not re.fullmatch(r"[0-9a-f]{64}", args.recording):
            raise CommandError("--recording: not a sha256 (64 lowercase hex characters)")
        if args.recording is not None:
            _check_recording(args.recording, given)
        if not 0 <= args.port <= 65535:
            raise CommandError(f"--port {args.port}: not a port")
        if 0 < args.port < 1024:
            raise CommandError(f"--port {args.port}: use 1024 or above (browsers omit :80, so the Host check would refuse every request)")
        try:
            render(given)
        except (ContractError, OSError) as error:
            raise CommandError(_one_line(error)) from error
        session = Session(
            string=given.string,
            text=text,
            library_root=args.library if args.library is not None else default_root(),
            report=given.report,
            recording=given.recording,
            syllable_times=given.syllable_times,
            recording_sha256=args.recording,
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
