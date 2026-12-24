"""The pipeline app from the command line.

    python -m hymnstring.app [--port N] [--no-browser] [--library DIR]

Serves the page on 127.0.0.1, prints its address and opens it in the browser. Ctrl-C, closing the Terminal window and `kill` stop a run in progress and exit. A second start finds the
first and opens its page instead.
"""

import argparse
import fcntl
import os
import signal
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path

from hymnstring.app.jobs import Runner, app_root, clear_incoming
from hymnstring.app.server import make_server
from hymnstring.slice_a.run import work_dir


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hymnstring.app", description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=0, help="the port on 127.0.0.1 (default: any free one)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the page in the browser")
    parser.add_argument("--library", type=Path, default=None,
                        help="the hymn library folder the review page saves fixes to (default: work/library)")
    return parser


def _hold_lock(root: Path):
    """The open lock file, exclusively locked for as long as it stays open; None if another app holds it."""
    root.mkdir(parents=True, exist_ok=True)
    handle = (root / "app.lock").open("a+", encoding="utf-8")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    return handle


def _running_address(root: Path) -> str:
    try:
        return (root / "app.lock").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _stop_on(signum, frame):
    raise KeyboardInterrupt  # closing the Terminal window (SIGHUP) or `kill` (SIGTERM) stops the run like Ctrl-C


def main(argv: list[str] | None = None, on_ready: Callable | None = None) -> int:
    args = _parser().parse_args(sys.argv[1:] if argv is None else argv)
    if not 0 <= args.port <= 65535 or 0 < args.port < 1024:
        print(f"--port {args.port}: use 1024 to 65535 (or 0 for any free port)", file=sys.stderr)
        return 2
    root = app_root()
    lock = _hold_lock(root)
    if lock is None:
        address = _running_address(root)
        print(f"the app is already running at {address}" if address else "the app is already running", flush=True)
        if address and not args.no_browser:
            webbrowser.open(address)
        return 0
    old_handlers = {}
    if threading.current_thread() is threading.main_thread():
        for name in ("SIGTERM", "SIGHUP"):
            old_handlers[getattr(signal, name)] = signal.signal(getattr(signal, name), _stop_on)
    try:
        return _serve(args, root, lock, on_ready)
    finally:
        for signum, handler in old_handlers.items():
            signal.signal(signum, handler)
        lock.close()


def _serve(args, root: Path, lock, on_ready) -> int:
    store = Path(os.environ.get("HYMNSTRING_LLM_STORE") or work_dir() / "llm")
    library = args.library if args.library is not None else work_dir() / "library"
    clear_incoming(root)
    runner = Runner(root, store=store, library=library)
    try:
        server = make_server(runner, root, port=args.port)
    except OSError as error:
        runner.close()
        print(f"cannot listen on 127.0.0.1:{args.port}: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    address = f"http://127.0.0.1:{server.server_address[1]}/"
    lock.seek(0)
    lock.truncate()
    lock.write(address)
    lock.flush()
    print(address, flush=True)
    try:
        if not args.no_browser:
            webbrowser.open(address)
        if on_ready is not None:
            on_ready(server)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        runner.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
