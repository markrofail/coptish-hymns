"""The review page's local server: the page and the recording, on 127.0.0.1 only.

Every request must name this server in its Host header, and an Origin header, when
present, must be this server too. That refuses other websites and DNS rebinding.
"""

import json
import re
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from hymnstring.contracts.audio import Recording, SyllableTimes
from hymnstring.contracts.judgement import HymnString, ReviewRecord, RoundTripReport
from hymnstring.contracts.text import PreparedText
from hymnstring.library import Library, LibraryError
from hymnstring.review.fixes import FixRefused, apply_fix
from hymnstring.review.page import build_page

_TYPES = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
}
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")
_CHUNK = 1 << 16
_MAX_BODY = 64 * 1024
_DRAIN = 1 << 20  # an oversize body is read and thrown away up to this much, so the refusal reaches the client


@dataclass
class Session:
    string: HymnString
    text: PreparedText
    library_root: Path
    report: RoundTripReport | None = None
    recording: Recording | None = None
    syllable_times: SyllableTimes | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def save_fix(session: Session, *, phrase_id: str, after: str, comment: str, reviewer: str) -> tuple[ReviewRecord, str]:
    """The one write path for a fix: apply it, record it in the library, then update the session.

    Raises FixRefused, LibraryError or OSError unchanged; when it raises, session.string is unchanged.
    Returns the review record and the phrase's new canonical notation.
    """
    with session.lock:
        new, record = apply_fix(
            session.string,
            session.text,
            phrase_id=phrase_id,
            after=after,
            comment=comment,
            reviewer=reviewer,
        )
        Library(session.library_root).add_correction(session.text, record)
        session.string = new
    notation = next(p.notation for p in new.phrases if p.phrase_id == record.phrase_id)
    return record, notation


def check_origin(host: str | None, origin: str | None, port: int) -> bool:
    """True when Host names this server and Origin, if sent, is this server over http."""
    allowed = {f"127.0.0.1:{port}", f"localhost:{port}"}
    if host not in allowed:
        return False
    return origin is None or origin in {f"http://{name}" for name in allowed}


def _handler_for(session: Session):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"
        timeout = 30  # seconds a slow client may hold a thread

        def log_message(self, format, *args):
            pass

        def end_headers(self) -> None:
            # Every response, whatever sent it: no other site may embed or read this one.
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
            super().end_headers()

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
                try:
                    self._page()
                except Exception:
                    self._send(500, b"internal error", {"Content-Type": "text/plain; charset=utf-8"})
            elif path == "/audio":
                self._audio()
            else:
                self._send(404, b"not found", {"Content-Type": "text/plain; charset=utf-8"})

        do_HEAD = do_GET

        def _json(self, status: int, payload: dict) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send(status, body, {"Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store"})

        def do_POST(self) -> None:
            if not self._checked():
                return
            if self.path.split("?", 1)[0] != "/fix":
                self._send(404, b"not found", {"Content-Type": "text/plain; charset=utf-8"})
                return
            try:
                self._fix()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                raise
            except Exception:
                self._json(500, {"error": "the fix could not be saved"})

        def _fix(self) -> None:
            kind = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if kind != "application/json":
                self._json(415, {"error": "send the fix as application/json"})
                return
            try:
                length = int(self.headers.get("Content-Length", ""))
                if length < 0:
                    raise ValueError
            except ValueError:
                self._json(400, {"error": "a Content-Length is required"})
                return
            if length > _MAX_BODY:
                left = min(length, _DRAIN)
                while left > 0:
                    got = self.rfile.read(min(_CHUNK, left))
                    if not got:
                        break
                    left -= len(got)
                self._json(413, {"error": "the fix is too large"})
                return
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:  # includes UnicodeDecodeError
                self._json(400, {"error": "the body is not valid JSON"})
                return
            if not isinstance(data, dict):
                self._json(400, {"error": "the body must be a JSON object"})
                return
            comment = data.get("comment", "")
            fields = [data.get(name) for name in ("phrase_id", "after", "reviewer")]
            if not all(isinstance(value, str) for value in fields) or not isinstance(comment, str):
                self._json(400, {"error": "phrase_id, after and reviewer must be strings, and comment a string"})
                return
            phrase_id, after, reviewer = fields
            if not phrase_id.strip() or not reviewer.strip():
                self._json(400, {"error": "phrase_id and reviewer must not be empty"})
                return
            try:
                record, notation = save_fix(
                    session, phrase_id=phrase_id.strip(), after=after, comment=comment, reviewer=reviewer.strip()
                )
            except FixRefused as refused:
                self._json(422, {"error": str(refused)})
                return
            except (LibraryError, OSError):
                self._json(500, {"error": "the fix could not be saved to the library"})
                return
            self._json(200, {"saved": True, "phrase_id": record.phrase_id, "notation": notation})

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
            try:
                with path.open("rb") as source:
                    source.seek(start)
                    left = length
                    while left > 0:
                        chunk = source.read(min(_CHUNK, left))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the browser cancelled the request

    return Handler


def make_server(session: Session, *, port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(session))
    server.daemon_threads = True
    return server
