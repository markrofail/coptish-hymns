"""The pipeline app from the command line.

    python -m hymnstring.app [--port N] [--no-browser] [--library DIR]

Serves the page on 127.0.0.1, prints its address and opens it in the browser. Ctrl-C stops a run in progress and exits.
"""

import argparse
import os
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path

from hymnstring.app.jobs import Runner, app_root
from hymnstring.app.server import make_server
from hymnstring.slice_a.run import work_dir


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.app", description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=0, help="the port on 127.0.0.1 (default: any free one)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page in the browser")
    parser.add_argument("--library", type=Path, default=None,
                        help="the hymn library folder the review page saves fixes to (default: work/library)")
    return parser


def main(argv: list[str] | None = None, on_ready: Callable | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    if not 0 <= args.port <= 65535 or 0 < args.port < 1024:
        print(f"--port {args.port}: use 1024 to 65535 (or 0 for any free port)", file=sys.stderr)
        return 2
    store = Path(os.environ.get("HYMNSTRING_LLM_STORE") or work_dir() / "llm")
    library = args.library if args.library is not None else work_dir() / "library"
    root = app_root()
    runner = Runner(root, store=store, library=library)
    try:
        server = make_server(runner, root, port=args.port)
    except OSError as error:
        runner.close()
        print(f"cannot listen on 127.0.0.1:{args.port}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    print(address, flush=True)
    if not args.no_browser:
        webbrowser.open(address)
    if on_ready is not None:
        on_ready(server)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        runner.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
