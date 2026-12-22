"""The review page's local server: the page and the recording, on 127.0.0.1 only.

Every request must name this server in its Host header, and an Origin header, when
present, must be this server too. That refuses other websites and DNS rebinding.
"""

import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hymnstring.contracts.audio import Recording, SyllableTimes
from hymnstring.contracts.judgement import HymnString, RoundTripReport
from hymnstring.contracts.text import PreparedText
from hymnstring.review.page import build_page

_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg"}
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK = 1 << 16


@dataclass
class Session:
    string: HymnString
    text: PreparedText
    library_root: Path
    report: RoundTripReport | None = None
    recording: Recording | None = None
    syllable_times: SyllableTimes | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def check_origin(host: str | None, origin: str | None, port: int) -> bool:
    """True when Host names this server and Origin, if sent, is this server over http."""
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if host not in allowed:
        return False
    return origin is None or origin in {f"http://{name}" for name in allowed}


def _handler_for(session: Session):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, format, *args):
            pass

        def _send(self, status: int, body: bytes = b"", headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _checked(self) -> bool:
            port = self.server.server_address[1]
            if check_origin(self.headers.get("Host"), self.headers.get("Origin"), port):
                return True
            self._send(403, b"forbidden", {"Content-Type": "text/plain; charset=utf-8"})
            return False

        def do_GET(self) -> None:
            if not self._checked():
                return
            path = self.path.split("?", 1)[0]
            if path == "/":
                self._page()
            elif path == "/audio":
                self._audio()
            else:
                self._send(404, b"not found", {"Content-Type": "text/plain; charset=utf-8"})

        do_HEAD = do_GET

        def _page(self) -> None:
            with session.lock:
                page = build_page(
                    session.string,
                    report=session.report,
                    recording=session.recording,
                    syllable_times=session.syllable_times,
                    over_http=True,
                )
            self._send(
                200,
                page.encode("utf-8"),
                {"Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-store"},
            )

        def _audio(self) -> None:
            recording = session.recording
            path = Path(recording.path) if recording else None
            if path is None or not path.is_file():
                self._send(404, b"no recording", {"Content-Type": "text/plain; charset=utf-8"})
                return
            size = path.stat().st_size
            headers = {
                "Content-Type": _TYPES.get(path.suffix.lower(), "application/octet-stream"),
                "Accept-Ranges": "bytes",
                "Cache-Control": "no-store",
            }
            start, end, status = 0, size - 1, 200
            requested = self.headers.get("Range")
            if requested:
                match = _RANGE.match(requested.strip())
                if match and (match.group(1) or match.group(2)):
                    first, last = match.groups()
                    if first:
                        start = int(first)
                        end = min(int(last), size - 1) if last else size - 1
                    else:
                        start = max(size - int(last), 0)
                    if start >= size or start > end:
                        self._send(416, b"", {**headers, "Content-Range": f"bytes */{size}"})
                        return
                    status = 206
                    headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            length = end - start + 1
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(length))
            self.end_headers()
            if self.command == "HEAD":
                return
            with path.open("rb") as source:
                source.seek(start)
                left = length
                while left > 0:
                    chunk = source.read(min(_CHUNK, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)

    return Handler


def make_server(session: Session, *, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(session))
    server.daemon_threads = True
    return server
